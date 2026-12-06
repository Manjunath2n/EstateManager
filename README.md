* **Workflow:** An independent apartment owner in India managing rent proofs, maintenance requests, vacate notices, and vendor dispatch for multiple tenants over WhatsApp.
* **Input:** Multilingual text, voice notes (Hindi/Hinglish/Kannada/Kanglish/English), photos of leaks/bills, and doc-only UPI screenshots/PDFs.
* **Action:** Extracts structured records via SIE, maps messy references to flats with confidence scores, enforces arrears/notice rules, routes maintenance to pre-registered plumbers/electricians, and executes Owner approvals via WhatsApp + Dashboard.
* **Proof:** Live SIE Trace panel on every ticket, structured JSON output, confidence scores, live ledger updates, and 5 one-click end-to-end demo cases.

# Estate Manager

A WhatsApp-style web app where an owner, a plumber, an electrician and tenants all message one central
**Estate Manager** number. Every tenant message (text, voice note, photo, PDF, or a file with no text at all) goes
through the **Superlinked Inference Engine (SIE)**. The app maps it to a flat with a confidence score, checks it
against deterministic rent and lease rules, and routes it to the owner for a one-tap decision. Approved repairs go
to the vendor's chat.

There is no build step: FastAPI serves the API and a vanilla HTML/CSS/JS front end on one port.

## Quick start

```powershell
# Python 3.12+ is required (sie-sdk does not support 3.11)
py -3.13 -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env           # then put your SIE_API_KEY in .env
uvicorn main:app --reload --port 8000
```

Open http://localhost:8000. On first start the app creates `estate.db`, seeds the 5 profiles, and generates the
demo files in `sample_assets/`.

Without `SIE_API_KEY` the app runs in **Mock SIE** mode. Demo files get known transcripts and OCR text, and
regex and token-overlap parsers stand in for the models. The trace panel marks every step as `mock` or
`fallback`, so it is always clear which results came from live models.

To start over, click **Reset demo data** at the bottom of the left sidebar. This deletes all chats, tickets,
added tenants, ledger changes, uploaded files and IoT history, and restores the 5 original profiles. It does the
same as `POST /api/reset`.

## Demo buttons (shown only in the chat of the person who sends them)

Each profile's chat shows only the demo messages that person would send. Tenant demos appear in tenant chats,
owner demos in the owner's chat, and vendor demos in vendor chats.

| Chat | Button | What happens |
|---|---|---|
| Rajesh (B-304) | Voice note: sink leak | SIE Whisper transcribes a Hinglish voice note, keywords route it to PLUMBING, the registered phone gives confidence 1.00, and the owner gets **Approve & Dispatch Vendor**. The reply is in Hinglish, like the voice note |
| Rajesh | Doc-only UPI receipt | A screenshot with no text. SIE GLM-OCR reads it, GLiNER2 extracts ₹22,000 and UTR 415623789012, the owner gets **Verify & Mark Paid**, and the ledger flips to PAID on approval |
| Rajesh | Leak + rent in one message | "Bathroom ka tap leak ho raha hai, aur maine 15000 rent bhej diya, 7000 baaki hai" creates two tickets: a plumbing request and a rent claim of ₹15,000 paid with ₹7,000 remaining |
| Rajesh | Hindi script question | "मेरा कितना किराया बाकी है?" is answered in Devanagari without bothering the owner |
| Priya (C-102, ₹24,000 arrears) | AC repair, arrears hold | The arrears rule (> ₹10,000, non-emergency) sets **HELD_BY_RULE**, Priya gets a polite Kanglish explanation, and the owner gets **Override & Dispatch** |
| Priya | Part payment (Kanglish) | "Nanu 15000 katidhini, 9000 baki irrodhu" records ₹15,000 paid and ₹9,000 remaining |
| Priya | Motor on (Kanglish) | The water motor safety rules run against the simulated IoT state (see below) |
| Owner | Messy reference: Sharma ji's flat | The owner writes "Send electrician to Sharma ji's B-wing 3rd floor flat…". The SIE Qwen3 reranker matches B-304 at about 0.999 (C-102 at about 0.007), and the owner gets an approval card. On approval, Suresh gets the job and Rajesh gets the ETA |
| Owner | Forward blurry receipt | The reranker scores are low and close (about 0.54), so the app asks *"Which flat number is this for?"* instead of guessing. Replying "C-102" completes the same ticket |
| Owner | Rent status (Kanglish) | "Yaaru rent kattilla? Status heli." returns the rent status in Kanglish |
| Owner | Motor on (Hinglish) | "Motor chalu karo, tank khali hai." The owner can run the motor too |
| Ramesh Plumber | Visit time + quote, Job done | After a plumbing job is dispatched, the owner and the tenant both get the update. "Job done" closes the ticket |
| Suresh Electrician | Quote (Kanglish), Can't come | The same flow for electrical jobs |

Timings measured on SIE Serverless with warm models: voice note about 8 s (Whisper about 6.5 s), receipt about 3 s,
text about 1.5 s.

## Voice notes

The microphone button next to Send records a voice note in the browser for **any** profile (tenant, owner,
plumber or electrician). When you stop, the recording is converted to 16 kHz mono WAV in the browser, sent, and
transcribed by SIE Whisper. The transcript is then handled exactly like typed text: an owner can say "who has paid
rent?", a plumber can say "kal aaunga, 500 lagega", and a tenant can describe a leak. If the audio cannot be
understood, the reply asks the person to try again or type. You can also attach an existing `.wav`, `.mp3`,
`.ogg` or `.m4a` file. Recording needs microphone permission, and browsers only allow it on `http://localhost` or
HTTPS.

## Reply language follows the writer

Every reply mirrors how the person wrote, for tenants, the owner, the plumber and the electrician alike:

| They write | Reply |
|---|---|
| English | English |
| Hindi in Latin letters (Hinglish), e.g. "tap leak ho raha hai" | Hinglish, Latin letters |
| Hindi in Devanagari, e.g. "किराया कितना बाकी है?" | Hindi, Devanagari |
| Kannada in Latin letters (Kanglish), e.g. "neeru illa, motor on madi" | Kanglish, Latin letters |
| Kannada script, e.g. "ನೀರು ಇಲ್ಲ" | Kannada script |

Detection is deterministic: native script first, then lists of romanised words that only make sense in Hindi or in
Kannada. Messages with too little text to tell (for example "C-102" or "ok") keep the person's last language. For
voice notes, the language of the transcript decides. Documents with no text use the last language too. That last
language is stored per profile, and it is used for messages we send later without a new message to mirror:
approval confirmations, dispatch notices to vendors, and vendor updates to tenants. Owner decision cards stay in
English, because they are structured data with buttons.

Other flows you can try by typing:

* Rajesh: `washroom tap leakage agatha ide, hage nanu 15000 rent hakidini`. One message creates two tickets, a plumbing request and a ₹15,000 rent claim. The tenant gets one numbered reply covering both, and the owner gets two cards, each with its own buttons.
* Any tenant or the owner: `motor chalu karo`, `turn on motor`, `paani nahi hai`, `water tank empty`. Change power and tank levels in the **Water / IoT** tab to see each safety rule.
* Rajesh: `rent paid`. The owner is told and nobody asks for proof. If the owner taps **Not Received**, the tenant is asked for the UTR.
* Priya: `Rent salary aane ke baad next week de dungi`. This is recorded as a promise to pay, and the owner gets **Send Reminder**.
* Priya: `I will vacate the flat on 15 March 2027`. The app runs the 30-day notice check and calculates refund = deposit − arrears (₹72,000 − ₹24,000 = ₹48,000).
* Any tenant: `hi`, `thanks`, `how much rent is pending?`. These are answered automatically and the owner is **not** disturbed.
* Any tenant: `Is visitor parking allowed this weekend?`. The SIE classifier routes it to OTHER_INFO, the SIE Qwen3.5 model drafts a reply in the tenant's language, and the owner gets **Send Drafted Reply**.
* Plumber or electrician after a dispatch: `Kal 11 baje aaunga, 800 lagega`, `can't come`, or `done`. The owner and the tenant both get the update. "done" closes the ticket as RESOLVED.
* Owner: `who has paid rent?` or `open tickets`.
* Use **+ Add Tenant** on the right panel. The new tenant appears in the left sidebar right away and can message.

## How a message flows

```
tenant message ──► STT (voice) / OCR (image, PDF)          SIE  whisper-large-v3-turbo / GLM-OCR / docling
                ──► entity extraction                       SIE  gliner2-large-v1  (person, flat_number, amount, date, utr_id, issue_type)
                ──► category routing
                      keyword workflow matched?  yes ─► done (classifier skipped, saves a call)
                                                 no  ─► SIE gliclass-instruct-large zero-shot classifier
                ──► flat resolution                         SIE  Qwen3-Reranker-4B over all tenant profiles
                      + registered phone / explicit flat number rules ─► confidence 0.00–1.00
                ──► rules_engine.py
                      confidence < 0.75        ─► NEEDS_CLARIFICATION, ask "Which flat number is this for?"
                      RENT_PAYMENT             ─► amount vs due, short payment, duplicate UTR ─► owner [Verify & Mark Paid]
                      MAINTENANCE              ─► arrears > ₹10,000 and not an emergency ─► HELD_BY_RULE ─► owner [Override & Dispatch]
                                                  otherwise ─► owner [Approve & Dispatch Vendor]
                      VACATE_NOTICE            ─► 30-day notice check, refund = deposit − arrears ─► owner [Acknowledge & Review Settlement]
                      OTHER_INFO               ─► simple questions answered directly, others drafted ─► owner [Send Drafted Reply]
                      WATER_MOTOR              ─► checked before flat matching: power, sump > 25%, overhead < 75% ─► run or refuse
                      several intents          ─► one ticket per intent, one combined tenant reply, one owner card each
                ──► outgoing guardrail on every tenant reply
                      deterministic: every ₹ amount must be grounded in the ledger, no waivers or discounts,
                      no "payment verified" before the owner approves, polite tone
                      SIE Qwen3Guard-Gen-4B safety verdict (only "Unsafe" blocks; "Controversial" is logged)
                      if blocked ─► safe fallback text, guardrail_status = BLOCKED
```

Every step is written to `tickets.sie_trace_json` with the model, mode (`live`, `mock`, `fallback`, `skipped` or
`error`), latency, input summary, raw output and any error. The **Live SIE Trace** tab renders it. If any SIE call
fails, the error is recorded and a deterministic parser takes over, so a model outage never causes an HTTP 500.

The pipeline commits the incoming message first and only then calls SIE. Slow model calls therefore never hold a
SQLite write lock.

### Paid vs. remaining amounts

When a message has more than one amount, `rules_engine.split_amounts` labels each one by the payment verb or
balance word in the same clause. It does not guess from position or size.

* Payment verbs: paid, sent, transferred, bheja, bhej diya, hakidini, katidhini, kattidini, ಕಟ್ಟಿದ್ದೇನೆ, भेज दिया, and others.
* Balance words: baki, baaki, remaining, pending, balance, due, ಬಾಕಿ, बाकी, and others.

A clause ends at punctuation or a conjunction (and, aur, hage, but). Commas inside numbers such as "9,000" do not
end a clause. Both word orders work: "paid 15000" and "15000 katidhini". An amount labelled as a balance is never
used as the amount paid. If the only amount in a message is a balance ("9000 baki ide"), the claim is recorded with
no paid amount.

### Multi-intent messages

`rules_engine.keyword_routes` returns every intent in a message. A maintenance message that also has a rent word or
payment verb plus an amount gets a second RENT_PAYMENT intent. A rent message with a repair keyword in the typed or
spoken text gets a second MAINTENANCE intent. OCR text is never searched for a second intent, so words like
"Current Account" on a bank receipt cannot create a fake electrical ticket. Each intent becomes its own ticket with
its own rules. The tickets are cross-linked through `related_ticket_ids`.

### Simulated IoT water system

The `iot_state` table is a single row: `electricity_on`, `sump_level`, `overhead_level` (each 0, 25, 50, 75 or 100)
and `motor_on`. Changes are logged in `iot_events`. A motor request from a registered tenant or the owner is
checked against these rules in order. Unknown numbers are refused.

1. Power off: the motor does not start, and the reply says power is off.
2. Sump at 25% or less: blocked for dry-run protection, and the owner gets an alert.
3. Overhead tank at 75% or more: the motor does not start, and the reply says the tank already has enough water.
4. Otherwise: the motor runs, the overhead tank fills to 100%, the sump drops by 25% (to a minimum of 0), the motor switches off automatically, and the owner gets an FYI.

Each request creates a `WATER_MOTOR` ticket with the before and after state and the rule checks, which you can see
in the SIE Trace tab. These tickets have no override buttons. The **Water / IoT** tab shows both tanks, power and
motor status, buttons to toggle electricity and to drain or fill each tank in 25% steps, and recent events.

On startup, an `estate.db` created before this feature is migrated automatically: the tickets table is rebuilt so
it accepts the `WATER_MOTOR` category. A backup is saved first as `estate.db.bak`.

## Workflow vs. Agent

Estate Manager uses a fixed workflow wherever the answer can be checked, and gives a model room only where the
input is open-ended.

**Deterministic workflow (predictable, cheap):**

* **Receipts:** OCR, then NER, then regex sanitizing (`₹22,000` becomes `22000`, and non-numeric spans never reach `int()`), then a comparison with the amount due from the ledger. There is no model judgement about money.
* **Routing:** a multilingual keyword table (English, Hinglish, Devanagari, Kannada) handles most messages: rent, UPI and UTR terms, leaks, power, vacating, greetings. When it matches, the zero-shot classifier is **skipped** and the trace shows `skipped` with the reason, which saves an inference call on most messages.
* **Rules:** confidence threshold, arrears hold, 30-day notice, refund maths, duplicate UTR detection and short-payment detection are all plain Python in `rules_engine.py`.
* **Replies:** templates in 4 languages, so amounts and promises are exactly what the rules decided.

**Agentic handling (for unstructured input):**

* **Vernacular voice notes** are transcribed by SIE Whisper.
* **Messy references** such as "Sharma ji's B-wing 3rd floor" are scored against every tenant profile (flat, name, aliases, phone) by the SIE reranker. If the top two scores are within 0.2 of each other, confidence is capped at 0.6, so ambiguous matches go to clarification and are never guessed.
* **Unmatched messages** go to the SIE zero-shot classifier.
* **Open questions** get a reply drafted by an SIE chat model (Qwen3.5-4B) in the tenant's language. The draft is never sent automatically. It passes the guardrail and then waits for the owner's tap.
* **Optional:** with `LLM_API_KEY` (OpenAI or Gemini), template replies are polished. If the polished text fails the guardrail, the original template is sent instead.

## What Already Exists

| | MyGate / NoBrokerHood | Estate Manager |
|---|---|---|
| Target user | Gated societies and RWAs with a committee, guards and a society app | An independent owner with a few flats and no society office |
| Channel | Tenants must install and log into a separate app | WhatsApp, which tenants already use, with one central number |
| Rent proof | Structured payment through the app's own gateway | Accepts whatever tenants actually send: a UPI screenshot with no text, a PDF, or "rent paid" |
| Language | Mostly English UI | Hindi, Hinglish, Kannada and English, text and voice |
| Identifying the flat | The user is logged in, so the flat is known | Infers the flat from messy references ("Sharma ji's B-wing") with an explicit confidence score, and asks when unsure |
| Rules | Society bylaws enforced by people | Arrears hold, notice period and settlement maths enforced by code, with an owner override |
| Vendors | Society helpdesk or the platform's marketplace | The owner's own plumber and electrician, contacted over WhatsApp; their replies (ETA, quote, can't come, done) reach both the owner and the tenant |
| Explainability | None exposed | A per-ticket trace of every model call, score and rule |

Estate Manager does not replace society platforms. It covers the much larger group of individual landlords in India
who manage tenants over WhatsApp and a notebook.

## Project structure

```
main.py             FastAPI app, routes, message pipeline, owner actions, static serving
database.py         SQLite schema (profiles, tickets, messages), connection helper, seed data
sie_service.py      sie-sdk calls: STT, OCR, NER, zero-shot classify, rerank, guard, chat, plus fallbacks
rules_engine.py     keyword routing, confidence, arrears/notice/refund rules, 4-language templates, guardrail checks
generate_assets.py  creates sample_assets/ with Pillow (UPI receipt, blurry receipt, leak photo, AC photo) and a voice note
static/             index.html, style.css, app.js (vanilla, no build)
uploads/            runtime uploads, served at /uploads
sample_assets/      demo files, served at /sample_assets
```

The voice note is generated with Windows' built-in speech synthesizer (an English voice reading Hinglish text). On
other systems a placeholder tone is written instead; replace it with your own recording if needed.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | WhatsApp UI |
| GET | `/api/status` | SIE mode (LIVE or MOCK), model names, and demo presets per profile |
| GET | `/api/profiles` | All profiles with their last message |
| POST | `/api/profiles` | Add a tenant (JSON). The phone is normalized to `+91…` and the flat to `A-101` |
| GET | `/api/messages?phone=…&after_id=…` | Chat thread. Owner messages include the available `actions` |
| POST | `/api/messages` | multipart: `phone`, optional `text`, optional `file`, optional `preset_id` |
| POST | `/api/reset` | Wipe all demo data and start fresh |
| POST | `/api/tickets/{id}/action` | `{"action": "APPROVE" \| "OVERRIDE_HOLD" \| "REJECT" \| "ACKNOWLEDGE" \| "REMIND"}` |
| GET | `/api/tickets/latest-trace` | Recent tickets with `extracted_json` and `sie_trace_json` |
| GET | `/api/ledger` | Tenants and rent totals |
| GET | `/api/iot/state` | Water system state and recent events |
| POST | `/api/iot/state` | `{"electricity_on": bool, "sump_level": 0-100, "overhead_level": 0-100}`, any subset, in steps of 25 |

Actions are checked against the ticket's current state. Approving the same ticket twice returns 409, and the
ledger is never updated twice.

## SIE models used

| Purpose | Model | SDK call |
|---|---|---|
| Speech-to-text | `openai/whisper-large-v3-turbo` | `client.extract(model, {"audio": path})` |
| Image OCR | `zai-org/GLM-OCR` (retries with `docling:ocr` if empty) | `client.extract(model, {"images": [path]})` |
| PDF parsing | `docling` | `client.extract(model, {"document": path})` |
| Entity extraction | `fastino/gliner2-large-v1` | `client.extract(model, {"text": …}, labels=[…])` |
| Zero-shot category | `knowledgator/gliclass-instruct-large-v1.0` | `client.extract(model, {"text": …}, labels=[…])` |
| Flat matching | `Qwen/Qwen3-Reranker-4B` | `client.score(model, query, items)` |
| Reply safety | `Qwen/Qwen3Guard-Gen-4B` | `client.chat_completions(model, messages)` |
| Drafting replies | `Qwen/Qwen3.5-4B` | `client.chat_completions(model, messages)` |

Each model can be changed in `.env`.
