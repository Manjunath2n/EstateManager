* Workflow: An independent apartment owner/manager in India managing rent proofs, maintenance requests, vacate notices, and vendor dispatch for multiple tenants over WhatsApp.
* Input: Multilingual text, voice notes (Hindi/Hinglish/Kannada/English), photos of leaks/bills, and doc-only UPI screenshots/PDFs.
* Action: Extracts structured records via SIE, maps messy references to flats with confidence scores, enforces arrears/notice rules, routes maintenance to pre-registered plumbers/electricians, and queues Owner approvals with guardrailed replies.
* Proof: Live SIE trace on every ticket, structured JSON output, confidence scores, and 5 built-in end-to-end demo cases (including low-confidence clarification and arrears rule hold).

# Estate Manager

A WhatsApp-native desk for Indian landlords. Tenants message one number in any language; an agent built on the Superlinked Inference Engine (`sie-sdk`) turns each message into an owner-approvable action card.

## What Already Exists
MyGate, NoBrokerHood and Adda are society apps. Tenants must install them and fill structured, English-first forms for complaints and payments. Estate Manager works the other way round: it takes unstructured vernacular voice notes and doc-only WhatsApp proofs (a bare UPI screenshot with no text) and turns them straight into an owner's rent ledger and vendor workflow, with no new app for the tenant.

## Run it
```bash
cp .env.example .env            # add SIE_API_KEY for live SIE; leave empty for mock mode
cd sample_assets && pip install pillow reportlab && python generate_assets.py && cd ..   # already generated once
cd backend && pip install -r requirements.txt && uvicorn main:app --reload --port 8000
cd frontend && npm install && npm run dev                                               # http://localhost:3000
```

## Architecture
- `backend/services/sie_pipeline.py`: `extract` (speech-to-text, OCR, GLiNER NER), `score` (BGE reranker for flat matching and tone guard). Every call is logged to `agent_trace` and shown under **View SIE Trace**.
- `backend/services/rules_engine.py`: deterministic rules. Confidence < 0.75 asks for clarification, never guesses. Non-emergency maintenance with arrears > ₹10,000 is `HELD_BY_RULE`. Under 30 days' notice flags `NOTICE_SHORTFALL` in the deposit settlement.
- `backend/services/llm_agent.py`: classification and replies in Hindi, Kannada, Hinglish and English. Vetted templates by default; set `LLM_API_KEY` to have a frontier LLM polish wording (facts are fixed, and the guard runs afterwards).
- Nothing reaches a tenant or vendor before the owner approves, except the clarification question for low-confidence messages.

## Demo cases (one click each)
1. B-304 Hindi voice note about a sink leak → plumber assigned, Hindi reply drafted.
2. A-101 UPI screenshot, no text → ₹22,000 / UTR extracted, queued for "Verify & Mark Paid".
3. Unknown number: "Send electrician to Gupta's corner flat in A wing" → matches A-101 (0.95).
4. Unknown number, blurry receipt → confidence 0.20, agent asks for the flat number in chat.
5. C-102 (₹24,000 arrears) asks for AC repair → held by rule, Kannada/Hinglish explanation.

After approving case 1, switch the left panel to **Ramesh Plumber** to see the dispatch message and photo.

## Mock vs live SIE
Without `SIE_API_KEY` the pipeline runs deterministic stand-ins (marked `mode: "mock"` in the trace). In mock mode, voice notes and images cannot really be transcribed or OCR'd, so each demo preset carries the expected transcript/OCR text. With a key, calls go to SIE Serverless; if a call fails the step falls back to mock and the error appears in the trace. STT and OCR model names are env-configurable because available SIE models may differ.
