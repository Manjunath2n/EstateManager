"""Superlinked Inference Engine pipeline. Every call is appended to an `agent_trace` list shown in the UI.

Live mode  : SIE_API_KEY set -> calls SIE Serverless via `sie_sdk.SIEClient`.
Mock mode  : no key -> deterministic local stand-ins (clearly labelled `mode: "mock"` in the trace) so the UI can be
             tested offline. Any live call that errors also falls back to mock for that step, and the error is traced.
"""
import os, re, time, difflib

SIE_BASE_URL = os.getenv("SIE_BASE_URL", "https://api.superlinked.com")
SIE_API_KEY = os.getenv("SIE_API_KEY", "")
NER_MODEL = os.getenv("SIE_NER_MODEL", "urchade/gliner_multi-v2.1")
RERANK_MODEL = os.getenv("SIE_RERANK_MODEL", "BAAI/bge-reranker-v2-m3")
STT_MODEL = os.getenv("SIE_STT_MODEL", "openai/whisper-large-v3")
OCR_MODEL = os.getenv("SIE_OCR_MODEL", "datalab-to/chandra")  # any SIE doc-extraction model
GUARD_MODEL = os.getenv("SIE_GUARD_MODEL", RERANK_MODEL)

NER_LABELS = ["person", "flat_number", "amount", "date", "utr_id", "issue_type"]
STOP = set("send to in the a an of for at is hai ko se ka ki ke and flat please bhej do sir madam bhaiya electrician plumber carpenter".split())


def _client():
    if not SIE_API_KEY:
        return None
    from sie_sdk import SIEClient
    return SIEClient(SIE_BASE_URL, api_key=SIE_API_KEY)


class SIEPipeline:
    def __init__(self):
        self.trace: list[dict] = []
        self.live = bool(SIE_API_KEY)
        self._c = None

    @property
    def client(self):
        if self._c is None:
            self._c = _client()
        return self._c

    def _log(self, step, model, primitive, started, output, mode, error=None, **extra):
        self.trace.append({"step": step, "sie_primitive": primitive, "model": model, "mode": mode,
                           "latency_ms": int((time.time() - started) * 1000), "output": output,
                           **({"error": error} if error else {}), **extra})

    # ---------- 1. multimodal ingestion ----------
    def transcribe(self, path: str, hint: str = "") -> str:
        t = time.time()
        if self.live:
            try:
                from sie_sdk.types import Item
                with open(path, "rb") as f:
                    res = self.client.extract(STT_MODEL, Item(audio={"data": f.read(), "format": path.rsplit(".", 1)[-1]}))
                text = _first_text(res) or hint
                self._log("transcribe_audio", STT_MODEL, "extract", t, {"text": text}, "live")
                return text
            except Exception as e:  # noqa
                self._log("transcribe_audio", STT_MODEL, "extract", t, {"text": hint}, "mock-fallback", error=str(e)[:200])
                return hint
        self._log("transcribe_audio", STT_MODEL, "extract", t, {"text": hint}, "mock")
        return hint

    def ocr(self, path: str, hint: str = "") -> str:
        t = time.time()
        if self.live:
            try:
                from sie_sdk.types import Item
                with open(path, "rb") as f:
                    res = self.client.extract(OCR_MODEL, Item(images=[{"data": f.read(), "format": path.rsplit(".", 1)[-1]}]))
                text = _first_text(res) or hint
                self._log("ocr_document", OCR_MODEL, "extract", t, {"text": text[:500]}, "live")
                return text
            except Exception as e:  # noqa
                self._log("ocr_document", OCR_MODEL, "extract", t, {"text": hint[:500]}, "mock-fallback", error=str(e)[:200])
                return hint
        self._log("ocr_document", OCR_MODEL, "extract", t, {"text": hint[:500]}, "mock")
        return hint

    # ---------- 2. structured entity extraction ----------
    def extract(self, text: str) -> dict:
        t = time.time()
        entities = {}
        mode, err = "mock", None
        if self.live:
            try:
                from sie_sdk.types import Item
                res = self.client.extract(NER_MODEL, Item(text=text), labels=NER_LABELS)
                for e in _entities(res):
                    entities.setdefault(e["label"], e["text"])
                mode = "live"
            except Exception as e:  # noqa
                mode, err = "mock-fallback", str(e)[:200]
        # regex backfill: GLiNER is weak on UTR / amounts, so we keep deterministic parsers as a second pass
        # Regex wins for typed fields (NER can return junk like amount="rupees"); NER only fills gaps.
        rx = _regex_entities(text)
        entities = {**{k: v for k, v in entities.items() if v}, **rx}
        if "amount" in entities and not re.search(r"\d", str(entities["amount"])):
            entities.pop("amount")
        self._log("extract_entities", NER_MODEL, "extract", t, entities, mode, error=err, labels=NER_LABELS)
        return entities

    # ---------- 3. messy reference matching ----------
    def match_flat(self, query: str, tenants: list, sender_phone: str) -> dict:
        """Returns {flat_id, flat_number, confidence, ranking[]}."""
        t = time.time()
        docs = [f"{x.flat_number} {x.tenant_name} {x.aliases}" for x in tenants]
        scores, mode, err = None, "mock", None
        if self.live and query.strip():
            try:
                from sie_sdk.types import Item
                res = self.client.score(RERANK_MODEL, Item(text=query), [Item(text=d) for d in docs])
                scores = _scores(res, len(docs))
                mode = "live"
            except Exception as e:  # noqa
                mode, err = "mock-fallback", str(e)[:200]
        if scores is None:
            scores = [_mock_score(query, d) for d in docs]
        # Calibrate: sender phone on file is strong deterministic evidence; explicit flat code in text likewise.
        for i, x in enumerate(tenants):
            if x.phone == sender_phone:
                scores[i] = max(scores[i], 0.99)
            if x.flat_number.lower() in query.lower():
                scores[i] = max(scores[i], 0.97)
        ranking = sorted(({"flat_number": x.flat_number, "tenant": x.tenant_name, "score": round(s, 3)}
                          for x, s in zip(tenants, scores)), key=lambda r: -r["score"])
        top = ranking[0]
        best = next(x for x in tenants if x.flat_number == top["flat_number"])
        self._log("match_flat", RERANK_MODEL, "score", t, {"top": top, "ranking": ranking[:3]}, mode, error=err, query=query[:300])
        return {"flat_id": best.id, "flat_number": best.flat_number, "confidence": top["score"], "ranking": ranking}

    # ---------- 5. outgoing guardrail ----------
    def guard(self, draft: str, allowed_numbers: set, forbidden_hits: list[str] | None = None) -> dict:
        t = time.time()
        problems = []
        nums = {int(n.replace(",", "")) for n in re.findall(r"₹\s?([\d,]+)", draft)}
        bad = nums - allowed_numbers
        if bad:
            problems.append(f"Unverified amounts in draft: {sorted(bad)}")
        for phrase in ["refund is approved", "we guarantee", "waived", "no charge", "रिफंड मंज़ूर", "waive"]:
            if phrase in draft.lower():
                problems.append(f"Unauthorised financial commitment: '{phrase}'")
        if re.search(r"\b(idiot|stupid|shut up|useless)\b", draft.lower()):
            problems.append("Tone violation")
        status = "BLOCKED" if problems else "PASS"
        mode, err, tone = "deterministic", None, None
        if self.live:
            try:  # zero-shot tone check with the reranker: polite vs rude
                from sie_sdk.types import Item
                res = self.client.score(GUARD_MODEL, Item(text=draft), [Item(text="A polite, professional message from a landlord"), Item(text="A rude or threatening message")])
                s = _scores(res, 2)
                tone = {"polite": round(s[0], 3), "rude": round(s[1], 3)}
                if s[1] > s[0] + 0.3:
                    problems.append("Tone classifier flagged message as rude"); status = "BLOCKED"
                mode = "live+deterministic"
            except Exception as e:  # noqa
                err = str(e)[:200]
        self._log("outgoing_guard", GUARD_MODEL, "score", t, {"status": status, "problems": problems, "tone": tone}, mode, error=err)
        return {"status": status, "problems": problems}


# ---------------- helpers ----------------
def _first_text(res) -> str:
    for key in ("text", "content", "markdown"):
        v = res.get(key) if isinstance(res, dict) else getattr(res, key, None)
        if v:
            return v
    return ""


def _entities(res):
    items = res.get("entities") if isinstance(res, dict) else getattr(res, "entities", None)
    for e in items or []:
        g = (lambda k: e.get(k) if isinstance(e, dict) else getattr(e, k, None))
        yield {"label": g("label"), "text": g("text")}


def _scores(res, n):
    items = res.get("scores") if isinstance(res, dict) else getattr(res, "scores", res)
    out = []
    for s in items:
        v = s.get("score") if isinstance(s, dict) else getattr(s, "score", s)
        out.append(float(v))
    # rerankers return raw logits; squash to 0..1 if needed
    if any(v < 0 or v > 1 for v in out):
        import math
        out = [1 / (1 + math.exp(-v)) for v in out]
    return out[:n]


def _regex_entities(text: str) -> dict:
    e = {}
    if m := (re.search(r"(?:₹|rs\.?|inr|rupees)\s?([\d,]*\d)", text, re.I) or re.search(r"([\d,]*\d)\s?(?:rupees|rs\b|inr|/-)", text, re.I)):
        e["amount"] = m.group(1).replace(",", "")
    if m := re.search(r"\b(?:utr|ref(?:erence)?(?: no)?)[:#\s.-]*([A-Z0-9]{10,22})\b", text, re.I):
        e["utr_id"] = m.group(1)
    if m := re.search(r"\b([A-D]-\d{3})\b", text, re.I):
        e["flat_number"] = m.group(1).upper()
    if m := re.search(r"\b(\d{1,2}[ /-](?:[A-Za-z]{3,9}|\d{1,2})[ /-]\d{2,4}|\d{4}-\d{2}-\d{2})\b", text):
        e["date"] = m.group(1)
    if m := re.search(r"(?i:from|sender|paid by|by)[:\s]+([A-Z][A-Za-z.]+(?: [A-Z][A-Za-z.]+){0,2})", text):
        e["person"] = m.group(1)
    return e


def _mock_score(query: str, doc: str) -> float:
    q = [w for w in re.findall(r"[a-z0-9\-]+", query.lower()) if w not in STOP and len(w) > 1]
    d = set(re.findall(r"[a-z0-9\-]+", doc.lower())) - STOP
    hits = sum(1 for w in q if any(difflib.SequenceMatcher(None, w, x).ratio() > 0.85 for x in d))
    return min(0.35 + 0.2 * hits, 0.95) if hits else 0.2
