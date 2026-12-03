import os, re, uuid, shutil, datetime as dt
from fastapi import APIRouter, Depends, UploadFile, File, Form
from sqlalchemy.orm import Session
from database import get_db
from models import FlatTenant, Vendor, ActionTicket, Message
from services.sie_pipeline import SIEPipeline, SIE_API_KEY
from services import rules_engine as rules, llm_agent as llm
from services.chat import add_message
from routes.tickets import ser as ser_ticket

router = APIRouter(prefix="/api/simulator", tags=["simulator"])
UPLOADS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "sample_assets")
UNKNOWN = "+919000000000"

PRESETS = {
    1: dict(label="Hindi voice note — plumbing", phone="+919845000304", text="", file="hindi_voice_note.wav",
            hint="Bhaiya, B-304 se Rajesh bol raha hoon. Kitchen ke sink se paani leak ho raha hai, plumber bhej do."),
    2: dict(label="Doc-only UPI receipt", phone="+919845000101", text="", file="upi_receipt_22000.png",
            hint="UPI Payment Successful ₹22,000 Paid to Estate Manager. From: Sunita Gupta. UTR: 412398765432. Date: 02 Dec 2026"),
    3: dict(label="Messy reference match", phone=UNKNOWN, text="Send electrician to Gupta's corner flat in A wing", file=None, hint=""),
    4: dict(label="Blurry receipt, low confidence", phone=UNKNOWN, text="", file="blurry_receipt.png",
            hint="Payment of ₹15,000 sent by Ramesh. Transaction successful."),
    5: dict(label="Arrears rule hold", phone="+919845000102", text="AC theek se kaam nahi kar raha, repair ke liye electrician bhej dijiye", file=None, hint=""),
}


def _parse_date(s):
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d %B %Y", "%d-%b-%Y"):
        try:
            return dt.datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return None


def process_incoming(db: Session, phone: str, text: str, path: str | None, media_url: str | None, hint: str = ""):
    p = SIEPipeline()
    media_type = None
    if path:
        ext = path.rsplit(".", 1)[-1].lower()
        media_type = "audio" if ext in ("ogg", "mp3", "wav") else ("pdf" if ext == "pdf" else "image")
    tenant_msg = add_message(db, phone, "TENANT", text, media_type=media_type, media_url=media_url)

    transcript = ocr = ""
    if media_type == "audio":
        transcript = p.transcribe(path, hint)
    elif media_type in ("image", "pdf"):
        ocr = p.ocr(path, hint)
    full = " ".join(x for x in [text, transcript, ocr] if x).strip()

    ent = p.extract(full)
    doc_only = bool(media_type in ("image", "pdf") and not text.strip())
    category = llm.classify(full, has_utr=bool(ent.get("utr_id")), has_doc_only=doc_only)

    tenants = db.query(FlatTenant).all()
    match = p.match_flat(f"{full} {ent.get('person', '')}", tenants, phone)
    conf = match["confidence"]
    flat = db.get(FlatTenant, match["flat_id"])
    lang = flat.preferred_language if flat else "English"
    name = flat.tenant_name.split()[0] if flat else "there"

    ex = {"input_text": text, "transcript": transcript or None, "ocr_text": ocr or None, "entities": ent,
          "matched_flat": match["flat_number"], "category": category}
    t = ActionTicket(sender_phone=phone, category=category, confidence_score=conf, attachment_url=media_url, extracted_json=ex)
    allowed = set()
    status, draft, vendor = "PENDING_OWNER_APPROVAL", "", None

    if rules.low_confidence(conf):
        ex["matched_flat"] = None
        ex["rule_decision"] = f"Confidence {conf:.2f} < {rules.CONFIDENCE_THRESHOLD}: not guessing the flat. Clarification sent to sender."
        ex["best_guess"] = match["ranking"][0]
        status, draft, lang, flat = "NEEDS_CLARIFICATION", llm.draft_reply("CLARIFY", "English"), "English", None
    else:
        t.flat_id = flat.id
        allowed |= {flat.monthly_rent, flat.arrears_amount or 0, flat.security_deposit, rules.ARREARS_LIMIT}
        if category == "RENT_PAYMENT":
            amt = int(ent["amount"]) if ent.get("amount") else None
            ex.update(amount=amt, date=ent.get("date"), utr_number=ent.get("utr_id"), sender_name=ent.get("person"),
                      monthly_rent=flat.monthly_rent, **rules.rent_check(amt, flat.monthly_rent))
            ex["rule_decision"] = f"Rent proof for {flat.flat_number}: {ex['note']}. Ledger updates only after owner approval."
            if amt: allowed.add(amt)
            draft = llm.draft_reply("RENT_OK", lang, name=name, flat=flat.flat_number, amt=amt or flat.monthly_rent)
        elif category == "MAINTENANCE":
            sub, emerg = llm.sub_category(full), llm.is_emergency(full)
            vendor = (db.query(Vendor).filter(Vendor.category == sub, Vendor.active == True).first()
                      or (db.query(Vendor).filter(Vendor.category == "GENERAL", Vendor.active == True).first()))
            ex.update(sub_category=sub, is_emergency=emerg, issue_summary=full[:160], arrears_amount=flat.arrears_amount)
            if rules.arrears_hold(category, emerg, flat.arrears_amount or 0):
                status = "HELD_BY_RULE"
                ex["rule_decision"] = f"Arrears ₹{flat.arrears_amount:,} > ₹{rules.ARREARS_LIMIT:,} and not an emergency: vendor dispatch blocked."
                draft = llm.draft_reply("HOLD", lang, name=name, flat=flat.flat_number, arrears=flat.arrears_amount)
            else:
                ex["rule_decision"] = "Arrears rule passed. Vendor ready to dispatch on owner approval." if vendor else "No active vendor for this category."
                draft = llm.draft_reply("MAINT_OK", lang, name=name, flat=flat.flat_number, sub=sub.lower(), vendor=vendor.name if vendor else "our team")
            t.matched_vendor_id = vendor.id if vendor else None
        elif category == "VACATE_NOTICE":
            mo = _parse_date(ent.get("date"))
            s = rules.settlement(flat.security_deposit, flat.arrears_amount or 0, mo)
            ex.update(intended_move_out_date=mo, settlement=s)
            ex["rule_decision"] = ("NOTICE_SHORTFALL: less than 30 days' notice. " if "NOTICE_SHORTFALL" in s["flags"] else "Notice period OK. ") + f"Estimated refund ₹{s['estimated_refund']:,}."
            draft = llm.draft_reply("VACATE", lang, name=name, flat=flat.flat_number)
        else:
            ex["rule_decision"] = "General query: low priority."
            draft = llm.draft_reply("INFO", lang, name=name, flat=flat.flat_number)

    g = p.guard(draft, allowed)
    t.status, t.draft_reply, t.reply_language, t.guardrail_status = status, draft, lang, g["status"]
    t.agent_trace_json = {"sie_mode": "live" if SIE_API_KEY else "mock", "steps": p.trace, "guard_problems": g["problems"], "match_ranking": match["ranking"][:3]}
    db.add(t); db.flush()
    tenant_msg.ticket_id = t.id
    if status == "NEEDS_CLARIFICATION" and g["status"] == "PASS":
        add_message(db, phone, "AGENT", draft, ticket_id=t.id)  # asked immediately, no guessing
    db.commit()
    return t


@router.post("/message")
async def send_message(phone: str = Form(...), text: str = Form(""), demo_transcript: str = Form(""),
                       file: UploadFile | None = File(None), db: Session = Depends(get_db)):
    path = url = None
    if file and file.filename:
        name = f"{uuid.uuid4().hex[:8]}_{re.sub(r'[^A-Za-z0-9._-]', '_', file.filename)}"
        path = os.path.join(UPLOADS, name)
        with open(path, "wb") as out:
            shutil.copyfileobj(file.file, out)
        url = f"/uploads/{name}"
    return ser_ticket(process_incoming(db, phone, text, path, url, demo_transcript))


@router.post("/preset/{n}")
def preset(n: int, db: Session = Depends(get_db)):
    pr = PRESETS[n]
    path = url = None
    if pr["file"]:
        name = f"preset{n}_{pr['file']}"
        path = os.path.join(UPLOADS, name)
        shutil.copy(os.path.join(ASSETS, pr["file"]), path)
        url = f"/uploads/{name}"
    t = process_incoming(db, pr["phone"], pr["text"], path, url, pr["hint"])
    return {"phone": pr["phone"], "ticket": ser_ticket(t)}


@router.get("/presets")
def presets():
    return [{"id": k, "label": v["label"], "phone": v["phone"]} for k, v in PRESETS.items()]


@router.get("/contacts")
def contacts(db: Session = Depends(get_db)):
    out = [{"phone": f.phone, "name": f"{f.tenant_name} — {f.flat_number}", "kind": "tenant"} for f in db.query(FlatTenant)]
    out.append({"phone": UNKNOWN, "name": "Unknown Number", "kind": "unknown"})
    out += [{"phone": v.phone, "name": f"{v.name}", "kind": "vendor"} for v in db.query(Vendor).filter(Vendor.active == True)]
    return out


@router.get("/thread")
def thread(phone: str, db: Session = Depends(get_db)):
    ms = db.query(Message).filter(Message.phone == phone).order_by(Message.id).all()
    return [{"id": m.id, "sender_type": m.sender_type, "content": m.content, "media_type": m.media_type,
             "media_url": m.media_url, "timestamp": m.timestamp.isoformat() + "Z", "ticket_id": m.ticket_id} for m in ms]
