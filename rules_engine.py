"""Deterministic business rules: routing keywords, flat confidence, arrears hold, notice period,
settlement maths, multilingual reply templates and guardrail checks.

Nothing in here calls a model. These rules decide what the AI layer is *allowed* to do.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

CONFIDENCE_THRESHOLD = 0.75
ARREARS_HOLD_LIMIT = 10_000
NOTICE_PERIOD_DAYS = 30

# ------------------------------------------------------------------ keyword routing (workflow path)
_KW = {
    "RENT_PROOF": [r"transaction successful", r"payment successful", r"\bpaid to\b", r"\butr\b", r"upi ref",
                   r"phonepe", r"google ?pay", r"\bgpay\b", r"paytm", r"bhim", r"transaction id"],
    "RENT_PROMISE": [r"will pay", r"pay (it )?(by|on|next|after|in)", r"few days", r"next week", r"thoda time",
                     r"swalpa time", r"kelavu dina", r"kodtini", r"pay maadtini", r"kattutini", r"kattthini",
                     r"kal de", r"de dunga", r"de denge", r"bhej dunga", r"salary", r"delay", r"late ho",
                     r"ದಿನ.*ಕೊಡ", r"ಕೊಡುತ್ತೇನೆ", r"कुछ दिन", r"दे दूंगा", r"दे दूँगा"],
    "RENT": [r"\brent\b", r"\bpaid\b", r"payment", r"\bpaisa\b", r"transferred", r"kiraya", r"kiraaya", r"bhada",
             r"किराया", r"भुगतान", r"ಬಾಡಿಗೆ", r"ಪಾವತಿ", r"\bupi\b", r"\bneft\b", r"\bimps\b"],
    "VACATE": [r"vacat", r"move out", r"moving out", r"shift(ing)? out", r"leaving the flat", r"leave the flat",
               r"notice period", r"flat khali", r"khaali", r"खाली", r"ಖಾಲಿ", r"terminate.*lease", r"end.*lease"],
    "PLUMBING": [r"leak", r"leek", r"\btap\b", r"\bpipe", r"\bsink\b", r"drain", r"toilet", r"flush", r"\bwater\b",
                 r"\bpani\b", r"\bpaani\b", r"पानी", r"नल", r"ನೀರು", r"ನಲ್ಲಿ", r"ಸೋರ", r"plumb", r"plumm", r"clog",
                 r"block(ed|age)", r"seepage", r"overflow", r"tapak", r"टपक"],
    "ELECTRICAL": [r"electric", r"\blights?\b", r"\bfan\b", r"switch", r"socket", r"\bpower\b", r"current",
                   r"bijli", r"बिजली", r"ಕರೆಂಟ್", r"ವಿದ್ಯುತ್", r"ಫ್ಯಾನ್", r"ಲೈಟ್", r"\bmcb\b", r"fuse", r"wiring",
                   r"short ?circuit", r"\bac\b", r"air ?condition", r"inverter", r"spark", r"geyser", r"\bbulb",
                   r"tube ?light", r"\bac\s"],
    "GENERAL_REPAIR": [r"broken", r"repair", r"not working", r"damage", r"\bdoor\b", r"\block\b", r"window",
                       r"crack", r"paint", r"pest", r"cockroach", r"termite", r"kharab", r"खराब", r"टूट",
                       r"ಹಾಳ", r"ರಿಪೇರಿ", r"ಕೆಲಸ ಮಾಡುತ್ತಿಲ್ಲ", r"ಆಗ್ತಿಲ್ಲ", r"aagtilla", r"kelsa"],
    "EMERGENCY": [r"emergency", r"urgent(?!\s*(alla|nahi|not))", r"flood", r"burst", r"short ?circuit", r"spark",
                  r"\bfire\b", r"smoke", r"\bshock\b", r"gas leak", r"no water at all", r"ceiling.*(leak|drip)",
                  r"tatkal", r"तुरंत", r"ತುರ್ತು", r"current maar"],
    "NOT_EMERGENCY": [r"not urgent", r"no rush", r"urgent nahi", r"urgent alla", r"jaldi nahi", r"whenever"],
    "PAY_VERB": [r"\bpaid\b", r"\bpay (kiya|kar diya|kardiya|madidini|madide)", r"\bha+kidi(ni|ne|ddini|dene)\b",
                 r"\bhakiddini\b", r"\bka+t+idh?i(ni|ne)\b", r"\bkattid(d)?ini\b", r"\bkattidene\b",
                 r"\bkattiddene\b", r"\bkotti?dini\b", r"\bbheja\b", r"\bbhej (diya|di|diye)\b", r"\bsent\b",
                 r"\btransferr?ed\b", r"\btransfer (kiya|kar diya|madidini)\b", r"\bdeposited\b",
                 r"\bde (diya|diye|di)\b", r"\bjama (kiya|kar diya)\b", r"ಕಟ್ಟಿದ್ದೇನೆ", r"ಕಟ್ಟಿದೆ",
                 r"ಹಾಕಿದ್ದೇನೆ", r"ಪಾವತಿಸಿದ್ದೇನೆ", r"भेज दिया", r"भेजा", r"जमा कर", r"भुगतान कर दिया", r"दे दिया"],
    "BALANCE": [r"\bba+k(h)?i\b", r"\bremaining\b", r"\bpending\b", r"\bbalance\b", r"\bdue\b", r"\bleft\b",
                r"\boutstanding\b", r"\bshesh\b", r"ಬಾಕಿ", r"ಉಳಿದ", r"बाकी", r"बकाया", r"शेष"],
    "WATER_MOTOR": [r"\bmotor\s*(on|start|chalu|chaalu|chala(o|do)?|madi|maadi|haaki|hako|karo|kar do|please)\b",
                    r"\b(turn|switch|start|put)\s+(on\s+)?(the\s+)?(water\s+)?motor\b", r"\bmotor\s+on\b",
                    r"ಮೋಟಾರ್", r"मोटर", r"\bnee?ru?\s*(illa|bartilla|barthilla|baruttilla)\b", r"ನೀರು ಇಲ್ಲ",
                    r"ನೀರಿಲ್ಲ", r"ನೀರು ಬರುತ್ತಿಲ್ಲ", r"\bpaa?ni\s+(nahi|nahin|nai|khatam)\b", r"पानी नहीं", r"पानी खत्म",
                    r"\bwater tank (is )?empty\b", r"\btank (is )?empty\b", r"\bno water in (the )?tank\b",
                    r"\btank(i)? kh?aa?li\b", r"टंकी खाली", r"ಟ್ಯಾಂಕ್ ಖಾಲಿ", r"\bno water\b"],
    "GREETING": [r"^\s*(hi|hello|hey|namaste|namaskar|namaskara|ನಮಸ್ಕಾರ|नमस्ते)\W*$"],
    "THANKS": [r"^\s*(thanks?|thank you|thx|dhanyavaad|shukriya|ಧನ್ಯವಾದ|धन्यवाद|ok thanks|ok)\W*$"],
    "DUE_QUERY": [r"how much.*(rent|due|pay)", r"(rent|dues?|balance).*(how much|kitna|kitni|ಎಷ್ಟು)",
                  r"kitna (rent|baaki|baki)", r"pending (amount|dues)", r"my (dues|balance)", r"कितना",
                  r"ಎಷ್ಟು ಬಾಕಿ", r"deposit.*(how much|kitna|ಎಷ್ಟು)"],
}
_KW_RE = {k: re.compile("|".join(v), re.I) for k, v in _KW.items()}


def kw(name: str, text: str) -> list[str]:
    return sorted({m.group(0).strip().lower() for m in _KW_RE[name].finditer(text or "")})


def keyword_route(text: str, has_attachment: bool) -> dict[str, Any] | None:
    """Deterministic category routing. Returns None when the text is ambiguous (agent path decides)."""
    t = text or ""
    hits = {k: kw(k, t) for k in _KW}
    plumbing, electrical, general = hits["PLUMBING"], hits["ELECTRICAL"], hits["GENERAL_REPAIR"]
    if hits["RENT_PROOF"] or (hits["RENT"] and has_attachment and not (plumbing or electrical)):
        return {"category": "RENT_PAYMENT", "sub_category": None, "intent": "PAYMENT_PROOF",
                "keywords": hits["RENT_PROOF"] + hits["RENT"]}
    if hits["VACATE"]:
        return {"category": "VACATE_NOTICE", "sub_category": None, "intent": "VACATE", "keywords": hits["VACATE"]}
    if hits["RENT"] and hits["RENT_PROMISE"] and not (plumbing or electrical):
        return {"category": "RENT_PAYMENT", "sub_category": None, "intent": "PROMISE_TO_PAY",
                "keywords": hits["RENT"] + hits["RENT_PROMISE"]}
    rent_like = hits["RENT"] or (hits["PAY_VERB"] if split_amounts(t)["paid"] is not None else [])
    if rent_like and not (plumbing or electrical or general) and not hits["DUE_QUERY"]:
        return {"category": "RENT_PAYMENT", "sub_category": None, "intent": "PAYMENT_CLAIM",
                "keywords": hits["RENT"] + hits["PAY_VERB"]}
    if plumbing or electrical:
        # electrician/plumber named explicitly wins; otherwise the larger keyword set
        if re.search(r"electrician|bijli wala", t, re.I):
            sub = "ELECTRICAL"
        elif re.search(r"plumber|plummer", t, re.I):
            sub = "PLUMBING"
        else:
            sub = "ELECTRICAL" if len(electrical) > len(plumbing) else "PLUMBING"
        return {"category": "MAINTENANCE", "sub_category": sub, "intent": "REPAIR",
                "keywords": electrical if sub == "ELECTRICAL" else plumbing}
    if general:
        return {"category": "MAINTENANCE", "sub_category": "GENERAL", "intent": "REPAIR", "keywords": general}
    if hits["GREETING"]:
        return {"category": "OTHER_INFO", "sub_category": None, "intent": "GREETING", "keywords": hits["GREETING"]}
    if hits["THANKS"]:
        return {"category": "OTHER_INFO", "sub_category": None, "intent": "THANKS", "keywords": hits["THANKS"]}
    if hits["DUE_QUERY"]:
        return {"category": "OTHER_INFO", "sub_category": None, "intent": "DUE_QUERY", "keywords": hits["DUE_QUERY"]}
    return None


def _maintenance_route(text: str) -> dict[str, Any] | None:
    plumbing, electrical, general = kw("PLUMBING", text), kw("ELECTRICAL", text), kw("GENERAL_REPAIR", text)
    if plumbing or electrical:
        if re.search(r"electrician|bijli wala", text, re.I):
            sub = "ELECTRICAL"
        elif re.search(r"plumber|plummer", text, re.I):
            sub = "PLUMBING"
        else:
            sub = "ELECTRICAL" if len(electrical) > len(plumbing) else "PLUMBING"
        return {"category": "MAINTENANCE", "sub_category": sub, "intent": "REPAIR",
                "keywords": electrical if sub == "ELECTRICAL" else plumbing}
    if general:
        return {"category": "MAINTENANCE", "sub_category": "GENERAL", "intent": "REPAIR", "keywords": general}
    return None


def keyword_routes(text: str, has_attachment: bool, secondary_text: str | None = None) -> list[dict[str, Any]]:
    """All intents in one message, primary first. Example: a tap leak plus "15000 rent hakidini" gives
    [MAINTENANCE/PLUMBING, RENT_PAYMENT]. Maintenance as a second intent is only looked for in what the tenant
    said or typed (secondary_text), never in OCR text, so a bank receipt cannot invent a repair request."""
    primary = keyword_route(text, has_attachment)
    if not primary:
        return []
    routes = [primary]
    said = text if secondary_text is None else secondary_text
    if primary["category"] == "MAINTENANCE":
        rent = kw("RENT", text)
        pay = kw("PAY_VERB", text)
        paid_amt = split_amounts(text)["paid"]
        if (rent and (pay or paid_amt is not None)) or (pay and paid_amt is not None):
            intent = "PROMISE_TO_PAY" if kw("RENT_PROMISE", text) and not pay else "PAYMENT_CLAIM"
            routes.append({"category": "RENT_PAYMENT", "sub_category": None, "intent": intent,
                           "keywords": rent + pay})
    elif primary["category"] == "RENT_PAYMENT" and primary["intent"] != "PROMISE_TO_PAY":
        m = _maintenance_route(said)
        if m:
            routes.append(m)
    return routes


def is_water_motor_request(text: str) -> bool:
    return bool(kw("WATER_MOTOR", text or ""))


# ------------------------------------------------------------------ paid vs remaining amounts
_NUM_RE = re.compile(r"(?<![A-Za-z0-9\-/:.+])(?:(?:₹|rs\.?|inr)\s*)?"
                     r"(\d{1,3}(?:,\d{2,3})+|\d{3,7}|\d{1,3}(?=\s*k\b))(?:\.\d{1,2})?"
                     r"\s*(k\b)?(?![\d:/])", re.I)
_MONTH_NEAR_RE = re.compile(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*$", re.I)
# clause breaks: punctuation and conjunctions, but not the comma in "9,000" or the dot in "Rs." / "22,000.00"
_CLAUSE_RE = re.compile(r"(?<!\d),|,(?!\d)|[;\n!?]|(?<!\d)(?<![rR][sS])\.(?!\d)"
                        r"|\b(?:and|but|aur|hage|matte|also|plus|lekin|magar)\b", re.I)


def split_amounts(text: str) -> dict[str, Any]:
    """Label each amount by the closest payment verb or balance word in its own clause.

    "nanu 15000 katidhini, 9000 baki irrodhu" -> paid 15000, remaining 9000.
    "paid 15000 remaining 9000" -> paid 15000, remaining 9000 (label-before-value order).
    A balance amount is never reported as paid.
    """
    text = text or ""
    nums = []
    for m in _NUM_RE.finditer(text):
        raw = m.group(1)
        val = int(raw.replace(",", ""))
        if m.group(2):
            val *= 1000
        if 1900 <= val <= 2100 and _MONTH_NEAR_RE.search(text[max(0, m.start() - 12):m.start()]):
            continue  # a year in a date, not money
        if val < 100:
            continue
        nums.append({"value": val, "start": m.start(), "end": m.end()})
    inside = lambda pos: any(n["start"] < pos < n["end"] for n in nums)  # noqa: E731
    bounds = [0] + [m.end() for m in _CLAUSE_RE.finditer(text) if not inside(m.end())] + [len(text) + 1]
    spans = []
    for n in nums:
        lo = max(b for b in bounds if b <= n["start"])
        hi = min(b for b in bounds if b > n["start"])
        clause = text[lo:hi]
        kws = []
        for kind in ("PAY_VERB", "BALANCE"):
            for km in _KW_RE[kind].finditer(clause):
                kws.append({"kind": kind, "start": lo + km.start(), "end": lo + km.end(), "word": km.group(0)})
        label = None
        if kws:
            first_kw = min(k["start"] for k in kws)
            first_num = min(x["start"] for x in nums if lo <= x["start"] < hi)
            prefix_mode = first_kw < first_num  # "paid 15000" vs "15000 katidhini"
            before = [k for k in kws if k["end"] <= n["start"]]
            after = [k for k in kws if k["start"] >= n["end"]]
            # in each mode, only keywords between this number and its neighbour count as "its" label
            others = sorted(x["start"] for x in nums if lo <= x["start"] < hi and x is not n)
            prev_num = max([s for s in others if s < n["start"]], default=lo)
            next_num = min([s for s in others if s > n["start"]], default=hi)
            before = [k for k in before if k["start"] >= prev_num]
            after = [k for k in after if k["start"] <= next_num]
            pick = (before[-1] if before else (after[0] if after else None)) if prefix_mode else \
                (after[0] if after else (before[-1] if before else None))
            if pick:
                label = "paid" if pick["kind"] == "PAY_VERB" else "remaining"
        spans.append({"value": n["value"], "label": label, "clause": clause.strip()[:80]})
    paid = next((s["value"] for s in spans if s["label"] == "paid"), None)
    remaining = next((s["value"] for s in spans if s["label"] == "remaining"), None)
    return {"paid": paid, "remaining": remaining,
            "remaining_values": {s["value"] for s in spans if s["label"] == "remaining"}, "spans": spans}


# ------------------------------------------------------------------ IoT water motor safety rules
TANK_STEPS = (0, 25, 50, 75, 100)
SUMP_MIN_LEVEL = 25
OVERHEAD_FULL_LEVEL = 75


def water_motor_decision(state: dict[str, Any]) -> dict[str, Any]:
    power, sump, overhead = bool(state["electricity_on"]), int(state["sump_level"]), int(state["overhead_level"])
    checks = [
        {"rule": "electricity_on", "value": power, "result": "pass" if power else "BLOCKED: power off"},
        {"rule": "sump_above_25_percent", "value": sump,
         "result": "pass" if sump > SUMP_MIN_LEVEL else "BLOCKED: dry-run protection"},
        {"rule": "overhead_below_75_percent", "value": overhead,
         "result": "pass" if overhead < OVERHEAD_FULL_LEVEL else "NOT NEEDED: tank sufficient"},
    ]
    if not power:
        return {"result": "POWER_OFF", "status": "HELD_BY_RULE", "reply_key": "motor_power_off", "checks": checks[:1],
                "new_state": {"motor_on": False}, "owner_note": None,
                "events": ["Motor request refused: electricity is off"]}
    if sump <= SUMP_MIN_LEVEL:
        return {"result": "SUMP_LOW", "status": "HELD_BY_RULE", "reply_key": "motor_sump_low", "checks": checks[:2],
                "new_state": {"motor_on": False},
                "owner_note": ("Alert: water motor request from {who} was blocked. The sump is at {sump_level}% "
                               "(dry-run protection). Please arrange a tanker or check the municipal supply."),
                "events": [f"Motor request blocked: sump at {sump}% (dry-run protection)"]}
    if overhead >= OVERHEAD_FULL_LEVEL:
        return {"result": "TANK_SUFFICIENT", "status": "RESOLVED", "reply_key": "motor_tank_full", "checks": checks,
                "new_state": {"motor_on": False}, "owner_note": None,
                "events": [f"Motor not started: overhead tank already at {overhead}%"]}
    new_sump = max(0, sump - 25)
    return {"result": "FILLED", "status": "RESOLVED", "reply_key": "motor_done", "checks": checks,
            "new_state": {"motor_on": False, "overhead_level": 100, "sump_level": new_sump},
            "owner_note": ("FYI: {who} asked for the water motor. Overhead tank filled to {overhead_level}%, sump now "
                           "{sump_level}%. Motor switched off automatically."),
            "events": [f"Motor ON (overhead {overhead}%, sump {sump}%)", "Overhead tank filled to 100%",
                       f"Motor OFF automatically (sump now {new_sump}%)"]}


def is_emergency(text: str) -> bool:
    return bool(kw("EMERGENCY", text)) and not kw("NOT_EMERGENCY", text)


# ------------------------------------------------------------------ flat resolution + confidence
_FLAT_RE = re.compile(r"\b(?:flat\s*(?:no\.?|number)?\s*)?([A-Za-z])\s*[-\s/]?\s*(\d{3,4})\b")


def explicit_flats(text: str, known_flats: list[str]) -> list[str]:
    known = {f.replace("-", "").upper(): f for f in known_flats if f}
    found = []
    for m in _FLAT_RE.finditer(text or ""):
        key = (m.group(1) + m.group(2)).upper()
        if key in known and known[key] not in found:
            found.append(known[key])
    return found


def resolve_flat(sender: dict | None, text: str, tenants: list[dict], ranked: list[dict]) -> dict[str, Any]:
    """Combine registered-phone identity, explicit flat numbers and SIE reranker scores into one confidence."""
    by_flat = {t["flat_number"]: t for t in tenants}
    mentions = explicit_flats(text, list(by_flat))
    top = ranked[0] if ranked else None
    second = ranked[1]["score"] if len(ranked) > 1 else 0.0
    rerank_info = {"top": top, "margin": round((top["score"] - second), 4) if top else None}
    sender_is_tenant = bool(sender and sender.get("role") == "TENANT")

    if len(mentions) == 1:
        t = by_flat[mentions[0]]
        if sender_is_tenant and sender["flat_number"] != t["flat_number"]:
            return {"tenant": t, "confidence": 0.8, "method": "explicit_flat_in_message_differs_from_sender",
                    "explicit_flats": mentions, "reranker": rerank_info}
        conf = 1.0 if sender_is_tenant else 0.97
        return {"tenant": t, "confidence": conf, "method": "explicit_flat_number", "explicit_flats": mentions,
                "reranker": rerank_info}
    if sender_is_tenant:
        return {"tenant": sender, "confidence": 1.0, "method": "registered_tenant_phone",
                "explicit_flats": mentions, "reranker": rerank_info}
    if top:
        conf = top["score"]
        method = "sie_reranker" if top.get("method") == "sie_reranker" else "lexical_fallback"
        if rerank_info["margin"] is not None and rerank_info["margin"] < 0.2:
            conf = min(conf, 0.6)
            method += "_ambiguous"
        if len(mentions) > 1:
            conf = min(conf, 0.5)
            method = "multiple_flats_mentioned"
        tenant = next((t for t in tenants if t["id"] == top["tenant_id"]), None)
        return {"tenant": tenant, "confidence": round(conf, 4), "method": method, "explicit_flats": mentions,
                "reranker": rerank_info}
    return {"tenant": None, "confidence": 0.0, "method": "no_reference_found", "explicit_flats": mentions,
            "reranker": rerank_info}


# ------------------------------------------------------------------ rent maths
def amount_due(t: dict) -> int:
    rent = int(t.get("monthly_rent") or 0)
    arrears = int(t.get("arrears_amount") or 0)
    if t.get("rent_status") == "PAID":
        return arrears
    return max(arrears, rent)


def apply_payment(t: dict, amount: int | None) -> dict[str, Any]:
    due = amount_due(t)
    paid = amount if amount else due
    balance = max(0, due - paid)
    return {"due": due, "paid": paid, "balance": balance,
            "new_arrears": balance, "new_status": "PAID" if balance == 0 else "PENDING"}


def arrears_hold(t: dict, emergency: bool) -> bool:
    return int(t.get("arrears_amount") or 0) > ARREARS_HOLD_LIMIT and not emergency


# ------------------------------------------------------------------ vacate maths
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def parse_date(s: str | None, today: date | None = None) -> date | None:
    if not s:
        return None
    today = today or date.today()
    s = s.strip().lower()
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s)
    if m:
        y = int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return date(y, int(m.group(2)), int(m.group(1)))  # Indian dd/mm/yyyy
        except ValueError:
            return None
    day = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", s)
    mon = re.search(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*", s)
    year = re.search(r"\b(20\d{2})\b", s)
    if day and mon:
        try:
            d = date(int(year.group(1)) if year else today.year, _MONTHS[mon.group(1)], int(day.group(1)))
        except ValueError:
            return None
        if not year and d < today:
            d = d.replace(year=d.year + 1)
        return d
    return None


def vacate_check(t: dict, move_out: date | None, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    deposit = int(t.get("security_deposit") or 0)
    arrears = int(t.get("arrears_amount") or 0)
    days = (move_out - today).days if move_out else None
    return {
        "move_out_date": move_out.isoformat() if move_out else None,
        "notice_days": days,
        "notice_ok": (days is not None and days >= NOTICE_PERIOD_DAYS),
        "required_notice_days": NOTICE_PERIOD_DAYS,
        "security_deposit": deposit,
        "arrears_amount": arrears,
        "estimated_refund": deposit - arrears,
    }


# ------------------------------------------------------------------ language
LANGUAGES = ("English", "Hindi", "Hinglish", "Kannada", "Kanglish")

# Romanised words that only make sense in one language. Ambiguous ones ("ji", "baki", "ok") are left out.
_HINGLISH_WORDS = re.compile(
    r"\b(hai|hain|nahi|nahin|nai|kya|karo|kariye|kijiye|kar do|kar diya|raha|rahi|rahe|bhej|bhejo|bhejiye|bheja|"
    r"kal|aaj|paani|pani|dijiye|mera|meri|mere|gaya|gayi|kitna|kitne|chalu|abhi|jaldi|theek|thik|aur|bhi|wala|"
    r"wali|kaise|kab|kyun|haan|accha|acha|mujhe|humko|aap|aapka|aapke|hoga|lagega|aaunga|aayega|karna|chahiye|"
    r"dena|dunga|dungi|kisne|kaun|ka|ke|ki|ko|se|mein|hum|tum|yeh|woh|batao|bataiye|dekho|bolo|lekin|magar)\b",
    re.I)
_KANGLISH_WORDS = re.compile(
    r"\b(illa|illa|aagtilla|agtilla|aagthilla|beku|bekithu|maadi|madi|maadu|maadbeku|swalpa|banni|kalisi|kalsi|"
    r"alla|enu|yenu|hege|hegide|nanu|naanu|nimma|nimge|namma|nam|ide|idhe|idey|agide|aagide|agatha|aagtide|"
    r"hakidini|haakidini|hakidene|katidhini|kattidini|kattidene|irodhu|irrodhu|iruthe|neeru|neer|yaaru|yavaga|"
    r"eshtu|ondu|bartini|barthini|bandu|bandide|mane|tumba|sari|howdu|houdu|gottilla|kodi|kodu|haaki|hage|"
    r"matte|ella|yake|illi|alli|namaskara|dhanyavadagalu|aagutte|agutte|aaytu|aaythu|kattiddare|kattilla|madidini|"
    r"maadiddini|barakke|aagalla|agalla|helidini|nodi|banthu|kelsa|olage|baratte|bartare|kottidini)\b", re.I)


def detect_language(text: str, fallback: str | None = "English") -> str | None:
    """Mirror the writer: native script -> that script, romanised Hindi -> Hinglish, romanised Kannada ->
    Kanglish, plain English -> English. Too little text to tell (e.g. "C-102", "ok") -> fallback."""
    text = text or ""
    kn_script = len(re.findall(r"[\u0C80-\u0CFF]", text))
    hi_script = len(re.findall(r"[\u0900-\u097F]", text))
    if kn_script or hi_script:
        return "Kannada" if kn_script >= hi_script else "Hindi"
    hl = len(_HINGLISH_WORDS.findall(text))
    kl = len(_KANGLISH_WORDS.findall(text))
    if kl and kl >= hl:
        return "Kanglish"
    if hl:
        return "Hinglish"
    if len(re.findall(r"[A-Za-z]{2,}", text)) >= 2:
        return "English"
    return fallback


def lang_key(language: str | None) -> str:
    return {"hindi": "hi", "hinglish": "hl", "kannada": "kn", "kanglish": "kl"}.get((language or "").lower(), "en")


ISSUE_WORDS = {
    "PLUMBING": {"en": "plumbing", "hi": "प्लंबिंग", "hl": "plumbing", "kn": "ಪ್ಲಂಬಿಂಗ್", "kl": "plumbing"},
    "ELECTRICAL": {"en": "electrical", "hi": "बिजली", "hl": "electrical", "kn": "ವಿದ್ಯುತ್", "kl": "electrical"},
    "GENERAL": {"en": "repair", "hi": "मरम्मत", "hl": "repair", "kn": "ದುರಸ್ತಿ", "kl": "repair"},
}
ETA_WORDS = {
    True: {"en": "within 2 hours", "hi": "2 घंटे के अंदर", "hl": "2 ghante ke andar", "kn": "2 ಗಂಟೆಗಳ ಒಳಗೆ",
           "kl": "2 gante olage"},
    False: {"en": "within 24 hours", "hi": "24 घंटे के अंदर", "hl": "24 ghante ke andar", "kn": "24 ಗಂಟೆಗಳ ಒಳಗೆ",
            "kl": "24 gante olage"},
}

TEMPLATES: dict[str, dict[str, str]] = {
    "clarify": {
        "en": "Thank you for your message. Which flat number is this for? (for example: B-304)",
        "hi": "आपके संदेश के लिए धन्यवाद, यह किस फ्लैट नंबर के लिए है? (जैसे: B-304)\nWhich flat number is this for?",
        "hl": "Message ke liye dhanyavaad. Yeh kis flat number ke liye hai? (jaise: B-304)\nWhich flat number is this for?",
        "kn": "ನಿಮ್ಮ ಸಂದೇಶಕ್ಕೆ ಧನ್ಯವಾದಗಳು, ಇದು ಯಾವ ಫ್ಲಾಟ್ ನಂಬರ್‌ಗೆ ಸಂಬಂಧಿಸಿದೆ? (ಉದಾ: B-304)\nWhich flat number is this for?",
    },
    "rent_received": {
        "en": "Thank you {name}. We have received your rent payment details ({details}) for flat {flat} and shared "
              "them with the owner for verification. You will get a confirmation here once it is verified.",
        "hi": "धन्यवाद {name} जी, फ्लैट {flat} के किराये के भुगतान का विवरण ({details}) मिल गया है और मालिक को "
              "सत्यापन के लिए भेज दिया गया है। सत्यापन होते ही आपको यहाँ सूचना मिल जाएगी।",
        "hl": "Dhanyavaad {name} ji. Flat {flat} ke rent payment ki details ({details}) mil gayi hain aur owner ko "
              "verification ke liye bhej di gayi hain. Verify hote hi aapko yahan confirmation mil jayega.",
        "kn": "ಧನ್ಯವಾದಗಳು {name}, ಫ್ಲಾಟ್ {flat} ಬಾಡಿಗೆ ಪಾವತಿಯ ವಿವರಗಳು ({details}) ಸಿಕ್ಕಿವೆ ಮತ್ತು ಪರಿಶೀಲನೆಗಾಗಿ "
              "ಮಾಲೀಕರಿಗೆ ಕಳುಹಿಸಲಾಗಿದೆ. ಪರಿಶೀಲನೆ ಆದ ತಕ್ಷಣ ಇಲ್ಲಿ ತಿಳಿಸಲಾಗುವುದು.",
    },
    "rent_short_note": {
        "en": "Note: ₹{amount} is less than the amount due (₹{due}). The owner has been informed.",
        "hi": "ध्यान दें: ₹{amount} देय राशि (₹{due}) से कम है। मालिक को सूचित कर दिया गया है।",
        "hl": "Note: ₹{amount} due amount (₹{due}) se kam hai. Owner ko inform kar diya gaya hai.",
        "kn": "ಗಮನಿಸಿ: ₹{amount} ಬಾಕಿ ಮೊತ್ತ (₹{due}) ಕ್ಕಿಂತ ಕಡಿಮೆ ಇದೆ. ಮಾಲೀಕರಿಗೆ ತಿಳಿಸಲಾಗಿದೆ.",
    },
    "rent_confirmed": {
        "en": "Payment verified by the owner. ₹{paid} received for flat {flat}. Thank you, {name}! {balance_line}",
        "hi": "मालिक ने भुगतान सत्यापित कर दिया है। फ्लैट {flat} के लिए ₹{paid} प्राप्त हुए। धन्यवाद {name} जी! {balance_line}",
        "hl": "Owner ne payment verify kar diya hai. Flat {flat} ke liye ₹{paid} mil gaye. Dhanyavaad {name} ji! {balance_line}",
        "kn": "ಮಾಲೀಕರು ಪಾವತಿಯನ್ನು ಪರಿಶೀಲಿಸಿದ್ದಾರೆ. ಫ್ಲಾಟ್ {flat} ಗೆ ₹{paid} ಸ್ವೀಕರಿಸಲಾಗಿದೆ. ಧನ್ಯವಾದಗಳು {name}! {balance_line}",
    },
    "balance_line": {
        "en": "Remaining balance: ₹{balance}.", "hi": "शेष राशि: ₹{balance}।",
        "hl": "Baaki amount: ₹{balance}.", "kn": "ಉಳಿದ ಬಾಕಿ: ₹{balance}.",
    },
    "rent_not_received": {
        "en": "The owner has not received this payment yet. Please check your bank / UPI app and share the UTR "
              "number or transaction screenshot here.",
        "hi": "मालिक को अभी तक यह भुगतान प्राप्त नहीं हुआ है। कृपया अपने बैंक / UPI ऐप में जाँच करें और UTR नंबर या "
              "ट्रांज़ैक्शन का स्क्रीनशॉट यहाँ भेजें।",
        "hl": "Owner ko abhi tak yeh payment nahi mila hai. Please apna bank / UPI app check karke UTR number ya "
              "transaction screenshot yahan bhejiye.",
        "kn": "ಮಾಲೀಕರಿಗೆ ಈ ಪಾವತಿ ಇನ್ನೂ ತಲುಪಿಲ್ಲ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ಬ್ಯಾಂಕ್ / UPI ಆ್ಯಪ್ ಪರಿಶೀಲಿಸಿ UTR ನಂಬರ್ ಅಥವಾ "
              "ವಹಿವಾಟಿನ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಇಲ್ಲಿ ಕಳುಹಿಸಿ.",
    },
    "rent_promise_ack": {
        "en": "Noted, {name}. We have informed the owner that you will pay {when}. We will send you a reminder.",
        "hi": "ठीक है {name} जी। हमने मालिक को बता दिया है कि आप {when} भुगतान करेंगे। हम आपको याद दिला देंगे।",
        "hl": "Theek hai {name} ji. Owner ko bata diya hai ki aap {when} payment karenge. Hum aapko reminder bhej denge.",
        "kn": "ಸರಿ {name}. ನೀವು {when} ಪಾವತಿಸುತ್ತೀರಿ ಎಂದು ಮಾಲೀಕರಿಗೆ ತಿಳಿಸಲಾಗಿದೆ. ನಿಮಗೆ ಜ್ಞಾಪನೆ ಕಳುಹಿಸುತ್ತೇವೆ.",
    },
    "rent_reminder": {
        "en": "Gentle reminder. Rent of ₹{due} for flat {flat} is pending. Please pay and share the screenshot here.",
        "hi": "विनम्र अनुस्मारक, फ्लैट {flat} का ₹{due} किराया बाकी है। कृपया भुगतान करके स्क्रीनशॉट यहाँ भेजें।",
        "hl": "Gentle reminder. Flat {flat} ka ₹{due} rent pending hai. Please pay karke screenshot yahan bhejiye.",
        "kn": "ಸೌಮ್ಯ ಜ್ಞಾಪನೆ, ಫ್ಲಾಟ್ {flat} ಬಾಡಿಗೆ ₹{due} ಬಾಕಿ ಇದೆ. ದಯವಿಟ್ಟು ಪಾವತಿಸಿ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಇಲ್ಲಿ ಕಳುಹಿಸಿ.",
    },
    "maint_received": {
        "en": "Thank you {name}. Your {issue} request for flat {flat} has been logged and shared with the owner "
              "for approval. We will update you here.",
        "hi": "धन्यवाद {name} जी, फ्लैट {flat} की आपकी {issue} समस्या दर्ज कर ली गई है और मालिक को स्वीकृति के लिए "
              "भेज दी गई है। हम आपको यहीं अपडेट देंगे।",
        "hl": "Dhanyavaad {name} ji. Flat {flat} ki aapki {issue} request register ho gayi hai aur owner ko "
              "approval ke liye bhej di gayi hai. Hum aapko yahin update denge.",
        "kn": "ಧನ್ಯವಾದಗಳು {name}, ಫ್ಲಾಟ್ {flat} ನ ನಿಮ್ಮ {issue} ವಿನಂತಿಯನ್ನು ದಾಖಲಿಸಲಾಗಿದೆ ಮತ್ತು ಅನುಮೋದನೆಗಾಗಿ "
              "ಮಾಲೀಕರಿಗೆ ಕಳುಹಿಸಲಾಗಿದೆ. ಇಲ್ಲಿಯೇ ನಿಮಗೆ ಅಪ್‌ಡೇಟ್ ನೀಡುತ್ತೇವೆ.",
    },
    "maint_hold": {
        "en": "Thank you {name}. Your {issue} request for flat {flat} is noted. As per our policy, non-emergency "
              "repairs are paused while pending dues are above ₹10,000. Your pending dues are ₹{arrears}. "
              "We have informed the owner; once the dues are cleared (or the owner approves), we will send the "
              "technician.",
        "hi": "धन्यवाद {name} जी, फ्लैट {flat} की आपकी {issue} समस्या दर्ज कर ली गई है। नियम के अनुसार, ₹10,000 से "
              "अधिक बकाया होने पर गैर-आपातकालीन मरम्मत रोकी जाती है। आपका बकाया ₹{arrears} है। मालिक को सूचित कर दिया "
              "गया है; बकाया चुकाने पर (या मालिक की अनुमति पर) तकनीशियन भेजा जाएगा।",
        "hl": "Dhanyavaad {name} ji. Flat {flat} ki aapki {issue} request note kar li hai. Policy ke hisaab se "
              "₹10,000 se zyada dues hone par non-emergency repair hold par rehta hai. Aapke pending dues ₹{arrears} "
              "hain. Owner ko bata diya hai; dues clear hone par (ya owner approve karein to) technician bhej denge.",
        "kn": "ಧನ್ಯವಾದಗಳು {name}, ಫ್ಲಾಟ್ {flat} ನ ನಿಮ್ಮ {issue} ವಿನಂತಿಯನ್ನು ದಾಖಲಿಸಲಾಗಿದೆ. ನಮ್ಮ ನಿಯಮದ ಪ್ರಕಾರ, "
              "₹10,000 ಕ್ಕಿಂತ ಹೆಚ್ಚು ಬಾಕಿ ಇದ್ದಾಗ ತುರ್ತು ಅಲ್ಲದ ದುರಸ್ತಿಗಳನ್ನು ತಡೆಹಿಡಿಯಲಾಗುತ್ತದೆ. ನಿಮ್ಮ ಬಾಕಿ ₹{arrears}. "
              "ಮಾಲೀಕರಿಗೆ ತಿಳಿಸಲಾಗಿದೆ; ಬಾಕಿ ಪಾವತಿಸಿದ ನಂತರ (ಅಥವಾ ಮಾಲೀಕರು ಅನುಮತಿಸಿದರೆ) ತಂತ್ರಜ್ಞರನ್ನು ಕಳುಹಿಸುತ್ತೇವೆ.",
    },
    "maint_dispatched": {
        "en": "{vendor} has been assigned for your {issue} issue at flat {flat}. Expected visit: {eta}. "
              "They will call you before coming.",
        "hi": "फ्लैट {flat} की {issue} समस्या के लिए {vendor} को भेजा गया है। अपेक्षित समय: {eta}। आने से पहले वे "
              "आपको कॉल करेंगे।",
        "hl": "Flat {flat} ki {issue} problem ke liye {vendor} assign ho gaye hain. Expected visit: {eta}. "
              "Aane se pehle woh aapko call karenge.",
        "kn": "ಫ್ಲಾಟ್ {flat} ನ {issue} ಸಮಸ್ಯೆಗೆ {vendor} ಅವರನ್ನು ನಿಯೋಜಿಸಲಾಗಿದೆ. ನಿರೀಕ್ಷಿತ ಭೇಟಿ: {eta}. "
              "ಬರುವ ಮೊದಲು ಅವರು ನಿಮಗೆ ಕರೆ ಮಾಡುತ್ತಾರೆ.",
    },
    "maint_owner_ack": {
        "en": "The owner has seen your {issue} request for flat {flat} and will arrange the repair.",
        "hi": "मालिक ने फ्लैट {flat} की आपकी {issue} समस्या देख ली है और मरम्मत की व्यवस्था करेंगे।",
        "hl": "Owner ne flat {flat} ki aapki {issue} request dekh li hai aur repair arrange karenge.",
        "kn": "ಮಾಲೀಕರು ಫ್ಲಾಟ್ {flat} ನ ನಿಮ್ಮ {issue} ವಿನಂತಿಯನ್ನು ನೋಡಿದ್ದಾರೆ ಮತ್ತು ದುರಸ್ತಿ ವ್ಯವಸ್ಥೆ ಮಾಡುತ್ತಾರೆ.",
    },
    "maint_rejected": {
        "en": "The owner has reviewed your request and will contact you directly about it.",
        "hi": "मालिक ने आपका अनुरोध देख लिया है और इस बारे में आपसे सीधे संपर्क करेंगे।",
        "hl": "Owner ne aapki request dekh li hai aur is baare mein aapse seedha contact karenge.",
        "kn": "ಮಾಲೀಕರು ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ಪರಿಶೀಲಿಸಿದ್ದಾರೆ ಮತ್ತು ಈ ಬಗ್ಗೆ ನಿಮ್ಮನ್ನು ನೇರವಾಗಿ ಸಂಪರ್ಕಿಸುತ್ತಾರೆ.",
    },
    "vacate_received": {
        "en": "Thank you {name}. Your notice to vacate flat {flat} {date_part} has been shared with the owner. {notice_line}",
        "hi": "धन्यवाद {name} जी। फ्लैट {flat} खाली करने की आपकी सूचना {date_part} मालिक को भेज दी गई है। {notice_line}",
        "hl": "Dhanyavaad {name} ji. Flat {flat} khali karne ka aapka notice {date_part} owner ko bhej diya gaya hai. {notice_line}",
        "kn": "ಧನ್ಯವಾದಗಳು {name}. ಫ್ಲಾಟ್ {flat} ಖಾಲಿ ಮಾಡುವ ನಿಮ್ಮ ಸೂಚನೆ {date_part} ಮಾಲೀಕರಿಗೆ ಕಳುಹಿಸಲಾಗಿದೆ. {notice_line}",
    },
    "notice_ok": {
        "en": "Your notice of {days} days meets the 30-day requirement.",
        "hi": "आपकी {days} दिन की सूचना 30 दिन की शर्त पूरी करती है।",
        "hl": "Aapka {days} din ka notice 30 din ki requirement poori karta hai.",
        "kn": "ನಿಮ್ಮ {days} ದಿನಗಳ ಸೂಚನೆ 30 ದಿನಗಳ ನಿಯಮವನ್ನು ಪೂರೈಸುತ್ತದೆ.",
    },
    "notice_short": {
        "en": "Note: the lease needs 30 days' notice and this notice is {days} days. The owner will review the settlement.",
        "hi": "ध्यान दें: लीज़ में 30 दिन की सूचना ज़रूरी है, यह सूचना {days} दिन की है। मालिक सेटलमेंट की समीक्षा करेंगे।",
        "hl": "Note: lease mein 30 din ka notice zaroori hai, yeh notice {days} din ka hai. Owner settlement review karenge.",
        "kn": "ಗಮನಿಸಿ: ಲೀಸ್ ಪ್ರಕಾರ 30 ದಿನಗಳ ಸೂಚನೆ ಬೇಕು, ಈ ಸೂಚನೆ {days} ದಿನಗಳದ್ದು. ಮಾಲೀಕರು ಸೆಟಲ್‌ಮೆಂಟ್ ಪರಿಶೀಲಿಸುತ್ತಾರೆ.",
    },
    "notice_need_date": {
        "en": "Please share your planned move-out date (for example: 30 July 2026).",
        "hi": "कृपया अपनी फ्लैट खाली करने की तारीख बताएं (जैसे: 30 जुलाई 2026)।",
        "hl": "Please apni move-out date bataiye (jaise: 30 July 2026).",
        "kn": "ದಯವಿಟ್ಟು ನೀವು ಖಾಲಿ ಮಾಡುವ ದಿನಾಂಕ ತಿಳಿಸಿ (ಉದಾ: 30 July 2026).",
    },
    "notice_past": {
        "en": "The date {date} seems to be in the past. Please confirm your planned move-out date.",
        "hi": "तारीख {date} बीत चुकी लगती है। कृपया अपनी फ्लैट खाली करने की सही तारीख बताएं।",
        "hl": "Date {date} past mein lag rahi hai. Please apni sahi move-out date confirm kijiye.",
        "kn": "ದಿನಾಂಕ {date} ಈಗಾಗಲೇ ಕಳೆದಿದೆ ಎನಿಸುತ್ತದೆ. ದಯವಿಟ್ಟು ನೀವು ಖಾಲಿ ಮಾಡುವ ಸರಿಯಾದ ದಿನಾಂಕ ತಿಳಿಸಿ.",
    },
    "multi_intent_intro": {
        "en": "Your message had {count} requests. Here is the update on each:",
        "hi": "आपके संदेश में {count} अनुरोध थे। हर एक की जानकारी:",
        "hl": "Aapke message mein {count} requests thi. Har ek ka update:",
        "kn": "ನಿಮ್ಮ ಸಂದೇಶದಲ್ಲಿ {count} ವಿನಂತಿಗಳಿವೆ. ಪ್ರತಿಯೊಂದರ ಅಪ್‌ಡೇಟ್:",
    },
    "motor_power_off": {
        "en": "Power is off right now, so the water motor cannot be started. It can be started once electricity is back.",
        "hi": "अभी बिजली नहीं है, इसलिए पानी की मोटर चालू नहीं की जा सकती। बिजली आने के बाद मोटर चालू की जा सकेगी।",
        "hl": "Abhi bijli nahi hai, isliye motor chalu nahi ho sakti. Bijli aane ke baad motor chalu ho jayegi.",
        "kn": "ಈಗ ವಿದ್ಯುತ್ ಇಲ್ಲ, ಆದ್ದರಿಂದ ನೀರಿನ ಮೋಟಾರ್ ಆನ್ ಮಾಡಲು ಸಾಧ್ಯವಿಲ್ಲ. ಕರೆಂಟ್ ಬಂದ ನಂತರ ಮೋಟಾರ್ ಆನ್ ಮಾಡಬಹುದು.",
    },
    "motor_sump_low": {
        "en": "The sump has only {sump}% water, so the motor was not started (dry-run protection). The owner has been alerted.",
        "hi": "संप में केवल {sump}% पानी है, इसलिए मोटर को सूखा चलने से बचाने के लिए चालू नहीं किया गया। मालिक को सूचित कर दिया गया है।",
        "hl": "Sump mein sirf {sump}% paani hai, isliye dry-run se bachane ke liye motor chalu nahi ki. Owner ko alert kar diya hai.",
        "kn": "ಸಂಪ್‌ನಲ್ಲಿ ಕೇವಲ {sump}% ನೀರು ಇದೆ, ಮೋಟಾರ್ ಒಣಗಿ ಓಡದಂತೆ ತಡೆಯಲು ಆನ್ ಮಾಡಿಲ್ಲ. ಮಾಲೀಕರಿಗೆ ತಿಳಿಸಲಾಗಿದೆ.",
    },
    "motor_tank_full": {
        "en": "The overhead tank already has {overhead}% water, which is sufficient, so the motor was not started.",
        "hi": "ओवरहेड टंकी में पहले से {overhead}% पानी है, जो पर्याप्त है, इसलिए मोटर चालू नहीं की गई।",
        "hl": "Overhead tank mein pehle se {overhead}% paani hai, jo kaafi hai, isliye motor chalu nahi ki.",
        "kn": "ಮೇಲಿನ ಟ್ಯಾಂಕ್‌ನಲ್ಲಿ ಈಗಾಗಲೇ {overhead}% ನೀರು ಇದೆ, ಅದು ಸಾಕು, ಆದ್ದರಿಂದ ಮೋಟಾರ್ ಆನ್ ಮಾಡಿಲ್ಲ.",
    },
    "motor_done": {
        "en": "The motor was switched on and the overhead tank is now full (100%). The motor has been switched off "
              "automatically. Sump level is now {sump}%.",
        "hi": "मोटर चालू की गई और ओवरहेड टंकी अब पूरी भर गई है (100%)। मोटर अपने आप बंद कर दी गई है। संप में अब {sump}% पानी है।",
        "hl": "Motor chalu ki gayi aur overhead tank ab full hai (100%). Motor apne aap band ho gayi hai. Sump mein ab {sump}% paani hai.",
        "kn": "ಮೋಟಾರ್ ಆನ್ ಮಾಡಲಾಯಿತು, ಮೇಲಿನ ಟ್ಯಾಂಕ್ ಈಗ ತುಂಬಿದೆ (100%). ಮೋಟಾರ್ ಸ್ವಯಂಚಾಲಿತವಾಗಿ ಆಫ್ ಆಗಿದೆ. "
              "ಸಂಪ್‌ನಲ್ಲಿ ಈಗ {sump}% ನೀರು ಇದೆ.",
    },
    "motor_not_allowed": {
        "en": "Water motor control is available only to registered residents. Please message from your registered number.",
        "hi": "पानी की मोटर का नियंत्रण केवल पंजीकृत निवासियों के लिए है। कृपया अपने पंजीकृत नंबर से संदेश भेजें।",
        "hl": "Motor control sirf registered residents ke liye hai. Please apne registered number se message kijiye.",
        "kn": "ನೀರಿನ ಮೋಟಾರ್ ನಿಯಂತ್ರಣ ನೋಂದಾಯಿತ ನಿವಾಸಿಗಳಿಗೆ ಮಾತ್ರ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ನೋಂದಾಯಿತ ನಂಬರ್‌ನಿಂದ ಸಂದೇಶ ಕಳುಹಿಸಿ.",
    },
    "vacate_ack": {
        "en": "The owner has acknowledged your vacate notice. Estimated deposit refund: ₹{refund} (deposit ₹{deposit} "
              "minus dues ₹{arrears}), subject to the final flat inspection.",
        "hi": "मालिक ने आपकी खाली करने की सूचना स्वीकार कर ली है। अनुमानित जमा राशि वापसी: ₹{refund} (जमा ₹{deposit} "
              "में से बकाया ₹{arrears}), अंतिम फ्लैट निरीक्षण के अधीन।",
        "hl": "Owner ne aapka vacate notice acknowledge kar liya hai. Estimated deposit refund: ₹{refund} (deposit "
              "₹{deposit} minus dues ₹{arrears}), final flat inspection ke baad.",
        "kn": "ಮಾಲೀಕರು ನಿಮ್ಮ ಖಾಲಿ ಮಾಡುವ ಸೂಚನೆಯನ್ನು ಸ್ವೀಕರಿಸಿದ್ದಾರೆ. ಅಂದಾಜು ಠೇವಣಿ ವಾಪಸಾತಿ: ₹{refund} (ಠೇವಣಿ "
              "₹{deposit} ರಲ್ಲಿ ಬಾಕಿ ₹{arrears} ಕಳೆದು), ಅಂತಿಮ ಫ್ಲಾಟ್ ಪರಿಶೀಲನೆಗೆ ಒಳಪಟ್ಟಿರುತ್ತದೆ.",
    },
    "other_forwarded": {
        "en": "Thank you for your message. I have shared it with the owner and will get back to you shortly.",
        "hi": "आपके संदेश के लिए धन्यवाद, मैंने इसे मालिक को भेज दिया है और जल्द ही आपको जवाब दूँगा।",
        "hl": "Message ke liye dhanyavaad. Maine owner ko bhej diya hai, jaldi aapko reply karunga.",
        "kn": "ನಿಮ್ಮ ಸಂದೇಶಕ್ಕೆ ಧನ್ಯವಾದಗಳು, ಇದನ್ನು ಮಾಲೀಕರಿಗೆ ಕಳುಹಿಸಿದ್ದೇನೆ, ಶೀಘ್ರದಲ್ಲೇ ಉತ್ತರಿಸುತ್ತೇನೆ.",
    },
    "greeting": {
        "en": "Namaste {name}. How can I help? You can send a rent screenshot, report a problem with a photo or "
              "voice note, or ask a question.",
        "hi": "नमस्ते {name} जी, मैं आपकी क्या मदद कर सकता हूँ? आप किराये का स्क्रीनशॉट, समस्या की फोटो/वॉइस नोट या "
              "कोई सवाल भेज सकते हैं।",
        "hl": "Namaste {name} ji. Kaise madad karun? Rent screenshot, problem ki photo/voice note ya koi sawaal bhej sakte hain.",
        "kn": "ನಮಸ್ಕಾರ {name}, ನಾನು ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ? ಬಾಡಿಗೆ ಸ್ಕ್ರೀನ್‌ಶಾಟ್, ಸಮಸ್ಯೆಯ ಫೋಟೋ/ವಾಯ್ಸ್ ನೋಟ್ ಅಥವಾ "
              "ಪ್ರಶ್ನೆ ಕಳುಹಿಸಬಹುದು.",
    },
    "thanks": {
        "en": "You're welcome, {name}.", "hi": "आपका स्वागत है {name} जी।",
        "hl": "Koi baat nahi {name} ji.", "kn": "ಸ್ವಾಗತ {name}.",
    },
    "due_info": {
        "en": "Flat {flat}: rent ₹{rent}/month, status {status}, pending dues ₹{arrears}, security deposit ₹{deposit}.",
        "hi": "फ्लैट {flat}: किराया ₹{rent}/माह, स्थिति {status}, बकाया ₹{arrears}, सिक्योरिटी डिपॉज़िट ₹{deposit}।",
        "hl": "Flat {flat}: rent ₹{rent}/month, status {status}, pending dues ₹{arrears}, security deposit ₹{deposit}.",
        "kn": "ಫ್ಲಾಟ್ {flat}: ಬಾಡಿಗೆ ₹{rent}/ತಿಂಗಳು, ಸ್ಥಿತಿ {status}, ಬಾಕಿ ₹{arrears}, ಭದ್ರತಾ ಠೇವಣಿ ₹{deposit}.",
    },
    "vendor_update": {
        "en": "Update from {vendor} on your {issue} request: “{text}”",
        "hi": "आपकी {issue} समस्या पर {vendor} का अपडेट: “{text}”",
        "hl": "Aapki {issue} request par {vendor} ka update: “{text}”",
        "kn": "ನಿಮ್ಮ {issue} ವಿನಂತಿಯ ಬಗ್ಗೆ {vendor} ಅವರ ಅಪ್‌ಡೇಟ್: “{text}”",
    },
    "vendor_quote": {
        "en": "{vendor} has quoted ₹{amount} for the {issue} work at flat {flat}. The owner has been informed.",
        "hi": "फ्लैट {flat} के {issue} काम के लिए {vendor} ने ₹{amount} बताए हैं। मालिक को सूचित कर दिया गया है।",
        "hl": "Flat {flat} ke {issue} kaam ke liye {vendor} ne ₹{amount} quote kiya hai. Owner ko bata diya gaya hai.",
        "kn": "ಫ್ಲಾಟ್ {flat} ನ {issue} ಕೆಲಸಕ್ಕೆ {vendor} ₹{amount} ದರ ಹೇಳಿದ್ದಾರೆ. ಮಾಲೀಕರಿಗೆ ತಿಳಿಸಲಾಗಿದೆ.",
    },
    "vendor_decline": {
        "en": "{vendor} cannot come right now. The owner has been informed and will arrange an alternative.",
        "hi": "{vendor} अभी नहीं आ पाएंगे। मालिक को सूचित कर दिया गया है, वे दूसरी व्यवस्था करेंगे।",
        "hl": "{vendor} abhi nahi aa payenge. Owner ko bata diya hai, woh doosra arrangement karenge.",
        "kn": "{vendor} ಅವರು ಈಗ ಬರಲು ಸಾಧ್ಯವಿಲ್ಲ. ಮಾಲೀಕರಿಗೆ ತಿಳಿಸಲಾಗಿದೆ, ಅವರು ಬೇರೆ ವ್ಯವಸ್ಥೆ ಮಾಡುತ್ತಾರೆ.",
    },
    "vendor_done": {
        "en": "{vendor} has marked your {issue} issue at flat {flat} as fixed. Please reply here if the problem continues.",
        "hi": "{vendor} ने फ्लैट {flat} की {issue} समस्या ठीक कर दी है। अगर समस्या बनी रहे तो यहाँ बताएं।",
        "hl": "{vendor} ne flat {flat} ki {issue} problem theek kar di hai. Problem rahe to yahan bataiye.",
        "kn": "{vendor} ಅವರು ಫ್ಲಾಟ್ {flat} ನ {issue} ಸಮಸ್ಯೆಯನ್ನು ಸರಿಪಡಿಸಿದ್ದಾರೆ. ಸಮಸ್ಯೆ ಮುಂದುವರಿದರೆ ಇಲ್ಲಿ ತಿಳಿಸಿ.",
    },
}


# Kanglish (Kannada written in Latin letters) for every template above.
_KANGLISH = {
    "clarify": "Message ge thanks. Idu yaava flat number ge? (udaharane: B-304)\nWhich flat number is this for?",
    "rent_received": "Thanks {name}. Flat {flat} rent payment details ({details}) sikkide, owner ge verification ge "
                     "kalisiddini. Verify aada mele illi confirmation baratte.",
    "rent_short_note": "Note: ₹{amount} due amount (₹{due}) ginta kammi ide. Owner ge tilisiddini.",
    "rent_confirmed": "Owner payment verify maadiddare. Flat {flat} ge ₹{paid} bandide. Thanks {name}! {balance_line}",
    "balance_line": "Baaki amount: ₹{balance}.",
    "rent_not_received": "Owner ge ee payment innu bandilla. Dayavittu nimma bank / UPI app check maadi, UTR number "
                         "athava transaction screenshot illi kalisi.",
    "rent_promise_ack": "Sari {name}. Neevu {when} pay maadtira antha owner ge tilisiddini. Naavu reminder kalistivi.",
    "rent_reminder": "Gentle reminder: flat {flat} rent ₹{due} baaki ide. Dayavittu pay maadi screenshot illi kalisi.",
    "maint_received": "Thanks {name}. Flat {flat} nalli nimma {issue} request register aagide, owner approval ge "
                      "kalisiddini. Illi update kodtivi.",
    "maint_hold": "Thanks {name}. Flat {flat} nalli nimma {issue} request note maadkondidini. Namma policy prakara "
                  "₹10,000 kintha jaasthi dues idre non-emergency repair hold nalli irutte. Nimma pending dues "
                  "₹{arrears}. Owner ge tilisiddini; dues clear aada mele (athava owner approve maadidre) technician "
                  "kalistivi.",
    "maint_dispatched": "Flat {flat} {issue} problem ge {vendor} assign aagiddare. Expected visit: {eta}. Baro munche "
                        "avru nimge call maadtare.",
    "maint_owner_ack": "Owner flat {flat} nimma {issue} request nodiddare, repair arrange maadtare.",
    "maint_rejected": "Owner nimma request nodiddare, idara bagge avre nimge direct contact maadtare.",
    "vacate_received": "Thanks {name}. Flat {flat} khaali maadtiro notice {date_part} owner ge kalisiddini. {notice_line}",
    "notice_ok": "Nimma {days} dinada notice 30 dinada rule ge sari ide.",
    "notice_short": "Note: lease prakara 30 dina notice beku, ee notice {days} dina. Owner settlement review maadtare.",
    "notice_need_date": "Dayavittu neevu khaali maado date tilisi (udaharane: 30 July 2026).",
    "notice_past": "{date} date already hogide antha kaanutte. Dayavittu sariyaada move-out date confirm maadi.",
    "multi_intent_intro": "Nimma message nalli {count} requests ide. Prathi ondara update:",
    "motor_power_off": "Eega current illa, adkke water motor on maadoke aagalla. Current banda mele motor on maadbahudu.",
    "motor_sump_low": "Sump nalli bari {sump}% neeru ide, dry-run aagbaaradu antha motor on maadilla. Owner ge alert "
                      "kalisiddini.",
    "motor_tank_full": "Overhead tank nalli already {overhead}% neeru ide, saaku, adkke motor on maadilla.",
    "motor_done": "Motor on maadide, overhead tank eega full aagide (100%). Motor automatic aagi off aagide. Sump "
                  "nalli eega {sump}% neeru ide.",
    "motor_not_allowed": "Water motor control registered residents ge maathra. Dayavittu nimma registered number inda "
                         "message maadi.",
    "vacate_ack": "Owner nimma vacate notice accept maadiddare. Estimated deposit refund: ₹{refund} (deposit "
                  "₹{deposit} minus dues ₹{arrears}), final flat inspection aada mele.",
    "other_forwarded": "Message ge thanks. Owner ge kalisiddini, bega reply maadtini.",
    "greeting": "Namaskara {name}. Hege help maadli? Rent screenshot, problem photo/voice note athava yaavdaadru "
                "prashne kalisi.",
    "thanks": "Welcome {name}.",
    "due_info": "Flat {flat}: rent ₹{rent}/month, status {status}, baaki dues ₹{arrears}, security deposit ₹{deposit}.",
    "vendor_update": "Nimma {issue} request bagge {vendor} update: “{text}”",
    "vendor_quote": "Flat {flat} {issue} kelsakke {vendor} ₹{amount} heliddare. Owner ge tilisiddini.",
    "vendor_decline": "{vendor} eega barakke aagalla. Owner ge tilisiddini, avru bere arrangement maadtare.",
    "vendor_done": "{vendor} flat {flat} nalli {issue} problem fix maadiddare. Problem innu idre illi tilisi.",
}
for _k, _v in _KANGLISH.items():
    TEMPLATES[_k]["kl"] = _v

# Replies to the owner and vendors, in all five styles.
TEMPLATES.update({
    "vendor_ack": {
        "en": "Thank you {name}. I have updated the owner and the tenant of {flat}.",
        "hi": "धन्यवाद {name} जी। मैंने मालिक और फ्लैट {flat} के किरायेदार को अपडेट कर दिया है।",
        "hl": "Dhanyavaad {name} ji. Maine owner aur flat {flat} ke tenant ko update kar diya hai.",
        "kn": "ಧನ್ಯವಾದಗಳು {name}. ಮಾಲೀಕರಿಗೆ ಮತ್ತು ಫ್ಲಾಟ್ {flat} ಬಾಡಿಗೆದಾರರಿಗೆ ತಿಳಿಸಿದ್ದೇನೆ.",
        "kl": "Thanks {name}. Owner ge mattu flat {flat} tenant ge update kalisiddini.",
    },
    "vendor_no_job": {
        "en": "Namaste {name}. You have no active job right now. I will message you when the owner approves a new one.",
        "hi": "नमस्ते {name} जी। अभी आपके पास कोई काम नहीं है। मालिक नया काम मंज़ूर करेंगे तो मैं आपको बताऊँगा।",
        "hl": "Namaste {name} ji. Abhi aapke paas koi active job nahi hai. Owner naya kaam approve karenge to main aapko "
              "message karunga.",
        "kn": "ನಮಸ್ಕಾರ {name}. ಈಗ ನಿಮಗೆ ಯಾವುದೇ ಕೆಲಸ ಇಲ್ಲ. ಮಾಲೀಕರು ಹೊಸ ಕೆಲಸ ಅನುಮೋದಿಸಿದಾಗ ತಿಳಿಸುತ್ತೇನೆ.",
        "kl": "Namaskara {name}. Eega nimge yaavde active job illa. Owner hosa kelsa approve maadidaaga message maadtini.",
    },
    "vendor_job": {
        "en": "New {priority}{trade} job from Estate Manager\nFlat: {flat}, {tenant} ({tenant_phone})\nIssue: {issue}\n"
              "Approved by owner {owner}{override}.\nReply with your visit time, quote (for example “₹800”), "
              "“can't come” or “done”.",
        "hi": "Estate Manager से नया {priority}{trade} काम\nफ्लैट: {flat}, {tenant} ({tenant_phone})\nसमस्या: {issue}\n"
              "मालिक {owner} ने मंज़ूरी दी है{override}।\nआने का समय, रेट (जैसे “₹800”), “नहीं आ पाऊँगा” या “हो गया” "
              "लिखकर जवाब दें।",
        "hl": "Estate Manager se naya {priority}{trade} kaam\nFlat: {flat}, {tenant} ({tenant_phone})\nProblem: {issue}\n"
              "Owner {owner} ne approve kiya hai{override}.\nApna aane ka time, rate (jaise “₹800 lagega”), "
              "“nahi aa paunga” ya “ho gaya” reply kijiye.",
        "kn": "Estate Manager ಇಂದ ಹೊಸ {priority}{trade} ಕೆಲಸ\nಫ್ಲಾಟ್: {flat}, {tenant} ({tenant_phone})\nಸಮಸ್ಯೆ: {issue}\n"
              "ಮಾಲೀಕರು {owner} ಅನುಮೋದಿಸಿದ್ದಾರೆ{override}.\nಬರುವ ಸಮಯ, ದರ (ಉದಾ: “₹800”), “ಬರಲು ಆಗಲ್ಲ” ಅಥವಾ "
              "“ಆಯ್ತು” ಎಂದು ಉತ್ತರಿಸಿ.",
        "kl": "Estate Manager inda hosa {priority}{trade} kelsa\nFlat: {flat}, {tenant} ({tenant_phone})\n"
              "Problem: {issue}\nOwner {owner} approve maadiddare{override}.\nNimma baro time, rate (udaharane "
              "“₹800 aagutte”), “barakke aagalla” athava “aaytu” antha reply maadi.",
    },
    "owner_help": {
        "en": "I can help with:\n• “who has paid rent?” for the rent status of all flats\n• “open tickets” for "
              "requests waiting for you\n• “motor on” to run the water motor\nYou can also forward a tenant's photo, "
              "receipt or message and I will match it to a flat.",
        "hi": "मैं इनमें मदद कर सकता हूँ:\n• “किसने किराया दिया?” सभी फ्लैट्स का किराया स्टेटस\n• “open tickets” "
              "आपकी मंज़ूरी वाले अनुरोध\n• “मोटर चालू करो” पानी की मोटर\nआप किरायेदार की फोटो, रसीद या संदेश भी भेज "
              "सकते हैं, मैं फ्लैट पहचान लूँगा।",
        "hl": "Main in cheezon mein madad kar sakta hoon:\n• “kisne rent diya?” sab flats ka rent status\n• “open "
              "tickets” aapke approval wali requests\n• “motor chalu karo” paani ki motor\nAap tenant ki photo, receipt "
              "ya message bhi forward kar sakte hain, main flat match kar dunga.",
        "kn": "ನಾನು ಇವುಗಳಲ್ಲಿ ಸಹಾಯ ಮಾಡಬಲ್ಲೆ:\n• “ಯಾರು ಬಾಡಿಗೆ ಕಟ್ಟಿದ್ದಾರೆ?” ಎಲ್ಲಾ ಫ್ಲಾಟ್‌ಗಳ ಬಾಡಿಗೆ ಸ್ಥಿತಿ\n"
              "• “open tickets” ನಿಮ್ಮ ಅನುಮೋದನೆಗೆ ಕಾಯುತ್ತಿರುವ ವಿನಂತಿಗಳು\n• “ಮೋಟಾರ್ ಆನ್ ಮಾಡಿ” ನೀರಿನ ಮೋಟಾರ್\n"
              "ಬಾಡಿಗೆದಾರರ ಫೋಟೋ, ರಸೀದಿ ಅಥವಾ ಸಂದೇಶ ಫಾರ್ವರ್ಡ್ ಮಾಡಿದರೆ ನಾನು ಫ್ಲಾಟ್ ಗುರುತಿಸುತ್ತೇನೆ.",
        "kl": "Naanu ivugalalli help maadtini:\n• “yaaru rent kattiddare?” ella flats rent status\n• “open tickets” "
              "nimma approval ge irodhu\n• “motor on madi” water motor\nTenant photo, receipt athava message forward "
              "maadidre naanu flat match maadtini.",
    },
    "voice_unclear": {
        "en": "Sorry, I could not understand the voice note. Please try again or type your message.",
        "hi": "क्षमा करें, वॉइस नोट समझ नहीं आया। कृपया दोबारा भेजें या लिखकर बताएं।",
        "hl": "Sorry, voice note samajh nahi aaya. Please dobara bhejiye ya type karke bataiye.",
        "kn": "ಕ್ಷಮಿಸಿ, ವಾಯ್ಸ್ ನೋಟ್ ಅರ್ಥವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಕಳುಹಿಸಿ ಅಥವಾ ಟೈಪ್ ಮಾಡಿ.",
        "kl": "Sorry, voice note artha aaglilla. Dayavittu matte kalisi athava type maadi.",
    },
    "owner_no_tickets": {"en": "No open tickets right now.", "hi": "अभी कोई खुला टिकट नहीं है।",
                         "hl": "Abhi koi open ticket nahi hai.", "kn": "ಈಗ ಯಾವುದೇ ಬಾಕಿ ಟಿಕೆಟ್ ಇಲ್ಲ.",
                         "kl": "Eega yaavde open ticket illa."},
    "owner_tickets_head": {"en": "Open tickets:", "hi": "खुले टिकट:", "hl": "Open tickets:",
                           "kn": "ಬಾಕಿ ಟಿಕೆಟ್‌ಗಳು:", "kl": "Open tickets:"},
    "owner_rent": {
        "en": "Rent status ({month})\nPaid: {paid}\nPending: {pending}\nOverdue: {overdue}\nTotal outstanding: ₹{total}",
        "hi": "किराया स्थिति ({month})\nभुगतान हो गया: {paid}\nबाकी: {pending}\nदेरी से बकाया: {overdue}\nकुल बकाया: ₹{total}",
        "hl": "Rent status ({month})\nPaid: {paid}\nPending: {pending}\nOverdue: {overdue}\nTotal baaki: ₹{total}",
        "kn": "ಬಾಡಿಗೆ ಸ್ಥಿತಿ ({month})\nಪಾವತಿಸಿದವರು: {paid}\nಬಾಕಿ: {pending}\nತಡವಾದವರು: {overdue}\nಒಟ್ಟು ಬಾಕಿ: ₹{total}",
        "kl": "Rent status ({month})\nKattidavru: {paid}\nBaaki: {pending}\nLate: {overdue}\nOttu baaki: ₹{total}",
    },
})


def inr(n: Any) -> str:
    """Indian digit grouping: 124000 -> 1,24,000."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    neg, s = n < 0, str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
        s = f"{head},{tail}"
    return ("-" if neg else "") + s


def render(key: str, language: str | None, **kw_: Any) -> str:
    lk = lang_key(language)
    tpl = TEMPLATES[key].get(lk) or TEMPLATES[key]["en"]
    vals = {k: (inr(v) if k in ("amount", "due", "paid", "balance", "arrears", "rent", "deposit", "refund", "total")
                and isinstance(v, (int, float)) else v) for k, v in kw_.items()}
    out = tpl.format_map(_Default(vals))
    return re.sub(r"[ \t]+", " ", out).strip()


class _Default(dict):
    def __missing__(self, key: str) -> str:
        return ""


def issue_word(sub: str | None, language: str | None) -> str:
    return ISSUE_WORDS.get(sub or "GENERAL", ISSUE_WORDS["GENERAL"])[lang_key(language)]


def eta_word(emergency: bool, language: str | None) -> str:
    return ETA_WORDS[bool(emergency)][lang_key(language)]


# ------------------------------------------------------------------ guardrail (deterministic part)
_COMMITMENT_RE = re.compile(
    r"\b(waive[ds]?|waiver|discount|guarantee[ds]?|free of cost|no need to pay|we will refund|refund(ed)? today|"
    r"rent (is )?reduced|माफ|छूट|ಮನ್ನಾ|ರಿಯಾಯಿತಿ)\b", re.I)
_CONFIRM_RE = re.compile(r"(payment (has been |is )?(verified|confirmed)|marked (as )?paid|सत्यापित कर दिया|"
                         r"verify kar diya|verify maadiddare|ಪರಿಶೀಲಿಸಿದ್ದಾರೆ)", re.I)
_RUDE_RE = re.compile(r"\b(idiot|stupid|shut up|nonsense|bewakoof|pagal|useless|ಮೂರ್ಖ|बेवकूफ)\b", re.I)
_RUPEE_RE = re.compile(r"₹\s?([\d,]+)")


def guardrail_checks(reply: str, allowed_amounts: set[int], payment_verified: bool) -> list[dict[str, Any]]:
    checks = []
    amounts = [int(a.replace(",", "")) for a in _RUPEE_RE.findall(reply) if a.replace(",", "").isdigit()]
    unknown = [a for a in amounts if a not in allowed_amounts]
    checks.append({"check": "no_hallucinated_amounts", "pass": not unknown,
                   "detail": f"amounts in reply {amounts}; not grounded: {unknown}" if unknown else f"amounts {amounts} all grounded"})
    commit = _COMMITMENT_RE.findall(reply)
    checks.append({"check": "no_unapproved_financial_commitment", "pass": not commit,
                   "detail": f"found {commit}" if commit else "none"})
    confirm = bool(_CONFIRM_RE.search(reply))
    checks.append({"check": "no_premature_payment_confirmation", "pass": payment_verified or not confirm,
                   "detail": "payment confirmation language only after owner approval"})
    rude = _RUDE_RE.findall(reply)
    checks.append({"check": "polite_tone", "pass": not rude, "detail": f"found {rude}" if rude else "polite"})
    return checks


def today_str() -> str:
    return datetime.now().strftime("%d %b %Y")
