"""Superlinked Inference Engine (sie-sdk) calls: STT, OCR, NER, classify, rerank, guard, chat.

Every call appends a step to a trace list (model, mode, latency_ms, input summary, raw output, error).
When SIE_API_KEY is missing or a call fails, a deterministic fallback runs instead and the trace
records exactly what happened, so the API never returns HTTP 500 because of the AI layer.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")


def _env(name: str, default: str = "") -> str:
    val = os.getenv(name, "") or ""
    val = val.split(" #", 1)[0].split("\t#", 1)[0].strip()
    return val or default


SIE_API_KEY = _env("SIE_API_KEY")
SIE_BASE_URL = _env("SIE_BASE_URL", "https://api.superlinked.com")
STT_MODEL = _env("SIE_STT_MODEL", "openai/whisper-large-v3-turbo")
OCR_MODEL = _env("SIE_OCR_MODEL", "zai-org/GLM-OCR")
DOC_MODEL = _env("SIE_DOC_MODEL", "docling")
NER_MODEL = _env("SIE_NER_MODEL", "fastino/gliner2-large-v1")
CLASSIFY_MODEL = _env("SIE_CLASSIFY_MODEL", "knowledgator/gliclass-instruct-large-v1.0")
RERANK_MODEL = _env("SIE_RERANK_MODEL", "Qwen/Qwen3-Reranker-4B")
GUARD_MODEL = _env("SIE_GUARD_MODEL", "Qwen/Qwen3Guard-Gen-4B")
CHAT_MODEL = _env("SIE_CHAT_MODEL", "Qwen/Qwen3.5-4B")
PROVISION_TIMEOUT_S = float(_env("SIE_PROVISION_TIMEOUT_S", "60"))

NER_LABELS = ["person", "flat_number", "amount", "date", "utr_id", "issue_type"]
CATEGORY_LABELS = {
    "rent payment or payment proof": ("RENT_PAYMENT", None),
    "promise to pay rent later": ("RENT_PAYMENT", None),
    "plumbing or water leakage problem": ("MAINTENANCE", "PLUMBING"),
    "electrical, power or appliance problem": ("MAINTENANCE", "ELECTRICAL"),
    "other repair or damage in the flat": ("MAINTENANCE", "GENERAL"),
    "notice to vacate or move out of the flat": ("VACATE_NOTICE", None),
    "general question or information": ("OTHER_INFO", None),
}

_client = None
_client_lock = threading.Lock()


def is_live() -> bool:
    return bool(SIE_API_KEY)


def _get_client():
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                from sie_sdk import SIEClient
                _client = SIEClient(SIE_BASE_URL, api_key=SIE_API_KEY, timeout_s=120)
    return _client


def status() -> dict[str, Any]:
    return {
        "mode": "LIVE" if is_live() else "MOCK",
        "base_url": SIE_BASE_URL,
        "models": {"stt": STT_MODEL, "ocr": OCR_MODEL, "doc": DOC_MODEL, "ner": NER_MODEL,
                   "classify": CLASSIFY_MODEL, "rerank": RERANK_MODEL, "guard": GUARD_MODEL, "chat": CHAT_MODEL},
    }


# ------------------------------------------------------------------ trace helpers
def _clean(obj: Any, depth: int = 0) -> Any:
    """Drop billing metadata / huge docling trees and shorten long strings for the trace panel."""
    if depth > 6:
        return "…"
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ("request", "document", "usage", "execution_identity_sha256", "execution_binding_sha256",
                     "system_fingerprint", "logprobs"):
                continue
            out[k] = _clean(v, depth + 1)
        return out
    if isinstance(obj, list):
        return [_clean(v, depth + 1) for v in obj[:25]]
    if isinstance(obj, str) and len(obj) > 1500:
        return obj[:1500] + "…"
    if isinstance(obj, (int, float, bool)) or obj is None or isinstance(obj, str):
        return obj
    return str(obj)


def _call(trace: list, step: str, model: str, input_summary: str, fn: Callable[[], Any]) -> tuple[Any, str | None]:
    """Run a live SIE call, record it in the trace and return (result, error)."""
    if not is_live():
        trace.append({"step": step, "model": model, "mode": "mock", "latency_ms": 0,
                      "input": input_summary, "output": None, "error": "SIE_API_KEY not set (offline mock mode)"})
        return None, "offline"
    t0 = time.perf_counter()
    try:
        res = fn()
        trace.append({"step": step, "model": model, "mode": "live",
                      "latency_ms": int((time.perf_counter() - t0) * 1000),
                      "input": input_summary, "output": _clean(res), "error": None})
        return res, None
    except Exception as e:  # noqa: BLE001 - every SIE failure must degrade gracefully
        err = f"{type(e).__name__}: {str(e)[:500]}"
        trace.append({"step": step, "model": model, "mode": "error",
                      "latency_ms": int((time.perf_counter() - t0) * 1000),
                      "input": input_summary, "output": None, "error": err})
        return None, err


def _note(trace: list, step: str, mode: str, detail: Any, input_summary: str = "") -> None:
    trace.append({"step": step, "model": "deterministic", "mode": mode, "latency_ms": 0,
                  "input": input_summary, "output": detail, "error": None})


def _summ(text: str, n: int = 160) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= n else text[:n] + "…"


# ------------------------------------------------------------------ offline fallbacks for demo assets
_ASSET_DIR = Path(__file__).parent / "sample_assets"
_MOCK_TEXT_BY_ASSET = {
    "voice_note_b304.wav": ("Namaste, main Rajesh Sharma bol raha hoon, flat B 304 se. Kitchen sink ke neeche paani "
                            "leak ho raha hai, pipe se lagataar paani tapak raha hai. Please jaldi plumber bhej dijiye."),
    "upi_receipt_b304.png": ("PhonePe Transaction Successful ₹ 22,000 Rs. 22,000.00 paid Paid to Vikram Mehta "
                             "From Rajesh Sharma Remarks Rent June B-304 Date 05 Jun 2026, 10:42 AM "
                             "UTR 415623789012 Transaction ID T2606051042318823"),
    "blurry_receipt.png": "Payment Received Rs 18,500 To: Owner Ref: 9912 4471 Note: rent",
    "leak_photo.png": "Kitchen sink - B-304 - water leaking from pipe",
    "ac_photo.png": "AC not cooling - C-102 bedroom Display: 30°C | Error E4",
}
_hash_cache: dict[str, str] = {}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _mock_text_for(path: Path) -> str | None:
    if not _hash_cache and _ASSET_DIR.exists():
        for name in _MOCK_TEXT_BY_ASSET:
            p = _ASSET_DIR / name
            if p.exists():
                _hash_cache[_sha(p)] = name
    name = _hash_cache.get(_sha(path)) if path.exists() else None
    return _MOCK_TEXT_BY_ASSET.get(name) if name else None


# ------------------------------------------------------------------ 1. speech-to-text
def transcribe(path: Path, trace: list) -> str:
    res, err = _call(trace, "stt", STT_MODEL, f"audio file {path.name} ({path.stat().st_size // 1024} KB)",
                     lambda: _get_client().extract(STT_MODEL, {"audio": str(path)},
                                                   provision_timeout_s=PROVISION_TIMEOUT_S))
    if res:
        text = ((res.get("data") or {}).get("text") or "").strip()
        if not text:
            text = " ".join(e.get("text", "") for e in res.get("entities") or []).strip()
        if text:
            return text
    mock = _mock_text_for(path)
    _note(trace, "stt_fallback", "fallback",
          {"text": mock} if mock else "No transcript available for this audio", f"after: {err or 'empty result'}")
    return mock or ""


# ------------------------------------------------------------------ 2. OCR (images + PDFs)
def ocr(path: Path, kind: str, trace: list) -> str:
    if kind == "pdf":
        model, item = DOC_MODEL, {"document": str(path)}
    else:
        model, item = OCR_MODEL, {"images": [str(path)]}
    res, err = _call(trace, "ocr", model, f"{kind} file {path.name} ({path.stat().st_size // 1024} KB)",
                     lambda: _get_client().extract(model, item, provision_timeout_s=PROVISION_TIMEOUT_S))
    text = _ocr_text(res) if res else ""
    if not text and res is not None and kind != "pdf" and model != DOC_MODEL:
        # second opinion from docling's OCR profile when the vision model returned nothing
        res2, err = _call(trace, "ocr_retry", f"{DOC_MODEL}:ocr", f"image file {path.name}",
                          lambda: _get_client().extract(f"{DOC_MODEL}:ocr", {"images": [str(path)]},
                                                        provision_timeout_s=PROVISION_TIMEOUT_S))
        text = _ocr_text(res2) if res2 else ""
    if text:
        return text
    mock = _mock_text_for(path)
    _note(trace, "ocr_fallback", "fallback",
          {"text": mock} if mock else "No text could be read from this file", f"after: {err or 'empty result'}")
    return mock or ""


def _ocr_text(res: dict) -> str:
    data = res.get("data") or {}
    text = data.get("text") or data.get("markdown") or ""
    if not text:
        text = "\n".join(e.get("text", "") for e in res.get("entities") or [] if e.get("text"))
    text = re.sub(r"<!--.*?-->", " ", text)
    return text.strip()


# ------------------------------------------------------------------ 3. NER
_AMOUNT_RE = re.compile(
    r"(?:₹|\brs\.?|\binr|\brupees?)\s*(\d[\d,]*(?:\.\d{1,2})?)"
    r"|\b(\d[\d,]{1,8}(?:\.\d{1,2})?)\s*(?:/-|rs\b|rupees?|₹|lagega|lagenge|lagta|charge|ka kharcha|aagutte|"
    r"agutte|aagatte|aagtade)", re.I)
_UTR_RE = re.compile(r"\b(?:utr|ref(?:erence)?|txn|upi ref)[\s.:#no]*([A-Z0-9]{10,22})\b", re.I)
_UTR_PLAIN_RE = re.compile(r"\b(\d{12})\b")
_DATE_RE = re.compile(
    r"\b(\d{1,2}(?:st|nd|rd|th)?[\s\-/.]*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?[\s\-/.]*(?:\d{2,4})?"
    r"|\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4})\b", re.I)


def sanitize_amount(val: Any) -> int | None:
    """Turn '₹22,000', 'Rs. 22,000.00', '22000/-' into 22000. Never raises."""
    if val is None:
        return None
    s = str(val)
    if not re.search(r"\d", s):
        return None
    s = re.sub(r"[^\d.]", "", s.replace(",", ""))
    s = s.strip(".")
    if s.count(".") > 1:
        s = s.replace(".", "")
    try:
        amt = int(round(float(s)))
    except (ValueError, OverflowError):
        return None
    return amt if 0 < amt < 10_000_000 else None


def extract_entities(text: str, trace: list) -> dict[str, Any]:
    """Returns {"entities": [...], "amount": int|None, "utr_id": str|None, "date": str|None, ...}."""
    entities: list[dict] = []
    if text.strip():
        res, _ = _call(trace, "extract", NER_MODEL, _summ(text),
                       lambda: _get_client().extract(NER_MODEL, {"text": text[:4000]}, labels=NER_LABELS,
                                                     provision_timeout_s=PROVISION_TIMEOUT_S))
        if res:
            entities = [{"text": e.get("text", ""), "label": e.get("label", ""), "score": round(float(e.get("score") or 0), 3)}
                        for e in res.get("entities") or []]
    out: dict[str, Any] = {"entities": entities, "source": {}}

    def best(label: str) -> list[str]:
        ents = sorted((e for e in entities if e["label"] == label), key=lambda e: -e["score"])
        return [e["text"] for e in ents]

    # amount: NER first, regex fallback; skip values that are really UTR/phone numbers
    amount = None
    for cand in best("amount"):
        a = sanitize_amount(cand)
        if a and len(str(a)) <= 7:
            amount, out["source"]["amount"] = a, "ner"
            break
    if amount is None:
        for m in _AMOUNT_RE.finditer(text):
            a = sanitize_amount(m.group(1) or m.group(2))
            if a and len(str(a)) <= 7:
                amount, out["source"]["amount"] = a, "regex"
                break
    out["amount"] = amount

    utr = None
    for cand in best("utr_id"):
        digits = re.sub(r"[^A-Za-z0-9]", "", re.sub(r"(?i)^\s*(utr|ref)\W*", "", cand))
        if len(digits) >= 8:
            utr, out["source"]["utr_id"] = digits, "ner"
            break
    if not utr:
        m = _UTR_RE.search(text) or _UTR_PLAIN_RE.search(text)
        if m:
            utr, out["source"]["utr_id"] = m.group(1), "regex"
    out["utr_id"] = utr

    dates = best("date")
    if not dates:
        dates = [m.group(1) for m in _DATE_RE.finditer(text)]
        if dates:
            out["source"]["date"] = "regex"
    else:
        out["source"]["date"] = "ner"
    out["date"] = dates[0] if dates else None
    out["dates"] = dates[:3]
    out["person"] = (best("person") or [None])[0]
    out["flat_mentions"] = best("flat_number")
    out["issue_type"] = (best("issue_type") or [None])[0]
    if not entities:
        _note(trace, "extract_fallback", "fallback" if text.strip() else "skipped",
              {k: out[k] for k in ("amount", "utr_id", "date")}, "regex parser")
    return out


# ------------------------------------------------------------------ 4. zero-shot classification (agent path)
def classify(text: str, trace: list) -> tuple[str, str | None, float] | None:
    res, _ = _call(trace, "classify", CLASSIFY_MODEL, _summ(text),
                   lambda: _get_client().extract(CLASSIFY_MODEL, {"text": text[:2000]},
                                                 labels=list(CATEGORY_LABELS.keys()),
                                                 provision_timeout_s=PROVISION_TIMEOUT_S))
    if not res:
        return None
    cls = sorted(res.get("classifications") or [], key=lambda c: -float(c.get("score") or 0))
    if not cls:
        return None
    top = cls[0]
    cat, sub = CATEGORY_LABELS.get(top.get("label"), ("OTHER_INFO", None))
    return cat, sub, float(top.get("score") or 0)


# ------------------------------------------------------------------ 5. reranker for messy flat references
def tenant_doc(t: dict) -> str:
    return (f"Flat {t.get('flat_number')}, tenant {t.get('name')}, phone {t.get('phone')}, "
            f"also known as: {t.get('aliases') or '-'}")


def rerank_tenants(query: str, tenants: list[dict], trace: list) -> list[dict]:
    """Returns [{tenant_id, flat_number, score}] sorted desc, score in 0..1."""
    if not tenants or not query.strip():
        return []
    items = [{"id": str(t["id"]), "text": tenant_doc(t)} for t in tenants]
    res, _ = _call(trace, "score", RERANK_MODEL, f"query: {_summ(query, 120)} | {len(items)} tenant profiles",
                   lambda: _get_client().score(
                       RERANK_MODEL, {"text": query[:2000]}, items,
                       instruction="Given a tenant's WhatsApp message, find the apartment tenant profile it refers to",
                       provision_timeout_s=PROVISION_TIMEOUT_S))
    by_id = {str(t["id"]): t for t in tenants}
    ranked: list[dict] = []
    if res and res.get("scores"):
        for s in res["scores"]:
            t = by_id.get(str(s.get("item_id")))
            if t:
                score = float(s.get("score") or 0)
                if score > 1 or score < 0:  # logits -> probability
                    import math
                    score = 1 / (1 + math.exp(-score))
                ranked.append({"tenant_id": t["id"], "flat_number": t["flat_number"], "name": t["name"],
                               "score": round(score, 4), "method": "sie_reranker"})
    if not ranked:
        ranked = _lexical_rank(query, tenants)
        _note(trace, "score_fallback", "fallback", ranked[:3], "token-overlap matcher")
    ranked.sort(key=lambda r: -r["score"])
    return ranked


def _lexical_rank(query: str, tenants: list[dict]) -> list[dict]:
    q = query.lower()
    q_tokens = set(re.findall(r"[a-z0-9]+", q))
    out = []
    for t in tenants:
        score = 0.0
        flat = (t.get("flat_number") or "").lower()
        if flat and re.search(re.escape(flat).replace(r"\-", r"[\s\-]?"), q):
            score = 0.97
        else:
            phrases = [p.strip().lower() for p in (t.get("aliases") or "").split(",") if p.strip()]
            phrases += [t.get("name", "").lower()]
            hits = 0.0
            for p in phrases:
                toks = set(re.findall(r"[a-z0-9]+", p)) - {"flat", "the", "ji"}
                if toks and toks <= q_tokens:
                    hits += 1.0
                elif toks and len(toks & q_tokens) / len(toks) >= 0.5:
                    hits += 0.5
            score = min(0.95, 0.45 * hits)
        out.append({"tenant_id": t["id"], "flat_number": t["flat_number"], "name": t["name"],
                    "score": round(score, 4), "method": "lexical_fallback"})
    return sorted(out, key=lambda r: -r["score"])


# ------------------------------------------------------------------ 6. guardrail model
def guard_check(reply: str, user_context: str, trace: list) -> tuple[bool | None, str]:
    """SIE safety model on the outgoing reply. Returns (safe?, raw verdict). None = model unavailable."""
    messages = [{"role": "user", "content": user_context[:1500] or "(tenant message)"},
                {"role": "assistant", "content": reply[:1500]}]
    res, err = _call(trace, "guard", GUARD_MODEL, _summ(reply, 120),
                     lambda: _get_client().chat_completions(GUARD_MODEL, messages, max_tokens=48,
                                                            provision_timeout_s=PROVISION_TIMEOUT_S))
    if not res:
        return None, err or "unavailable"
    try:
        verdict = res["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        return None, "unparseable guard response"
    m = re.search(r"Safety:\s*(\w+)", verdict)
    label = (m.group(1) if m else verdict).strip().lower()
    # Qwen3Guard has three levels: Safe / Controversial / Unsafe. Only "Unsafe" blocks; "Controversial" is
    # common for routine money reminders and is kept in the trace for review.
    return not label.startswith("unsafe"), verdict.strip()


# ------------------------------------------------------------------ 7. generation (agentic replies)
def chat(prompt: str, trace: list, step: str = "generate", max_tokens: int = 220) -> str | None:
    res, _ = _call(trace, step, CHAT_MODEL, _summ(prompt, 140),
                   lambda: _get_client().chat_completions(
                       CHAT_MODEL, [{"role": "user", "content": prompt}], max_tokens=max_tokens, temperature=0.3,
                       provision_timeout_s=PROVISION_TIMEOUT_S))
    if not res:
        return None
    try:
        text = (res["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError):
        return None
    text = re.sub(r"(?s)<think>.*?</think>", "", text).strip().strip('"')
    return text or None


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
