from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from models import ActionTicket, FlatTenant
from services.chat import add_message
from services import llm_agent

router = APIRouter(prefix="/api/tickets", tags=["tickets"])
URGENCY = {"RENT_PAYMENT": 0, "MAINTENANCE": 1, "VACATE_NOTICE": 2, "OTHER_INFO": 3}


def ser(t: ActionTicket):
    f, v = t.flat, t.vendor
    return {
        "id": t.id, "category": t.category, "status": t.status, "confidence_score": t.confidence_score,
        "sender_phone": t.sender_phone, "extracted": t.extracted_json, "draft_reply": t.draft_reply,
        "reply_language": t.reply_language, "guardrail_status": t.guardrail_status, "trace": t.agent_trace_json,
        "attachment_url": t.attachment_url, "vendor_notified": t.vendor_notified, "created_at": t.created_at.isoformat() + "Z",
        "flat": f and {"id": f.id, "flat_number": f.flat_number, "tenant_name": f.tenant_name, "phone": f.phone, "rent_status": f.rent_status},
        "vendor": v and {"id": v.id, "name": v.name, "phone": v.phone, "category": v.category},
        "rule_decision": (t.extracted_json or {}).get("rule_decision"),
    }


@router.get("")
def list_tickets(db: Session = Depends(get_db)):
    ts = db.query(ActionTicket).order_by(ActionTicket.created_at.desc()).all()
    ts.sort(key=lambda t: (t.status not in ("PENDING_OWNER_APPROVAL", "HELD_BY_RULE", "NEEDS_CLARIFICATION"), URGENCY.get(t.category, 9)))
    return [ser(t) for t in ts]


@router.get("/kpis")
def kpis(db: Session = Depends(get_db)):
    ts = db.query(ActionTicket).all()
    collected = sum(f.monthly_rent for f in db.query(FlatTenant).filter(FlatTenant.rent_status == "PAID"))
    return {"pending_approvals": sum(t.status == "PENDING_OWNER_APPROVAL" for t in ts), "rent_collected": collected,
            "active_maintenance": sum(t.category == "MAINTENANCE" and t.status in ("PENDING_OWNER_APPROVAL", "APPROVED") for t in ts),
            "rule_holds": sum(t.status == "HELD_BY_RULE" for t in ts)}


def _send_reply(db, t, text):
    add_message(db, t.sender_phone, "AGENT", text, ticket_id=t.id)


@router.post("/{tid}/approve")
def approve(tid: int, override: bool = False, db: Session = Depends(get_db)):
    t = db.get(ActionTicket, tid)
    if not t:
        raise HTTPException(404)
    if t.status == "HELD_BY_RULE" and not override:
        raise HTTPException(409, "Held by rule; use override")
    if t.guardrail_status == "BLOCKED":
        raise HTTPException(422, "Draft reply blocked by SIE guardrail")
    f, ex = t.flat, dict(t.extracted_json or {})
    if t.category == "RENT_PAYMENT" and f:
        f.rent_status = "PAID"
        f.arrears_amount = max((f.arrears_amount or 0) - 0, 0)
        ex["ledger_updated"] = True
        _send_reply(db, t, t.draft_reply)
    elif t.category == "MAINTENANCE":
        if not t.vendor:
            raise HTTPException(422, "No active vendor registered for this category. Add one in Vendors.")
        v = t.vendor
        dispatch = (f"🔧 New job — Flat {f.flat_number}\nIssue: {ex.get('issue_summary')}\nCategory: {ex.get('sub_category')}\n"
                    f"Tenant: {f.tenant_name} ({f.phone})\nPlease confirm arrival time.")
        add_message(db, v.phone, "VENDOR_DISPATCH", dispatch, ticket_id=t.id,
                    media_type="image" if (t.attachment_url or "").lower().endswith((".jpg", ".jpeg", ".png")) else None,
                    media_url=t.attachment_url if (t.attachment_url or "").lower().endswith((".jpg", ".jpeg", ".png")) else None)
        t.vendor_notified = True
        ex["override"] = override
        eta = llm_agent.draft_reply("MAINT_OK", f.preferred_language, name=f.tenant_name.split()[0], flat=f.flat_number, sub=ex.get("sub_category", "").lower(), vendor=v.name)
        _send_reply(db, t, eta + " ETA: within 2–3 hours.")
    elif t.category == "VACATE_NOTICE":
        _send_reply(db, t, t.draft_reply)
        ex["inspection_scheduled"] = True
    else:
        _send_reply(db, t, t.draft_reply)
    t.extracted_json = ex
    t.status = "APPROVED"
    db.commit()
    return ser(t)


@router.post("/{tid}/reject")
def reject(tid: int, db: Session = Depends(get_db)):
    t = db.get(ActionTicket, tid)
    t.status = "REJECTED"
    db.commit()
    return ser(t)
