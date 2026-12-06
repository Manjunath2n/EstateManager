"""Estate Manager: FastAPI app, WhatsApp-style message pipeline, owner actions and static UI."""
from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

import database as dbm
import rules_engine as rules
import sie_service as sie
from generate_assets import ensure_assets

BASE = Path(__file__).parent
STATIC = BASE / "static"
UPLOADS = BASE / "uploads"
ASSETS = BASE / "sample_assets"
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
EXT_TYPES = {".jpg": "image", ".jpeg": "image", ".png": "image", ".webp": "image", ".pdf": "pdf",
             ".wav": "audio", ".mp3": "audio", ".ogg": "audio", ".m4a": "audio"}

LLM_API_KEY = sie._env("LLM_API_KEY")
LLM_PROVIDER = sie._env("LLM_PROVIDER", "openai").lower()
LLM_MODEL = sie._env("LLM_MODEL")

OWNER_PHONE, PLUMBER_PHONE, ELECTRICIAN_PHONE = "+919800000001", "+919800000002", "+919800000003"
RAJESH_PHONE, PRIYA_PHONE = "+919845000101", "+919845000102"

# Demo presets, shown only in the chat of the profile that sends them.
PRESETS: dict[int, dict[str, Any]] = {
    1: {"phone": RAJESH_PHONE, "text": "", "file": "voice_note_b304.wav", "title": "Voice note: sink leak",
        "busy": "Transcribing the voice note with SIE Whisper…"},
    2: {"phone": RAJESH_PHONE, "text": "", "file": "upi_receipt_b304.png", "title": "Doc-only UPI receipt",
        "busy": "Reading the UPI screenshot with SIE OCR…"},
    7: {"phone": RAJESH_PHONE, "file": None, "title": "Leak + rent in one message",
        "text": "Bathroom ka tap leak ho raha hai, aur maine 15000 rent bhej diya, 7000 baaki hai."},
    15: {"phone": RAJESH_PHONE, "file": None, "title": "Hindi script question", "text": "मेरा कितना किराया बाकी है?"},
    5: {"phone": PRIYA_PHONE, "file": "ac_photo.png", "title": "AC repair, arrears hold",
        "text": "Namaskara, bedroom AC cooling aagtilla, swalpa repair ge yaradru kalisi. Urgent alla.",
        "busy": "Checking the arrears rule for C-102…"},
    8: {"phone": PRIYA_PHONE, "file": None, "title": "Part payment (Kanglish)",
        "text": "Nanu 15000 katidhini, 9000 baki irrodhu."},
    6: {"phone": PRIYA_PHONE, "file": None, "title": "Motor on (Kanglish)",
        "text": "Tank alli neeru illa, motor on madi please.",
        "busy": "Checking power, sump and overhead tank before starting the motor…"},
    3: {"phone": OWNER_PHONE, "file": None, "title": "Messy reference: Sharma ji's flat",
        "text": "Send electrician to Sharma ji's B-wing 3rd floor flat. Bedroom fan and lights are not working since morning.",
        "busy": "Matching “Sharma ji's B-wing 3rd floor” with the SIE reranker…"},
    4: {"phone": OWNER_PHONE, "text": "", "file": "blurry_receipt.png", "title": "Forward blurry receipt",
        "busy": "Reading the forwarded receipt with SIE OCR…"},
    9: {"phone": OWNER_PHONE, "file": None, "title": "Rent status (Kanglish)", "text": "Yaaru rent kattilla? Status heli."},
    10: {"phone": OWNER_PHONE, "file": None, "title": "Motor on (Hinglish)", "text": "Motor chalu karo, tank khali hai."},
    11: {"phone": PLUMBER_PHONE, "file": None, "title": "Visit time + quote", "text": "Kal subah 11 baje aaunga, 800 lagega."},
    12: {"phone": PLUMBER_PHONE, "file": None, "title": "Job done", "text": "Kaam ho gaya, leak fixed."},
    13: {"phone": ELECTRICIAN_PHONE, "file": None, "title": "Quote (Kanglish)", "text": "Naale bartini, 1200 aagutte."},
    14: {"phone": ELECTRICIAN_PHONE, "file": None, "title": "Can't come", "text": "Sorry, aaj nahi aa paunga."},
}

@asynccontextmanager
async def lifespan(_: FastAPI):
    UPLOADS.mkdir(exist_ok=True)
    try:
        ensure_assets()
    except Exception as e:  # noqa: BLE001 - assets are demo sugar, never block startup
        print(f"[estate-manager] sample asset generation skipped: {e}")
    dbm.init_db()
    print(f"[estate-manager] SIE mode: {sie.status()['mode']} ({sie.SIE_BASE_URL})")
    yield


app = FastAPI(title="Estate Manager", version="1.0", lifespan=lifespan)


@app.exception_handler(Exception)
async def _unhandled(_, exc: Exception):  # last-resort safety net: JSON error instead of a bare 500 page
    return JSONResponse(status_code=500, content={"ok": False, "error": f"{type(exc).__name__}: {exc}"})


# ====================================================================== helpers
def _j(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _first_name(p: dict | None) -> str:
    return (p or {}).get("name", "").split(" ")[0] if p else ""


def _attachment_type(path: str | None) -> str | None:
    return EXT_TYPES.get(Path(path).suffix.lower()) if path else None


def _local_path(url: str | None) -> Path | None:
    if not url:
        return None
    if url.startswith("/uploads/"):
        return UPLOADS / url.split("/uploads/", 1)[1]
    if url.startswith("/sample_assets/"):
        return ASSETS / url.split("/sample_assets/", 1)[1]
    return None


def _allowed_amounts(*profiles: dict | None, extra: list[int | None] = ()) -> set[int]:
    vals: set[int] = {rules.ARREARS_HOLD_LIMIT}
    for p in profiles:
        if p:
            for k in ("monthly_rent", "security_deposit", "arrears_amount"):
                vals.add(int(p.get(k) or 0))
            vals.add(rules.amount_due(p))
            vals.add(int(p.get("security_deposit") or 0) - int(p.get("arrears_amount") or 0))
    for e in extra:
        if e is not None:
            vals.add(int(e))
    return vals


def _llm_polish(text: str, language: str, trace: list) -> str | None:
    """Optional: polish a template reply with OpenAI/Gemini when LLM_API_KEY is set."""
    if not LLM_API_KEY:
        return None
    prompt = (f"Rewrite this WhatsApp message from an apartment manager to a tenant so it sounds natural and warm in "
              f"{language}. Keep every number, amount, flat number and meaning exactly the same. Do not add promises. "
              f"Return only the message.\n\n{text}")
    t0 = datetime.now()
    try:
        if LLM_PROVIDER == "gemini":
            model = LLM_MODEL or "gemini-1.5-flash"
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                           params={"key": LLM_API_KEY}, timeout=15,
                           json={"contents": [{"parts": [{"text": prompt}]}]})
            r.raise_for_status()
            out = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        else:
            model = LLM_MODEL or "gpt-4o-mini"
            r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=15,
                           headers={"Authorization": f"Bearer {LLM_API_KEY}"},
                           json={"model": model, "temperature": 0.3,
                                 "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            out = r.json()["choices"][0]["message"]["content"].strip()
        trace.append({"step": "llm_polish", "model": f"{LLM_PROVIDER}:{model}", "mode": "live",
                      "latency_ms": int((datetime.now() - t0).total_seconds() * 1000),
                      "input": text[:160], "output": out[:400], "error": None})
        return out
    except Exception as e:  # noqa: BLE001
        trace.append({"step": "llm_polish", "model": LLM_PROVIDER, "mode": "error", "latency_ms": 0,
                      "input": text[:160], "output": None, "error": f"{type(e).__name__}: {str(e)[:300]}"})
        return None


def guarded_reply(reply: str, context: str, allowed: set[int], verified: bool, language: str,
                  trace: list, use_model: bool = True) -> tuple[str, str, list[dict]]:
    """Outgoing guardrail: deterministic checks + SIE safety model. Returns (final_text, PASS|BLOCKED, checks)."""
    polished = _llm_polish(reply, language, trace)
    candidates = [polished, reply] if polished else [reply]
    for i, cand in enumerate(candidates):
        checks = rules.guardrail_checks(cand, allowed, verified)
        if all(c["pass"] for c in checks) and use_model:
            safe, verdict = sie.guard_check(cand, context, trace)
            checks.append({"check": "sie_safety_model", "pass": safe is not False,
                           "detail": verdict if safe is not None else f"model unavailable ({verdict}); deterministic checks only"})
        ok = all(c["pass"] for c in checks)
        trace.append({"step": "guardrail", "model": f"rules + {sie.GUARD_MODEL}", "mode": "deterministic",
                      "latency_ms": 0, "input": cand[:160], "output": {"status": "PASS" if ok else "BLOCKED",
                                                                      "checks": checks}, "error": None})
        if ok:
            return cand, "PASS", checks
        if i == 0 and polished:
            continue  # polished version failed: fall back to the template
    safe_text = rules.render("other_forwarded", language)
    return safe_text, "BLOCKED", checks


# ====================================================================== profiles + messages API
class NewTenant(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    flat_number: str = Field(min_length=2, max_length=10)
    phone: str = Field(min_length=10, max_length=16)
    monthly_rent: int = Field(ge=0, le=10_000_000)
    security_deposit: int = Field(ge=0, le=100_000_000)
    preferred_language: str = "English"
    aliases: str = Field(default="", max_length=300)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        v = re.sub(r"[\s\-()]", "", v)
        if re.fullmatch(r"\d{10}", v):
            v = "+91" + v
        elif re.fullmatch(r"91\d{10}", v):
            v = "+" + v
        if not re.fullmatch(r"\+\d{10,15}", v):
            raise ValueError("phone must look like +919845000103 or a 10-digit mobile number")
        return v

    @field_validator("flat_number")
    @classmethod
    def _flat(cls, v: str) -> str:
        m = re.fullmatch(r"\s*([A-Za-z])\s*[-\s]?\s*(\d{2,4})\s*", v)
        if not m:
            raise ValueError("flat number must look like A-101")
        return f"{m.group(1).upper()}-{m.group(2)}"

    @field_validator("preferred_language")
    @classmethod
    def _lang(cls, v: str) -> str:
        if v not in rules.LANGUAGES:
            raise ValueError("language must be one of " + ", ".join(rules.LANGUAGES))
        return v

    @field_validator("name", "aliases")
    @classmethod
    def _strip(cls, v: str) -> str:
        return re.sub(r"[<>]", "", v).strip()


@app.get("/api/status")
def api_status():
    return {**sie.status(), "llm_polish": bool(LLM_API_KEY),
            "presets": [{"id": k, "phone": v["phone"], "title": v["title"], "busy": v.get("busy"),
                         "kind": _attachment_type(v["file"]) or "text"} for k, v in PRESETS.items()]}


@app.post("/api/reset")
def api_reset():
    """Make the app fresh: wipe chats, tickets, added tenants, ledger changes, IoT state and uploaded files."""
    dbm.reset_db()
    removed = 0
    for f in UPLOADS.iterdir():
        if f.is_file() and f.name != ".gitkeep":
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
    return {"ok": True, "uploads_removed": removed}


@app.get("/api/profiles")
def api_profiles():
    with dbm.get_db() as db:
        profiles = dbm.get_profiles(db)
        last = {r["profile_phone"]: dict(r) for r in db.execute(
            "SELECT m.profile_phone, m.id, m.text, m.sender, m.attachment_type FROM messages m JOIN "
            "(SELECT profile_phone, MAX(id) mid FROM messages GROUP BY profile_phone) x ON m.id = x.mid")}
        for p in profiles:
            p["last_message"] = last.get(p["phone"])
    return {"profiles": profiles}


@app.post("/api/profiles", status_code=201)
def api_add_profile(body: NewTenant):
    with dbm.get_db() as db:
        if dbm.get_profile_by_phone(db, body.phone):
            raise HTTPException(409, f"A profile with phone {body.phone} already exists")
        if db.execute("SELECT 1 FROM profiles WHERE flat_number=?", (body.flat_number,)).fetchone():
            raise HTTPException(409, f"Flat {body.flat_number} already has a tenant")
        cur = db.execute(
            "INSERT INTO profiles (role, name, phone, flat_number, aliases, preferred_language, monthly_rent, "
            "security_deposit, arrears_amount, rent_status) VALUES ('TENANT',?,?,?,?,?,?,?,0,'PENDING')",
            (body.name, body.phone, body.flat_number, body.aliases, body.preferred_language, body.monthly_rent,
             body.security_deposit))
        pid = cur.lastrowid
        dbm.add_message(db, body.phone, "ESTATE_MANAGER",
                        f"Namaste {body.name}. This is the Estate Manager for your flat {body.flat_number}. "
                        "Send rent screenshots, voice notes, photos of issues or any question here.")
        owner = dbm.get_by_role(db, "OWNER")
        if owner:
            dbm.add_message(db, owner["phone"], "ESTATE_MANAGER",
                            f"New tenant added: {body.name}, flat {body.flat_number}, rent ₹{rules.inr(body.monthly_rent)}"
                            f"/month, deposit ₹{rules.inr(body.security_deposit)}. They can now message me on WhatsApp.")
        return {"ok": True, "profile": dbm.get_profile(db, pid)}


@app.get("/api/ledger")
def api_ledger():
    with dbm.get_db() as db:
        tenants = dbm.get_tenants(db)
    outstanding = sum(rules.amount_due(t) for t in tenants if t["rent_status"] != "PAID") + \
        sum(int(t["arrears_amount"] or 0) for t in tenants if t["rent_status"] == "PAID")
    return {"tenants": tenants, "summary": {
        "total_rent": sum(int(t["monthly_rent"] or 0) for t in tenants),
        "paid": sum(1 for t in tenants if t["rent_status"] == "PAID"),
        "pending": sum(1 for t in tenants if t["rent_status"] == "PENDING"),
        "overdue": sum(1 for t in tenants if t["rent_status"] == "OVERDUE"),
        "outstanding": outstanding}}


def ticket_actions(t: dict) -> list[dict[str, str]]:
    status, cat, sub = t["status"], t["category"], t.get("sub_category")
    intent = (t.get("extracted") or {}).get("intent")
    if cat == "WATER_MOTOR":
        return []  # safety rules are final: no owner override for dry-run or power protection
    if status == "HELD_BY_RULE":
        label = "Override & Dispatch" if sub in ("PLUMBING", "ELECTRICAL") else "Override & Arrange Repair"
        return [{"action": "OVERRIDE_HOLD", "label": label, "style": "warn"},
                {"action": "REJECT", "label": "Keep on Hold", "style": "ghost"}]
    if status != "PENDING_OWNER_APPROVAL":
        return []
    if cat == "RENT_PAYMENT" and intent == "PROMISE_TO_PAY":
        return [{"action": "REMIND", "label": "Send Reminder", "style": "primary"},
                {"action": "ACKNOWLEDGE", "label": "Acknowledge", "style": "ghost"}]
    if cat == "RENT_PAYMENT":
        return [{"action": "APPROVE", "label": "Verify & Mark Paid", "style": "primary"},
                {"action": "REJECT", "label": "Not Received", "style": "danger"}]
    if cat == "MAINTENANCE" and sub in ("PLUMBING", "ELECTRICAL"):
        return [{"action": "APPROVE", "label": "Approve & Dispatch Vendor", "style": "primary"},
                {"action": "REJECT", "label": "Reject", "style": "danger"}]
    if cat == "MAINTENANCE":
        return [{"action": "ACKNOWLEDGE", "label": "Acknowledge & Arrange Repair", "style": "primary"},
                {"action": "REJECT", "label": "Reject", "style": "danger"}]
    if cat == "VACATE_NOTICE":
        return [{"action": "ACKNOWLEDGE", "label": "Acknowledge & Review Settlement", "style": "primary"}]
    if cat == "OTHER_INFO":
        return [{"action": "APPROVE", "label": "Send Drafted Reply", "style": "primary"},
                {"action": "REJECT", "label": "Dismiss", "style": "ghost"}]
    return []


@app.get("/api/messages")
def api_messages(phone: str, after_id: int = 0):
    with dbm.get_db() as db:
        msgs = dbm.get_messages(db, phone, after_id)
        profile = dbm.get_profile_by_phone(db, phone)
        is_owner = bool(profile and profile["role"] == "OWNER")
        cache: dict[int, dict] = {}
        for m in msgs:
            tid = m.get("ticket_id")
            if not tid:
                continue
            if tid not in cache:
                cache[tid] = dbm.get_ticket(db, tid) or {}
            t = cache[tid]
            m["ticket"] = {"id": tid, "status": t.get("status"), "category": t.get("category"),
                           "sub_category": t.get("sub_category"), "confidence_score": t.get("confidence_score"),
                           "guardrail_status": t.get("guardrail_status")}
            m["actions"] = ticket_actions(t) if (is_owner and m["sender"] == "ESTATE_MANAGER") else []
    return {"messages": msgs}


@app.get("/api/tickets/latest-trace")
def api_latest_trace(limit: int = 15):
    limit = max(1, min(limit, 50))
    with dbm.get_db() as db:
        ids = [r[0] for r in db.execute("SELECT id FROM tickets ORDER BY id DESC LIMIT ?", (limit,))]
        out = []
        for tid in ids:
            t = dbm.get_ticket(db, tid)
            tenant = dbm.get_profile(db, t["tenant_profile_id"])
            vendor = dbm.get_profile(db, t["assigned_vendor_id"])
            out.append({
                "id": t["id"], "created_at": t["created_at"], "sender_phone": t["sender_phone"],
                "category": t["category"], "sub_category": t["sub_category"], "status": t["status"],
                "confidence_score": t["confidence_score"], "guardrail_status": t["guardrail_status"],
                "reply_language": t["reply_language"], "draft_reply": t["draft_reply"],
                "attachment_url": t["attachment_url"],
                "tenant": {"name": tenant["name"], "flat_number": tenant["flat_number"]} if tenant else None,
                "vendor": vendor["name"] if vendor else None,
                "extracted_json": t["extracted"], "sie_trace_json": t["trace"]})
    return {"sie": sie.status(), "tickets": out}


# ====================================================================== incoming message
@app.post("/api/messages")
def api_post_message(phone: str = Form(""), text: str = Form(""), preset_id: Optional[int] = Form(None),
                     file: Optional[UploadFile] = File(None)):
    attachment_url, kind = None, None
    if preset_id is not None:
        preset = PRESETS.get(int(preset_id))
        if not preset:
            raise HTTPException(404, "Unknown preset")
        phone, text = preset["phone"], preset["text"]
        if preset["file"]:
            src = ASSETS / preset["file"]
            if not src.exists():
                ensure_assets()
            dest_name = f"{uuid.uuid4().hex[:10]}_{preset['file']}"
            shutil.copyfile(src, UPLOADS / dest_name)
            attachment_url, kind = f"/uploads/{dest_name}", _attachment_type(preset["file"])
    elif file is not None and file.filename:
        ext = Path(file.filename).suffix.lower()
        if ext not in EXT_TYPES:
            raise HTTPException(400, f"Unsupported file type {ext}. Allowed: {', '.join(EXT_TYPES)}")
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File too large (max 15 MB)")
        dest_name = f"{uuid.uuid4().hex[:10]}{ext}"
        (UPLOADS / dest_name).write_bytes(data)
        attachment_url, kind = f"/uploads/{dest_name}", EXT_TYPES[ext]

    phone = (phone or "").strip()
    text = (text or "").strip()[:4000]
    if not re.fullmatch(r"\+\d{10,15}", phone):
        raise HTTPException(400, "phone is required (e.g. +919845000101)")
    if not text and not attachment_url:
        raise HTTPException(400, "Send some text or attach a file")

    # phase 1: store the user's message and take a snapshot of the data the pipeline needs
    with dbm.get_db() as db:
        dbm.add_message(db, phone, "USER", text, attachment_url, kind)
        sender = dbm.get_profile_by_phone(db, phone)
    role = sender["role"] if sender else "UNKNOWN"

    # Voice notes from the owner and vendors are transcribed first so they can be routed like typed text.
    trace: list[dict] = []
    transcript = None
    if kind == "audio" and role in ("OWNER", "PLUMBER", "ELECTRICIAN"):
        path = _local_path(attachment_url)
        transcript = sie.transcribe(path, trace) if path else ""
    said = "\n".join(x for x in (text, transcript) if x)
    if kind == "audio" and transcript is not None and not said.strip():
        return {"ok": True, "phone": phone, **_voice_unclear(sender, phone)}

    if role == "OWNER":
        result = route_owner_message(sender, phone, text, said, attachment_url, kind, transcript, trace)
    elif role in ("PLUMBER", "ELECTRICIAN"):
        result = handle_vendor_message(sender, said, trace)
    else:
        result = handle_tenant_message(sender, phone, text, attachment_url, kind)
    return {"ok": True, "phone": phone, **({"transcript": transcript} if transcript else {}), **result}


def _voice_unclear(sender: dict | None, phone: str) -> dict:
    with dbm.get_db() as db:
        dbm.add_message(db, phone, "ESTATE_MANAGER", rules.render("voice_unclear", dbm.language_for(sender)))
    return {"ticket_id": None, "status": "VOICE_UNCLEAR"}


_OWNER_QUERY_RE = re.compile(
    r"\b(who|kisne|kaun|yaaru|status|summary|ledger|report|collection|kitna|kitne|eshtu|how many|how much|"
    r"open tickets?|tickets?|pending approvals?|help|madad|sahayya)\b|किसने|कौन|ಯಾರು|ಸ್ಥಿತಿ|स्थिति|टिकट|ಟಿಕೆಟ್", re.I)


def route_owner_message(owner: dict, phone: str, text: str, said: str, attachment_url: str | None,
                        kind: str | None, transcript: str | None, trace: list) -> dict:
    """The owner can query, run the motor, or forward something a tenant sent (photo, receipt, complaint)."""
    if rules.is_water_motor_request(said):
        return handle_water_motor(owner, phone, said, trace, attachment_url)
    with dbm.get_db() as db:
        cutoff = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        waiting = db.execute("SELECT 1 FROM tickets WHERE sender_phone=? AND status='NEEDS_CLARIFICATION' "
                             "AND created_at>=?", (phone, cutoff)).fetchone()
        flats = [t["flat_number"] for t in dbm.get_tenants(db)]
    answering_flat = bool(waiting and rules.explicit_flats(said, flats))
    forwarded = bool(attachment_url and kind in ("image", "pdf"))
    if not forwarded and not answering_flat and _OWNER_QUERY_RE.search(said):
        return handle_owner_message(owner, phone, said)
    if forwarded or answering_flat or rules.keyword_routes(said, False):
        return handle_tenant_message(owner, phone, text, attachment_url, kind, pre_transcript=transcript,
                                     trace=trace)
    return handle_owner_message(owner, phone, said)


# ---------------------------------------------------------------------- tenant pipeline
def handle_tenant_message(sender: dict | None, phone: str, text: str, attachment_url: str | None,
                          kind: str | None, pre_transcript: str | None = None, trace: list | None = None) -> dict:
    """Pipeline for anything that is about a flat: from a tenant, or forwarded by the owner."""
    trace = trace if trace is not None else []
    with dbm.get_db() as db:
        tenants = dbm.get_tenants(db)
        owner = dbm.get_by_role(db, "OWNER")
        vendors = {r: dbm.get_by_role(db, r) for r in ("PLUMBER", "ELECTRICIAN")}
        cutoff = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        pending_row = db.execute(
            "SELECT id FROM tickets WHERE sender_phone=? AND status='NEEDS_CLARIFICATION' AND created_at>=? "
            "ORDER BY id DESC LIMIT 1", (phone, cutoff)).fetchone()
        pending = dbm.get_ticket(db, pending_row[0]) if pending_row else None
        approved_utrs = {(dbm.get_ticket(db, r[0]) or {}).get("extracted", {}).get("utr_id")
                         for r in db.execute("SELECT id FROM tickets WHERE category='RENT_PAYMENT' AND status='APPROVED'")}

    # phase 2a: multimodal understanding (SIE STT / OCR)
    transcript = ocr_text = ""
    path = _local_path(attachment_url)
    if path and kind == "audio":
        transcript = pre_transcript if pre_transcript is not None else sie.transcribe(path, trace)
    elif path and kind in ("image", "pdf"):
        ocr_text = sie.ocr(path, kind, trace)
    if kind == "audio" and not (text or "").strip() and not (transcript or "").strip():
        return _voice_unclear(sender, phone)

    merge_ticket = None
    known_flats = [t["flat_number"] for t in tenants]
    if pending and not attachment_url and rules.explicit_flats(text, known_flats):
        merge_ticket = pending  # sender is answering "which flat number is this for?"
        ex = pending["extracted"]
        transcript = transcript or ex.get("transcript", "")
        ocr_text = ocr_text or ex.get("ocr_text", "")
        attachment_url = pending.get("attachment_url")
        kind = _attachment_type(attachment_url)
        prior_text = ex.get("user_text", "")
        trace.append({"step": "clarification_merge", "model": "deterministic", "mode": "workflow", "latency_ms": 0,
                      "input": text, "output": f"merged with ticket #{pending['id']} (NEEDS_CLARIFICATION)",
                      "error": None})
        text_for_analysis = "\n".join(x for x in (prior_text, text) if x)
    else:
        text_for_analysis = text
    combined = "\n".join(x for x in (text_for_analysis, transcript, ocr_text) if x).strip()

    # reply in the style the person wrote or spoke in; documents alone keep their last-used language
    lang_signal = "\n".join(x for x in (text_for_analysis, transcript) if x)
    detected = rules.detect_language(lang_signal, None) if lang_signal else None
    language = detected or dbm.language_for(sender)
    trace.append({"step": "language", "model": "deterministic", "mode": "workflow", "latency_ms": 0,
                  "input": _short(lang_signal, 80) or "(no text: document only)",
                  "output": {"detected": detected, "reply_language": language}, "error": None})
    if detected and sender:
        with dbm.get_db() as db:
            dbm.set_last_language(db, phone, detected)

    # phase 2b: IoT water motor requests are building-level and never need a flat match
    if rules.is_water_motor_request(lang_signal):
        return handle_water_motor(sender, phone, combined, trace, attachment_url)

    # phase 2c: structured extraction (SIE NER) + paid/remaining disambiguation
    ents = sie.extract_entities(combined, trace)
    amounts = rules.split_amounts(combined)
    if amounts["paid"] is not None:
        ents["amount"] = amounts["paid"]
        ents.setdefault("source", {})["amount"] = "context:payment_verb"
    elif ents.get("amount") is not None and ents["amount"] in amounts["remaining_values"]:
        ents["amount"] = None  # the only amount mentioned is a balance, never treat it as paid
        ents.setdefault("source", {})["amount"] = "dropped:balance_amount"
    ents["amount_remaining"] = amounts["remaining"]
    trace.append({"step": "amount_context", "model": "deterministic", "mode": "workflow", "latency_ms": 0,
                  "input": _short(combined, 120), "output": amounts["spans"], "error": None})

    # phase 2d: routing (keywords first, SIE classifier when ambiguous); one message can carry several intents
    routes = rules.keyword_routes(combined, bool(attachment_url),
                                  secondary_text="\n".join(x for x in (text_for_analysis, transcript) if x))
    if routes:
        for r in routes:
            r["decided_by"] = "deterministic_keywords"
        trace.append({"step": "classify", "model": sie.CLASSIFY_MODEL, "mode": "skipped", "latency_ms": 0,
                      "input": combined[:120],
                      "output": [{"category": r["category"], "sub_category": r["sub_category"],
                                  "intent": r["intent"], "keywords": r["keywords"][:8]} for r in routes],
                      "error": "skipped: deterministic keyword workflow matched (saves an inference call)"})
    else:
        cls = sie.classify(combined, trace) if combined else None
        if cls:
            cat, sub, score = cls
            intent = "REPAIR" if cat == "MAINTENANCE" else ("VACATE" if cat == "VACATE_NOTICE" else
                                                            ("PAYMENT_CLAIM" if cat == "RENT_PAYMENT" else "QUESTION"))
            routes = [{"category": cat, "sub_category": sub, "intent": intent, "keywords": [],
                       "decided_by": f"sie_zero_shot_classifier ({score:.2f})"}]
        else:
            routes = [{"category": "OTHER_INFO", "sub_category": None, "intent": "QUESTION", "keywords": [],
                       "decided_by": "default"}]

    # phase 2e: who is this about? (SIE reranker + deterministic identity rules)
    ranked = sie.rerank_tenants(combined or text, tenants, trace)
    match = rules.resolve_flat(sender, combined, tenants, ranked)
    tenant = match["tenant"]
    confidence = float(match["confidence"])
    name = _first_name(sender) if sender else ""
    from_owner = bool(sender and sender["role"] == "OWNER")

    base_extracted: dict[str, Any] = {
        "user_text": text_for_analysis, "transcript": transcript,
        "ocr_text": ocr_text, "combined_text": combined, "entities": ents.get("entities", []),
        "amount": ents.get("amount"), "amount_paid": amounts["paid"], "amount_remaining": amounts["remaining"],
        "utr_id": ents.get("utr_id"), "date": ents.get("date"),
        "person": ents.get("person"), "issue_type": ents.get("issue_type"), "field_sources": ents.get("source"),
        "match": {"flat_number": tenant["flat_number"] if tenant else None,
                  "tenant_name": tenant["name"] if tenant else None, "method": match["method"],
                  "confidence": confidence, "explicit_flats": match["explicit_flats"],
                  "candidates": [{k: r[k] for k in ("flat_number", "name", "score")} for r in ranked[:5]]},
        "language": language,
        "intents_detected": [r["category"] + (f"/{r['sub_category']}" if r["sub_category"] else "") for r in routes],
    }
    owner_phone = owner["phone"] if owner else None
    gate = {"rule": "flat_confidence_threshold", "value": confidence, "threshold": rules.CONFIDENCE_THRESHOLD,
            "result": "pass" if confidence >= rules.CONFIDENCE_THRESHOLD else "NEEDS_CLARIFICATION"}

    # ---------------- rule 1: confidence gate (one clarification ticket, all intents remembered)
    if confidence < rules.CONFIDENCE_THRESHOLD or tenant is None:
        reply = rules.render("clarify", language)
        reply, gstatus, _ = guarded_reply(reply, combined, _allowed_amounts(), False, language, trace)
        ex = dict(base_extracted, intent=routes[0]["intent"], routing=routes[0], rules=[gate])
        item = {"fields": dict(tenant_profile_id=None, category=routes[0]["category"],
                               sub_category=routes[0]["sub_category"], status="NEEDS_CLARIFICATION",
                               draft_reply=reply), "extracted": ex, "owner_card": None}
        return _commit_tickets([item], reply, trace, phone, owner_phone, confidence, language, gstatus,
                               attachment_url, merge_ticket)

    flat = tenant["flat_number"]
    sender_label = (f"you (forwarded by owner {sender['name']})" if from_owner else
                    f"{sender['name']} (registered tenant)" if sender else f"Unknown number {phone}")
    ctx = {
        "tenant": tenant, "ents": ents, "combined": combined, "language": language, "t_name": name or "",
        "flat": flat, "sender_label": sender_label, "attachment_url": attachment_url, "vendors": vendors,
        "approved_utrs": approved_utrs, "trace": trace,
        "conf_line": f"Match: {flat}, confidence {confidence:.2f} ({match['method'].replace('_', ' ')})",
        "proof_line": {"image": "Photo attached", "pdf": "PDF attached", "audio": "Voice note attached"}.get(
            kind or "", "No attachment"),
    }
    items, replies, allowed = [], [], _allowed_amounts(tenant, extra=[ents.get("amount")])
    multi = len(routes) > 1
    for route in routes:
        d = _decide_route(route, ctx)
        allowed |= d["allowed"]
        ex = dict(base_extracted, intent=route["intent"], routing=route, rules=[gate] + d["rules"], **d["extra"])
        if multi:
            ex["multi_intent"] = True
        items.append({"fields": dict(tenant_profile_id=tenant["id"], category=route["category"],
                                     sub_category=route["sub_category"], status=d["status"],
                                     assigned_vendor_id=d["vendor"]["id"] if d["vendor"] else None,
                                     draft_reply=d["extra"].get("agent_draft") or d["tenant_reply"]),
                      "extracted": ex, "owner_card": d["owner_card"]})
        replies.append(d["tenant_reply"])
    if multi:
        intro = rules.render("multi_intent_intro", language, count=len(routes))
        tenant_reply = intro + "\n\n" + "\n\n".join(f"{i + 1}. {r}" for i, r in enumerate(replies))
    else:
        tenant_reply = replies[0]
    if from_owner:
        # The owner forwarded this: they get the decision card(s) only. The tenant hears from us after approval.
        reply, gstatus = None, "PASS"
    else:
        reply, gstatus, _ = guarded_reply(tenant_reply, combined, allowed, False, language, trace)
    return _commit_tickets(items, reply, trace, phone, owner_phone, confidence, language, gstatus, attachment_url,
                           merge_ticket)


def _decide_route(route: dict, ctx: dict) -> dict:
    """Apply the deterministic rules for one intent. Returns status, vendor, tenant reply and owner card."""
    tenant, ents, combined, language = ctx["tenant"], ctx["ents"], ctx["combined"], ctx["language"]
    t_name, flat, sender_label = ctx["t_name"], ctx["flat"], ctx["sender_label"]
    conf_line, proof_line, attachment_url = ctx["conf_line"], ctx["proof_line"], ctx["attachment_url"]
    cat, sub, intent = route["category"], route["sub_category"], route["intent"]
    status, vendor, owner_card, tenant_reply = "PENDING_OWNER_APPROVAL", None, None, None
    rules_log: list[dict] = []
    extra: dict[str, Any] = {}
    allowed: set[int] = set()

    # ---------------- rule 2: rent
    if cat == "RENT_PAYMENT" and intent == "PROMISE_TO_PAY":
        when = ents.get("date") or {"hi": "कुछ दिनों में", "hl": "kuch dinon mein", "kn": "ಕೆಲವು ದಿನಗಳಲ್ಲಿ",
                                    "kl": "kelavu dinagalalli"}.get(
            rules.lang_key(language), "in a few days")
        due = rules.amount_due(tenant)
        extra["promise"] = {"when": when, "due": due}
        tenant_reply = rules.render("rent_promise_ack", language, name=t_name, when=when)
        owner_card = (f"Rent delay notice: Flat {flat} ({tenant['name']})\nTenant says they will pay: {when}\n"
                      f"Amount due: ₹{rules.inr(due)}\nTheir words: “{_short(combined)}”\n{conf_line}")
    elif cat == "RENT_PAYMENT":
        amount, utr, remaining = ents.get("amount"), ents.get("utr_id"), ents.get("amount_remaining")
        due = rules.amount_due(tenant)
        short = bool(amount and amount < due)
        dup = bool(utr and utr in ctx["approved_utrs"])
        consistent = (amount + remaining == due) if (amount and remaining) else None
        extra["payment_check"] = {"amount_due": due, "amount_claimed": amount, "amount_remaining_claimed": remaining,
                                  "paid_plus_remaining_matches_due": consistent, "short_payment": short,
                                  "shortfall": (due - amount) if short else 0, "duplicate_utr": dup,
                                  "has_proof": bool(attachment_url)}
        rules_log.append({"rule": "amount_vs_due", "due": due, "claimed": amount, "remaining_stated": remaining,
                          "result": "SHORT_PAYMENT" if short else ("NO_AMOUNT_STATED" if not amount else "OK")})
        if dup:
            rules_log.append({"rule": "duplicate_utr", "utr": utr, "result": "UTR already used on an approved payment"})
        if remaining:
            allowed |= {remaining, (amount or 0) + remaining}
        remaining_word = {"hi": "शेष", "hl": "baaki", "kn": "ಬಾಕಿ", "kl": "baaki"}.get(rules.lang_key(language),
                                                                                   "remaining")
        details = ", ".join(x for x in (f"₹{rules.inr(amount)}" if amount else None,
                                        f"{remaining_word} ₹{rules.inr(remaining)}" if remaining else None,
                                        f"UTR {utr}" if utr else None, ents.get("date")) if x)
        if not details:
            details = {"hi": "बिना स्क्रीनशॉट", "hl": "bina screenshot", "kn": "ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಇಲ್ಲದೆ",
                       "kl": "screenshot illade"}.get(
                rules.lang_key(language), "no screenshot")
        tenant_reply = rules.render("rent_received", language, name=t_name, flat=flat, details=details)
        if short:
            tenant_reply += "\n" + rules.render("rent_short_note", language, amount=amount, due=due)
        flags = []
        if short:
            flags.append(f"Short payment: ₹{rules.inr(amount)} vs due ₹{rules.inr(due)} "
                         f"(shortfall ₹{rules.inr(due - amount)})")
        if remaining:
            flags.append(f"Tenant says remaining: ₹{rules.inr(remaining)}" +
                         ("" if consistent is None else
                          " (paid + remaining matches the due amount)" if consistent else
                          f" (paid + remaining = ₹{rules.inr(amount + remaining)}, does not match due ₹{rules.inr(due)})"))
        if dup:
            flags.append(f"UTR {utr} was already used on an approved payment")
        if not attachment_url:
            flags.append("Tenant says paid, no screenshot. Please check your bank before verifying.")
        owner_card = "\n".join([
            f"Rent payment: Flat {flat} ({tenant['name']})",
            f"Amount paid: {'₹' + rules.inr(amount) if amount else 'not stated'}, due: ₹{rules.inr(due)}",
            f"UTR: {utr or '-'}, date: {ents.get('date') or '-'}",
            f"From: {sender_label}. {proof_line}", conf_line, *flags])

    # ---------------- rule 3: maintenance
    elif cat == "MAINTENANCE":
        vendors = ctx["vendors"]
        emergency = rules.is_emergency(combined)
        vendor = vendors.get("PLUMBER") if sub == "PLUMBING" else vendors.get("ELECTRICIAN") if sub == "ELECTRICAL" else None
        hold = rules.arrears_hold(tenant, emergency)
        issue = rules.issue_word(sub, language)
        summary = _issue_summary(ents, combined)
        extra.update({"emergency": emergency, "issue_summary": summary, "vendor": vendor["name"] if vendor else None})
        rules_log.append({"rule": "arrears_hold", "arrears": tenant["arrears_amount"],
                          "limit": rules.ARREARS_HOLD_LIMIT, "emergency": emergency,
                          "result": "HELD_BY_RULE" if hold else "pass"})
        head = f"{'EMERGENCY. ' if emergency else ''}{sub.title()} issue: Flat {flat} ({tenant['name']})"
        vendor_line = f"Vendor: {vendor['name']} ({vendor['phone']})" if vendor else "Vendor: none (general repair)"
        if hold:
            status = "HELD_BY_RULE"
            tenant_reply = rules.render("maint_hold", language, name=t_name, issue=issue, flat=flat,
                                        arrears=tenant["arrears_amount"])
            owner_card = "\n".join([head, f"Issue: {summary}", vendor_line,
                                    f"Held by rule: arrears ₹{rules.inr(tenant['arrears_amount'])} > "
                                    f"₹{rules.inr(rules.ARREARS_HOLD_LIMIT)} and not an emergency. "
                                    "Tenant has been informed. Vendor not dispatched.",
                                    f"From: {sender_label}. {proof_line}", conf_line])
        else:
            tenant_reply = rules.render("maint_received", language, name=t_name, issue=issue, flat=flat)
            owner_card = "\n".join([head, f"Issue: {summary}", vendor_line,
                                    f"Arrears: ₹{rules.inr(tenant['arrears_amount'])} (rule passed)",
                                    f"From: {sender_label}. {proof_line}", conf_line])

    # ---------------- rule 4: vacate
    elif cat == "VACATE_NOTICE":
        move_out = None
        for d in ents.get("dates") or []:
            move_out = rules.parse_date(d)
            if move_out:
                break
        vc = rules.vacate_check(tenant, move_out)
        extra["vacate"] = vc
        rules_log.append({"rule": "notice_period", "notice_days": vc["notice_days"],
                          "required": rules.NOTICE_PERIOD_DAYS,
                          "result": "OK" if vc["notice_ok"] else ("NO_DATE" if move_out is None else "SHORT_NOTICE")})
        rules_log.append({"rule": "settlement", "formula": "security_deposit - arrears_amount",
                          "result": vc["estimated_refund"]})
        past = bool(move_out and vc["notice_days"] is not None and vc["notice_days"] < 0)
        if past:
            rules_log[-2]["result"] = "DATE_IN_PAST"
            date_part, notice_line = "", rules.render("notice_past", language, date=f"{move_out:%d %b %Y}")
        elif move_out:
            date_part = {"hi": f"({move_out:%d-%m-%Y})", "kn": f"({move_out:%d-%m-%Y})"}.get(
                rules.lang_key(language), f"(move-out {move_out:%d %b %Y})")
            notice_line = rules.render("notice_ok" if vc["notice_ok"] else "notice_short", language,
                                       days=vc["notice_days"])
        else:
            date_part, notice_line = "", rules.render("notice_need_date", language)
        tenant_reply = rules.render("vacate_received", language, name=t_name, flat=flat, date_part=date_part,
                                    notice_line=notice_line)
        allowed |= {vc["estimated_refund"], vc["security_deposit"], vc["arrears_amount"]}
        owner_card = "\n".join([
            f"Vacate notice: Flat {flat} ({tenant['name']})",
            f"Move-out: {move_out:%d %b %Y}" if move_out else "Move-out date: not given (asked tenant)",
            ("Move-out date is in the past, asked tenant to confirm" if past else
             f"Notice: {vc['notice_days']} days ({'meets' if vc['notice_ok'] else 'below'} the 30-day rule)"
             if move_out else "Notice period: cannot check yet"),
            f"Settlement: deposit ₹{rules.inr(vc['security_deposit'])} - arrears ₹{rules.inr(vc['arrears_amount'])} "
            f"= estimated refund ₹{rules.inr(vc['estimated_refund'])}",
            f"From: {sender_label}", conf_line])

    # ---------------- rule 5: other info (auto-answer simple things, escalate the rest)
    else:
        if intent in ("GREETING", "THANKS", "DUE_QUERY"):
            key = {"GREETING": "greeting", "THANKS": "thanks", "DUE_QUERY": "due_info"}[intent]
            tenant_reply = rules.render(key, language, name=t_name, flat=flat, rent=tenant["monthly_rent"],
                                        status=tenant["rent_status"], arrears=tenant["arrears_amount"],
                                        deposit=tenant["security_deposit"])
            status = "RESOLVED"
            rules_log.append({"rule": "auto_answer", "intent": intent,
                              "result": "answered by Estate Manager, owner not disturbed"})
        else:
            trace = ctx["trace"]
            base_allowed = _allowed_amounts(tenant, extra=[ents.get("amount")])
            draft = _agent_draft(tenant, combined, language, trace) or rules.render("other_forwarded", language)
            draft, dstatus, _ = guarded_reply(draft, combined, base_allowed, False, language, trace)
            extra["agent_draft"] = draft
            tenant_reply = rules.render("other_forwarded", language)
            owner_card = "\n".join([f"Tenant question: Flat {flat} ({tenant['name']})",
                                    f"Message: “{_short(combined, 300)}”", f"Drafted reply ({language}):",
                                    f"“{draft}”", f"Draft guardrail: {dstatus}", conf_line])
    return {"status": status, "vendor": vendor, "owner_card": owner_card, "tenant_reply": tenant_reply,
            "rules": rules_log, "extra": extra, "allowed": allowed}

def _short(s: str, n: int = 160) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n] + "…"


def _issue_summary(ents: dict, combined: str) -> str:
    issue = ents.get("issue_type")
    base = _short(combined, 140)
    return f"{issue} — “{base}”" if issue and issue.lower() not in base.lower()[:60] else f"“{base}”"


def _agent_draft(tenant: dict, question: str, language: str, trace: list) -> str | None:
    script = {"Hindi": "Hindi in Devanagari script", "Hinglish": "Hinglish (Hindi written in Latin script)",
              "Kannada": "Kannada in Kannada script",
              "Kanglish": "Kanglish (Kannada written in Latin script, mixed with English words)"}.get(
        language, "simple English")
    prompt = (
        "You are Estate Manager, a polite WhatsApp assistant for an Indian apartment owner.\n"
        f"Tenant {tenant['name']} of flat {tenant['flat_number']} wrote: \"{question[:800]}\"\n"
        f"Facts you may use: monthly rent ₹{tenant['monthly_rent']}, pending dues ₹{tenant['arrears_amount']}, "
        f"rent status {tenant['rent_status']}, security deposit ₹{tenant['security_deposit']}, notice period 30 days.\n"
        "Rules: never promise refunds, discounts, waivers, dates or money on behalf of the owner; if unsure, say the "
        "owner will confirm. Do not invent amounts.\n"
        f"Reply in {script}, at most 2 short sentences. Output only the reply text.")
    return sie.chat(prompt, trace, step="generate_draft")


def _commit_tickets(items: list[dict], reply: str, trace: list, phone: str, owner_phone: str | None,
                    confidence: float, language: str, gstatus: str, attachment_url: str | None,
                    merge_ticket: dict | None) -> dict:
    """Phase 3: write one ticket per intent plus the outgoing messages in one short transaction.

    The tenant gets a single combined reply (linked to the first ticket); the owner gets one card per ticket so
    each intent keeps its own action buttons.
    """
    ids: list[int] = []
    with dbm.get_db() as db:
        for i, item in enumerate(items):
            fields = dict(item["fields"], sender_phone=phone, confidence_score=round(confidence, 4),
                          extracted_json=item["extracted"], reply_language=language, guardrail_status=gstatus,
                          sie_trace_json=trace, attachment_url=attachment_url)
            if merge_ticket and i == 0:
                tid = merge_ticket["id"]
                fields["sie_trace_json"] = merge_ticket["trace"] + [{"step": "clarification received", "model": "",
                                                                     "mode": "workflow", "latency_ms": 0, "input": "",
                                                                     "output": None, "error": None}] + trace
                dbm.update_ticket(db, tid, **fields)
            else:
                tid = dbm.create_ticket(db, **fields)
            ids.append(tid)
        if len(ids) > 1:  # cross-link the tickets created from one message
            for tid in ids:
                t = dbm.get_ticket(db, tid)
                ex = t["extracted"]
                ex["related_ticket_ids"] = [x for x in ids if x != tid]
                dbm.update_ticket(db, tid, extracted_json=ex)
        if reply:
            dbm.add_message(db, phone, "ESTATE_MANAGER", reply, None, None, ids[0])
        for tid, item in zip(ids, items):
            if item["owner_card"] and owner_phone:
                card = item["owner_card"]
                if len(ids) > 1:
                    card = f"[{ids.index(tid) + 1} of {len(ids)} from one message]\n" + card
                dbm.add_message(db, owner_phone, "ESTATE_MANAGER", card, attachment_url,
                                _attachment_type(attachment_url), tid)
        tickets = [dbm.get_ticket(db, tid) for tid in ids]
    first = tickets[0]
    return {"ticket_id": first["id"], "status": first["status"], "category": first["category"],
            "confidence_score": first["confidence_score"],
            "tickets": [{"ticket_id": t["id"], "category": t["category"], "sub_category": t["sub_category"],
                         "status": t["status"]} for t in tickets]}


# ---------------------------------------------------------------------- IoT water motor
def handle_water_motor(sender: dict | None, phone: str, text: str, trace: list,
                       attachment_url: str | None = None) -> dict:
    """Deterministic motor control on the simulated water system. Never calls a model for the decision."""
    role = sender["role"] if sender else "UNKNOWN"
    detected = rules.detect_language(text, None)
    language = detected or dbm.language_for(sender)
    if detected and sender:
        with dbm.get_db() as db:
            dbm.set_last_language(db, phone, detected)
    if role not in ("TENANT", "OWNER"):
        reply = rules.render("motor_not_allowed", language)
        with dbm.get_db() as db:
            dbm.add_message(db, phone, "ESTATE_MANAGER", reply)
        return {"ticket_id": None, "category": "WATER_MOTOR", "status": "REJECTED"}

    with dbm.get_db() as db:
        before = dbm.get_iot(db)
        owner = dbm.get_by_role(db, "OWNER")
        decision = rules.water_motor_decision(before)
        after = dict(before, **decision["new_state"])
        who = f"{sender['name']}" + (f" ({sender['flat_number']})" if sender.get("flat_number") else "")
        for ev in decision["events"]:
            dbm.add_iot_event(db, f"{ev} (requested by {who})")
        if decision["new_state"]:
            dbm.set_iot(db, **decision["new_state"])
        reply = rules.render(decision["reply_key"], language, overhead=after["overhead_level"],
                             sump=after["sump_level"])
        trace.append({"step": "iot_rules", "model": "deterministic", "mode": "workflow", "latency_ms": 0,
                      "input": {"before": before}, "output": {"result": decision["result"],
                                                              "checks": decision["checks"], "after": after},
                      "error": None})
        extracted = {"intent": "WATER_MOTOR", "user_text": text, "combined_text": text, "language": language,
                     "iot_before": before, "iot_after": after, "iot_result": decision["result"],
                     "rules": decision["checks"],
                     "routing": {"category": "WATER_MOTOR", "decided_by": "deterministic_keywords"},
                     "match": {"flat_number": sender.get("flat_number"), "tenant_name": sender["name"],
                               "method": "building_level_request", "confidence": 1.0}}
        tid = dbm.create_ticket(db, tenant_profile_id=sender["id"] if role == "TENANT" else None,
                                sender_phone=phone, category="WATER_MOTOR", sub_category=None,
                                status=decision["status"], confidence_score=1.0, extracted_json=extracted,
                                draft_reply=reply, reply_language=language, guardrail_status="PASS",
                                sie_trace_json=trace, attachment_url=attachment_url)
        dbm.add_message(db, phone, "ESTATE_MANAGER", reply, None, None, tid)
        if decision["owner_note"] and owner and owner["phone"] != phone:
            dbm.add_message(db, owner["phone"], "ESTATE_MANAGER",
                            decision["owner_note"].format(who=who, **after), None, None, tid)
    return {"ticket_id": tid, "status": decision["status"], "category": "WATER_MOTOR", "confidence_score": 1.0,
            "iot_result": decision["result"]}


class IoTUpdate(BaseModel):
    electricity_on: Optional[bool] = None
    sump_level: Optional[int] = None
    overhead_level: Optional[int] = None

    @field_validator("sump_level", "overhead_level")
    @classmethod
    def _level(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v not in rules.TANK_STEPS:
            raise ValueError("level must be one of 0, 25, 50, 75, 100")
        return v


@app.get("/api/iot/state")
def api_iot_state():
    with dbm.get_db() as db:
        return {"state": dbm.get_iot(db), "events": dbm.get_iot_events(db, 12)}


@app.post("/api/iot/state")
def api_iot_update(body: IoTUpdate):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(400, "Send electricity_on, sump_level and/or overhead_level")
    with dbm.get_db() as db:
        if changes.get("electricity_on") is False:
            changes["motor_on"] = False  # a motor cannot run without power
        dbm.set_iot(db, **changes)
        desc = ", ".join(f"{k}={'ON' if v is True else 'OFF' if v is False else str(v) + '%'}" for k, v in changes.items())
        dbm.add_iot_event(db, f"Simulator: {desc}")
        return {"state": dbm.get_iot(db), "events": dbm.get_iot_events(db, 12)}


# ---------------------------------------------------------------------- owner chat
def handle_owner_message(owner: dict | None, phone: str, text: str) -> dict:
    low = text.lower()
    detected = rules.detect_language(text, None)
    lang = detected or dbm.language_for(owner)
    with dbm.get_db() as db:
        if detected:
            dbm.set_last_language(db, phone, detected)
        tenants = dbm.get_tenants(db)
        if re.search(r"ticket|open|request|complain|issue|pending approval|kya chal|टिकट|ಟಿಕೆಟ್", low):
            rows = db.execute("SELECT * FROM tickets WHERE status IN ('PENDING_OWNER_APPROVAL','HELD_BY_RULE',"
                              "'NEEDS_CLARIFICATION') ORDER BY id DESC LIMIT 10").fetchall()
            if rows:
                lines = [rules.render("owner_tickets_head", lang)]
                for r in rows:
                    t = dbm.get_profile(db, r["tenant_profile_id"])
                    lines.append(f"#{r['id']} {r['category'].replace('_', ' ').title()}"
                                 f"{' / ' + r['sub_category'].title() if r['sub_category'] else ''}, "
                                 f"{t['flat_number'] if t else 'flat unknown'}, {r['status'].replace('_', ' ')}")
                reply = "\n".join(lines)
            else:
                reply = rules.render("owner_no_tickets", lang)
        elif re.search(r"rent|paid|pay|due|dues|ledger|who|kisne|kaun|yaaru|baaki|baki|arrear|collection|status|"
                       r"kattilla|kattiddare|किराया|किसने|ಬಾಡಿಗೆ|ಯಾರು", low):
            paid = [t for t in tenants if t["rent_status"] == "PAID"]
            pending = [t for t in tenants if t["rent_status"] == "PENDING"]
            overdue = [t for t in tenants if t["rent_status"] == "OVERDUE"]
            fmt = lambda ts, amt: ", ".join(  # noqa: E731
                f"{t['flat_number']} {t['name']}{' ₹' + rules.inr(rules.amount_due(t)) if amt else ''}" for t in ts) or "-"
            total = sum(rules.amount_due(t) for t in pending + overdue)
            reply = rules.render("owner_rent", lang, month=f"{datetime.now():%b %Y}", paid=fmt(paid, False),
                                 pending=fmt(pending, True), overdue=fmt(overdue, True), total=total)
        else:
            reply = rules.render("owner_help", lang)
        dbm.add_message(db, phone, "ESTATE_MANAGER", reply)
    return {"ticket_id": None, "reply_language": lang}


# ---------------------------------------------------------------------- vendor chat
_DECLINE_RE = re.compile(r"can'?t come|cannot come|can not come|not possible|nahi aa|nahin aa|nahi aaunga|"
                         r"nahi aa paunga|busy|unable|not available|out of station|barakke aagalla|barakke agalla|"
                         r"baroke aagalla|bar(o|a)kagalla|ಬರಲು ಆಗಲ್ಲ|ಬರೋಕಾಗಲ್ಲ|नहीं आ", re.I)
_DONE_RE = re.compile(r"\b(done|fixed|completed|repaired|ho gaya|ho gya|theek kar|thik kar|kaam khatam|"
                      r"sorted|resolved|aaytu|aaythu|fix aaytu|sari maadidini|kelsa mugithu)\b|ಆಯ್ತು|ಸರಿ ಮಾಡಿದ|"
                      r"ठीक कर दिया|हो गया", re.I)


def handle_vendor_message(vendor: dict, text: str, trace: list | None = None) -> dict:
    trace = trace if trace is not None else []
    detected = rules.detect_language(text, None)
    vlang = detected or dbm.language_for(vendor)
    vfirst = vendor["name"].split()[0]
    with dbm.get_db() as db:
        if detected:
            dbm.set_last_language(db, vendor["phone"], detected)
        row = db.execute("SELECT id FROM tickets WHERE assigned_vendor_id=? AND status='APPROVED' "
                         "ORDER BY id DESC LIMIT 1", (vendor["id"],)).fetchone()
        ticket = dbm.get_ticket(db, row[0]) if row else None
        tenant = dbm.get_profile(db, ticket["tenant_profile_id"]) if ticket else None
        owner = dbm.get_by_role(db, "OWNER")
    if not ticket or not tenant:
        with dbm.get_db() as db:
            dbm.add_message(db, vendor["phone"], "ESTATE_MANAGER", rules.render("vendor_no_job", vlang, name=vfirst))
        return {"ticket_id": None}

    if not text:
        text = "(attachment)"
    ents = sie.extract_entities(text, trace)
    lang = dbm.language_for(tenant)  # the tenant hears the update in the style they last used
    issue = rules.issue_word(ticket["sub_category"], lang)
    flat = tenant["flat_number"]
    vname = vendor["name"]
    msgs: list[tuple[str, str]] = []
    new_status = None
    if _DECLINE_RE.search(text):
        kind = "DECLINED"
        tenant_msg = rules.render("vendor_decline", lang, vendor=vname)
        owner_msg = f"{vname} cannot take the job at {flat} (ticket #{ticket['id']}): “{_short(text)}”. " \
                    "Please arrange another vendor or call the tenant."
    elif _DONE_RE.search(text):
        kind, new_status = "DONE", "RESOLVED"
        tenant_msg = rules.render("vendor_done", lang, vendor=vname, issue=issue, flat=flat)
        owner_msg = f"{vname} reports the job at {flat} is done (ticket #{ticket['id']}): “{_short(text)}”."
    elif ents.get("amount"):
        kind = "QUOTE"
        tenant_msg = rules.render("vendor_quote", lang, vendor=vname, amount=ents["amount"], issue=issue, flat=flat) + \
            "\n" + rules.render("vendor_update", lang, vendor=vname, issue=issue, text=_short(text))
        owner_msg = (f"Quote from {vname} for {flat} (ticket #{ticket['id']}): ₹{rules.inr(ents['amount'])}\n"
                     f"Their message: “{_short(text)}”\nThe tenant has been informed.")
    else:
        kind = "UPDATE"
        tenant_msg = rules.render("vendor_update", lang, vendor=vname, issue=issue, text=_short(text))
        owner_msg = f"Update from {vname} for {flat} (ticket #{ticket['id']}): “{_short(text)}”"
    allowed = _allowed_amounts(tenant, extra=[ents.get("amount")])
    tenant_msg, gstatus, _ = guarded_reply(tenant_msg, text, allowed, False, lang, trace, use_model=False)
    msgs += [(tenant["phone"], tenant_msg)]
    if ticket["sender_phone"] not in (tenant["phone"], owner["phone"] if owner else None):
        msgs.append((ticket["sender_phone"], tenant_msg))
    if owner:
        msgs.append((owner["phone"], owner_msg))
    msgs.append((vendor["phone"], rules.render("vendor_ack", vlang, name=vfirst, flat=flat)))

    ex = ticket["extracted"]
    ex.setdefault("vendor_updates", []).append({"at": dbm.now_str(), "vendor": vname, "type": kind, "text": text,
                                                "amount": ents.get("amount")})
    with dbm.get_db() as db:
        fields: dict[str, Any] = {"extracted_json": ex, "sie_trace_json": ticket["trace"] + trace}
        if new_status:
            fields["status"] = new_status
        dbm.update_ticket(db, ticket["id"], **fields)
        for to, m in msgs:
            dbm.add_message(db, to, "ESTATE_MANAGER", m, None, None, ticket["id"])
    return {"ticket_id": ticket["id"], "vendor_update": kind}


# ====================================================================== owner actions
class ActionBody(BaseModel):
    action: str


@app.post("/api/tickets/{ticket_id}/action")
def api_ticket_action(ticket_id: int, body: ActionBody):
    action = body.action.strip().upper()
    if action not in ("APPROVE", "OVERRIDE_HOLD", "REJECT", "ACKNOWLEDGE", "REMIND"):
        raise HTTPException(400, "action must be APPROVE, OVERRIDE_HOLD, REJECT, ACKNOWLEDGE or REMIND")
    with dbm.get_db() as db:
        t = dbm.get_ticket(db, ticket_id)
        if not t:
            raise HTTPException(404, "Ticket not found")
        allowed_actions = {a["action"] for a in ticket_actions(t)}
        if action not in allowed_actions:
            raise HTTPException(409, f"Action {action} is not available for a {t['status']} ticket")
        tenant = dbm.get_profile(db, t["tenant_profile_id"])
        vendor = dbm.get_profile(db, t["assigned_vendor_id"])
        owner = dbm.get_by_role(db, "OWNER")
    if not tenant:
        raise HTTPException(409, "Ticket has no confirmed flat")

    trace: list[dict] = []
    ex = t["extracted"]
    from_tenant = t["sender_phone"] == tenant["phone"]
    # write in the style the tenant used on this ticket; for owner-forwarded tickets, how the tenant last wrote
    lang = (t.get("reply_language") if from_tenant else None) or dbm.language_for(tenant)
    flat = tenant["flat_number"]
    owner_phone = owner["phone"] if owner else None
    name = _first_name(tenant) if (from_tenant or t["sender_phone"] == owner_phone) else ""
    if t["sender_phone"] == owner_phone:
        recipients = [tenant["phone"]]  # the owner forwarded it; the result goes to the tenant only
    else:
        recipients = [t["sender_phone"]] + ([tenant["phone"]] if not from_tenant else [])
    out_msgs: list[tuple[str, str, str | None]] = []
    profile_update: dict[str, Any] | None = None
    new_status = t["status"]
    owner_note = ""
    tenant_text = None
    verified = False
    allowed = _allowed_amounts(tenant, extra=[ex.get("amount")])
    cat, sub = t["category"], t["sub_category"]

    if cat == "RENT_PAYMENT" and action == "APPROVE":
        pay = rules.apply_payment(tenant, ex.get("amount"))
        ex["payment_applied"] = pay
        profile_update = {"arrears_amount": pay["new_arrears"], "rent_status": pay["new_status"]}
        balance_line = rules.render("balance_line", lang, balance=pay["balance"]) if pay["balance"] else ""
        tenant_text = rules.render("rent_confirmed", lang, paid=pay["paid"], flat=flat, name=name,
                                   balance_line=balance_line)
        allowed |= {pay["paid"], pay["balance"], pay["due"]}
        verified, new_status = True, "APPROVED"
        owner_note = (f"Marked paid: {flat} ₹{rules.inr(pay['paid'])}. Ledger → {pay['new_status']}"
                      f"{', balance ₹' + rules.inr(pay['balance']) if pay['balance'] else ''}. Receipt sent to tenant.")
    elif cat == "RENT_PAYMENT" and action == "REJECT":
        tenant_text = rules.render("rent_not_received", lang)
        new_status = "REJECTED"
        owner_note = f"Marked as not received. I've asked {tenant['name']} ({flat}) to re-check and share the UTR."
    elif cat == "RENT_PAYMENT" and action == "REMIND":
        tenant_text = rules.render("rent_reminder", lang, due=rules.amount_due(tenant), flat=flat)
        ex.setdefault("reminders", []).append(dbm.now_str())
        owner_note = f"Reminder sent to {tenant['name']} ({flat})."
    elif cat == "RENT_PAYMENT" and action == "ACKNOWLEDGE":
        new_status = "APPROVED"
        owner_note = f"Noted the payment delay for {flat}. You can still send a reminder from the dashboard chat."
    elif cat == "MAINTENANCE" and action in ("APPROVE", "OVERRIDE_HOLD") and vendor:
        emergency = bool(ex.get("emergency"))
        new_status = "APPROVED"
        tenant_text = rules.render("maint_dispatched", lang, vendor=vendor["name"],
                                   issue=rules.issue_word(sub, lang), flat=flat, eta=rules.eta_word(emergency, lang))
        vlang = dbm.language_for(vendor)
        job = rules.render("vendor_job", vlang, priority="EMERGENCY " if emergency else "",
                           trade=rules.issue_word(sub, vlang), flat=flat, tenant=tenant["name"],
                           tenant_phone=tenant["phone"],
                           issue=ex.get("issue_summary") or _short(ex.get("combined_text", "")),
                           owner=owner["name"] if owner else "",
                           override=" (arrears hold overridden)" if action == "OVERRIDE_HOLD" else "")
        att = t.get("attachment_url") if _attachment_type(t.get("attachment_url")) in ("image", "audio") else None
        out_msgs.append((vendor["phone"], job, att))
        ex["dispatched_at"] = dbm.now_str()
        ex["override"] = action == "OVERRIDE_HOLD"
        owner_note = f"Dispatched {vendor['name']} to {flat}. Tenant informed (ETA {rules.eta_word(emergency, 'English')})."
    elif cat == "MAINTENANCE" and action in ("ACKNOWLEDGE", "OVERRIDE_HOLD"):
        new_status = "APPROVED"
        tenant_text = rules.render("maint_owner_ack", lang, issue=rules.issue_word(sub, lang), flat=flat)
        owner_note = f"Acknowledged the repair request for {flat}. Tenant informed."
    elif cat == "MAINTENANCE" and action == "REJECT":
        new_status = "REJECTED"
        if t["status"] == "HELD_BY_RULE":
            owner_note = f"Kept on hold for {flat} until dues are cleared. Tenant was already informed of the policy."
        else:
            tenant_text = rules.render("maint_rejected", lang)
            owner_note = f"Rejected the request for {flat}. Tenant informed that you will contact them."
    elif cat == "VACATE_NOTICE" and action == "ACKNOWLEDGE":
        vc = ex.get("vacate") or rules.vacate_check(tenant, None)
        new_status = "APPROVED"
        tenant_text = rules.render("vacate_ack", lang, refund=vc["estimated_refund"], deposit=vc["security_deposit"],
                                   arrears=vc["arrears_amount"])
        allowed |= {vc["estimated_refund"], vc["security_deposit"], vc["arrears_amount"]}
        owner_note = (f"Vacate acknowledged for {flat}. Settlement to review: refund "
                      f"₹{rules.inr(vc['estimated_refund'])} after inspection.")
    elif cat == "OTHER_INFO" and action == "APPROVE":
        tenant_text = ex.get("agent_draft") or t.get("draft_reply") or rules.render("other_forwarded", lang)
        new_status = "APPROVED"
        owner_note = f"Drafted reply sent to {flat}."
    elif cat == "OTHER_INFO" and action == "REJECT":
        new_status = "REJECTED"
        owner_note = "Dismissed. No reply sent."
    else:
        raise HTTPException(409, f"{action} is not supported for {cat}")

    gstatus = t["guardrail_status"]
    if tenant_text:
        tenant_text, gstatus, _ = guarded_reply(tenant_text, ex.get("combined_text", ""), allowed, verified, lang,
                                                trace)
        for r in recipients:
            out_msgs.append((r, tenant_text, None))
    if owner and owner_note:
        out_msgs.append((owner["phone"], owner_note, None))
    ex.setdefault("owner_actions", []).append({"action": action, "at": dbm.now_str()})

    with dbm.get_db() as db:
        current = db.execute("SELECT status FROM tickets WHERE id=?", (ticket_id,)).fetchone()[0]
        if current != t["status"]:
            raise HTTPException(409, "Ticket was updated by someone else, refresh and try again")
        if profile_update:
            db.execute("UPDATE profiles SET arrears_amount=?, rent_status=? WHERE id=?",
                       (profile_update["arrears_amount"], profile_update["rent_status"], tenant["id"]))
        dbm.update_ticket(db, ticket_id, status=new_status, extracted_json=ex, guardrail_status=gstatus,
                          sie_trace_json=t["trace"] + [{"step": f"owner_action:{action}", "model": "", "mode":
                                                        "workflow", "latency_ms": 0, "input": "", "output":
                                                        owner_note, "error": None}] + trace)
        for to, m, att in out_msgs:
            dbm.add_message(db, to, "ESTATE_MANAGER", m, att, _attachment_type(att), ticket_id)
    return {"ok": True, "ticket_id": ticket_id, "status": new_status}


# ====================================================================== static
UPLOADS.mkdir(exist_ok=True)
ASSETS.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOADS), name="uploads")
app.mount("/sample_assets", StaticFiles(directory=ASSETS), name="sample_assets")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=int(os.getenv("PORT", "8000")), reload=False)
