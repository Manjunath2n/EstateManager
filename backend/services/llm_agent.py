"""Classification helpers + multilingual reply drafting.

If LLM_API_KEY is set the reply is drafted by the configured frontier model (LLM_PROVIDER=openai|gemini|anthropic).
Without a key, vetted templates are used so the demo works offline. Either way the draft goes through the SIE guard.
"""
import os, re, httpx

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")

KW = {
    "VACATE_NOTICE": r"vacate|move[- ]?out|moving out|leaving the flat|notice period|खाली|ಖಾಲಿ|flat chhod|chhod rahe",
    "RENT_PAYMENT": r"\brent\b|upi|utr|paid|payment|transferred|₹|rs\.?\s?\d|किराया|ಬಾಡಿಗೆ|kiraya|bhej diya|transaction",
    "MAINTENANCE": r"leak|tap|sink|pipe|paani|pani|water|plumb|electric|wire|light|fan|switch|ac\b|a\.c|repair|lock|door|broken|टपक|लीक|पानी|ನೀರು|short circuit|sparking|geyser|kharab",
}
SUB = {
    "PLUMBING": r"leak|tap|sink|pipe|paani|pani|water|plumb|टपक|लीक|पानी|ನೀರು|toilet|flush|drain",
    "ELECTRICAL": r"electric|wire|light|fan|switch|\bac\b|a\.c|short circuit|sparking|geyser|बिजली",
    "CARPENTRY": r"lock|door|window|cupboard|wardrobe|hinge|furniture|दरवाज़ा",
}
EMERGENCY = r"emergency|urgent|flood|flooding|sparking|short circuit|fire|gas leak|burst|turant|jaldi|abhi|तुरंत"


def classify(text: str, has_utr: bool = False, has_doc_only: bool = False) -> str:
    t = text.lower()
    if re.search(KW["VACATE_NOTICE"], t):
        return "VACATE_NOTICE"
    if has_utr or has_doc_only or (re.search(KW["RENT_PAYMENT"], t) and not re.search(KW["MAINTENANCE"], t)):
        return "RENT_PAYMENT"
    if re.search(KW["MAINTENANCE"], t):
        return "MAINTENANCE"
    return "OTHER_INFO"


def sub_category(text: str) -> str:
    for k, rx in SUB.items():
        if re.search(rx, text.lower()):
            return k
    return "GENERAL"


def is_emergency(text: str) -> bool:
    return bool(re.search(EMERGENCY, text.lower()))


def _inr(n):
    return f"₹{int(n):,}"


T = {  # vetted templates: (kind, language) -> text
    ("RENT_OK", "English"): "Hi {name}, we received your rent payment of {amt} for flat {flat}. Thank you!",
    ("RENT_OK", "Hindi"): "नमस्ते {name} जी, फ्लैट {flat} के लिए आपका {amt} का किराया मिल गया है। धन्यवाद!",
    ("RENT_OK", "Hinglish"): "Hi {name} ji, flat {flat} ka {amt} rent mil gaya hai. Thank you!",
    ("RENT_OK", "Kannada"): "ನಮಸ್ಕಾರ {name}, ಫ್ಲ್ಯಾಟ್ {flat} ಗೆ ನಿಮ್ಮ {amt} ಬಾಡಿಗೆ ಸ್ವೀಕರಿಸಲಾಗಿದೆ. ಧನ್ಯವಾದಗಳು!",
    ("MAINT_OK", "English"): "Hi {name}, we've logged your {sub} issue for flat {flat}. {vendor} will contact you shortly.",
    ("MAINT_OK", "Hindi"): "नमस्ते {name} जी, फ्लैट {flat} की समस्या दर्ज हो गई है। {vendor} जल्द ही आपसे संपर्क करेंगे।",
    ("MAINT_OK", "Hinglish"): "Hi {name} ji, flat {flat} ka issue note kar liya hai. {vendor} jaldi aapko call karenge.",
    ("MAINT_OK", "Kannada"): "ನಮಸ್ಕಾರ {name}, ಫ್ಲ್ಯಾಟ್ {flat} ಸಮಸ್ಯೆ ದಾಖಲಿಸಲಾಗಿದೆ. {vendor} ಶೀಘ್ರದಲ್ಲೇ ಸಂಪರ್ಕಿಸುತ್ತಾರೆ.",
    ("HOLD", "English"): "Hi {name}, we can't schedule non-emergency repairs while dues above ₹10,000 are pending. Your pending amount is {arrears}. Once it is cleared we'll send a vendor right away.",
    ("HOLD", "Hindi"): "नमस्ते {name} जी, ₹10,000 से अधिक बकाया होने पर सामान्य मरम्मत शेड्यूल नहीं की जा सकती। आपका बकाया {arrears} है। भुगतान के बाद हम तुरंत वेंडर भेजेंगे।",
    ("HOLD", "Hinglish"): "Hi {name} ji, ₹10,000 se zyada dues pending hone par non-emergency repair schedule nahi ho sakti. Aapka pending {arrears} hai. Clear hote hi vendor bhej denge.",
    ("HOLD", "Kannada"): "ನಮಸ್ಕಾರ {name}, ₹10,000 ಕ್ಕಿಂತ ಹೆಚ್ಚು ಬಾಕಿ ಇದ್ದಾಗ ತುರ್ತು ಅಲ್ಲದ ದುರಸ್ತಿ ನಿಗದಿಪಡಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. ನಿಮ್ಮ ಬಾಕಿ {arrears}. ಪಾವತಿ ಮಾಡಿದ ನಂತರ ತಕ್ಷಣ ವೆಂಡರ್ ಕಳುಹಿಸುತ್ತೇವೆ. (Hinglish: Aapka pending {arrears} clear hote hi vendor bhej denge.)",
    ("VACATE", "English"): "Hi {name}, we've received your vacate notice for flat {flat}. The owner will review it and share the settlement details with you.",
    ("VACATE", "Hindi"): "नमस्ते {name} जी, फ्लैट {flat} का खाली करने का नोटिस मिल गया है। मालिक समीक्षा कर सेटलमेंट की जानकारी देंगे।",
    ("VACATE", "Hinglish"): "Hi {name} ji, flat {flat} ka vacate notice mil gaya hai. Owner review karke settlement details bhejenge.",
    ("VACATE", "Kannada"): "ನಮಸ್ಕಾರ {name}, ಫ್ಲ್ಯಾಟ್ {flat} ಖಾಲಿ ಮಾಡುವ ನೋಟಿಸ್ ಸ್ವೀಕರಿಸಲಾಗಿದೆ. ಮಾಲೀಕರು ಪರಿಶೀಲಿಸಿ ವಿವರ ಹಂಚಿಕೊಳ್ಳುತ್ತಾರೆ.",
    ("INFO", "English"): "Hi {name}, thanks for your message. The owner has been informed and will get back to you shortly.",
    ("INFO", "Hindi"): "नमस्ते {name} जी, आपका संदेश मिल गया है। मालिक जल्द ही जवाब देंगे।",
    ("INFO", "Hinglish"): "Hi {name} ji, aapka message mil gaya. Owner jaldi reply karenge.",
    ("INFO", "Kannada"): "ನಮಸ್ಕಾರ {name}, ನಿಮ್ಮ ಸಂದೇಶ ಸಿಕ್ಕಿದೆ. ಮಾಲೀಕರು ಶೀಘ್ರದಲ್ಲೇ ಉತ್ತರಿಸುತ್ತಾರೆ.",
}
CLARIFY = "Hello! We couldn't tell which flat this is for. Could you please reply with your flat number (e.g. B-304) or send a clearer screenshot? / कृपया अपना फ्लैट नंबर बताएं।"


def draft_reply(kind: str, lang: str, **kw) -> str:
    if kind == "CLARIFY":
        return CLARIFY
    base = T.get((kind, lang)) or T[(kind, "English")]
    kw = {**kw, "amt": _inr(kw["amt"]) if kw.get("amt") else "", "arrears": _inr(kw.get("arrears") or 0)}
    text = base.format(**{k: kw.get(k, "") for k in ["name", "flat", "amt", "sub", "vendor", "arrears"]})
    return _polish_with_llm(text, lang) if LLM_API_KEY else text


def _polish_with_llm(text: str, lang: str) -> str:
    """Optional: ask the frontier LLM to improve fluency WITHOUT changing facts. Falls back to the template on any error."""
    prompt = (f"Rewrite this WhatsApp message from a landlord in natural, polite {lang}. Keep every number, name and fact "
              f"exactly the same, add no commitments or new amounts. Return only the message.\n\n{text}")
    try:
        if LLM_PROVIDER == "openai":
            r = httpx.post("https://api.openai.com/v1/chat/completions", headers={"Authorization": f"Bearer {LLM_API_KEY}"},
                           json={"model": LLM_MODEL or "gpt-4o-mini", "messages": [{"role": "user", "content": prompt}]}, timeout=20)
            return r.json()["choices"][0]["message"]["content"].strip()
        if LLM_PROVIDER == "anthropic":
            r = httpx.post("https://api.anthropic.com/v1/messages", headers={"x-api-key": LLM_API_KEY, "anthropic-version": "2023-06-01"},
                           json={"model": LLM_MODEL or "claude-sonnet-4-5", "max_tokens": 400, "messages": [{"role": "user", "content": prompt}]}, timeout=20)
            return r.json()["content"][0]["text"].strip()
        if LLM_PROVIDER == "gemini":
            m = LLM_MODEL or "gemini-2.0-flash"
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={LLM_API_KEY}",
                           json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=20)
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        pass
    return text
