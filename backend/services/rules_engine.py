"""Deterministic business rules. No LLM involved: these decisions must be auditable."""
import datetime as dt, re

CONFIDENCE_THRESHOLD = 0.75
ARREARS_LIMIT = 10_000
NOTICE_DAYS = 30


def low_confidence(score: float) -> bool:
    return score < CONFIDENCE_THRESHOLD


def arrears_hold(category: str, is_emergency: bool, arrears: int) -> bool:
    return category == "MAINTENANCE" and not is_emergency and arrears > ARREARS_LIMIT


def rent_check(amount, monthly_rent: int) -> dict:
    if amount is None:
        return {"amount_match": None, "note": "Amount not found"}
    diff = amount - monthly_rent
    return {"amount_match": diff == 0, "difference": diff,
            "note": "Exact match" if diff == 0 else (f"Short by ₹{-diff:,}" if diff < 0 else f"Excess ₹{diff:,}")}


def settlement(security_deposit: int, arrears: int, move_out, today=None) -> dict:
    today = today or dt.date.today()
    out = {"security_deposit": security_deposit, "pending_arrears": arrears, "notice_days_given": None,
           "notice_shortfall_days": 0, "notice_shortfall_amount": 0, "flags": []}
    if not move_out:
        out["flags"].append("MOVE_OUT_DATE_MISSING")
        out["estimated_refund"] = max(security_deposit - arrears, 0)
        return out
    days = (dt.date.fromisoformat(move_out) - today).days
    out["notice_days_given"] = days
    short = max(NOTICE_DAYS - days, 0)
    out["notice_shortfall_days"] = short
    if short:
        out["flags"].append("NOTICE_SHORTFALL")
        # shortfall billed pro-rata against one month's rent (seed: deposit = 3x rent)
        out["notice_shortfall_amount"] = round(security_deposit / 3 * short / 30)
    out["estimated_refund"] = max(security_deposit - arrears - out["notice_shortfall_amount"], 0)
    return out


def parse_amount(raw):
    """Safely turn NER/regex output ('22,000', 'Rs 22000', '22k', 'rupees') into an int, or None."""
    if raw is None:
        return None
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(k|lakh|lac)?", str(raw).lower())
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    n *= {"k": 1_000, "lakh": 100_000, "lac": 100_000}.get(m.group(2), 1)
    return int(n)
