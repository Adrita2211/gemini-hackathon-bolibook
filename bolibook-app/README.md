# BoliBook

**Every mandi bid, spoken once, settled right.**

A voice assistant for grain-market (mandi) commission agents. The clerk (munim) speaks each auction sale in
Punjabi, Hindi or English; BoliBook checks it, gets the owner's (arhtiya's) approval when needed, writes the
sale slip and ledger, and asks the farmer to confirm.

Built for **Build with Google Gemini**, Challenge 4 (Open Innovation).

> **Prototype.** All buyers, farmers, lots, prices, rules and documents are mock demo data.

- Live app: https://bolibook-205663450722.asia-south1.run.app (sign-in required; only listed accounts)
- Demo walkthrough: [DEMO_SCRIPT.md](DEMO_SCRIPT.md)

## How it works

```
 Munim (voice)                                              Arhtiya (owner)
      |                                                 chat |        | web page
      v                                                      v        v
 Voice app on Cloud Run                         Gemini Enterprise   Owner page: approvals, disputes,
 ADK agent + Gemini Live (gemini-3.8-live)      "BoliBook Arhtiya"  rules, questions (type or speak)
      |                                         ADK agent on Agent Runtime (read-only)
      |                                                      |
      +--------------> Firestore (one ledger) <--------------+
      |
      +--------------> Gemini Enterprise data stores
                         bolibook-values : rule numbers (both apps calculate with them)
                         bolibook-rules  : written rules (Gemini Enterprise chat cites them)
```

**Two ADK agents, one ledger.** The voice agent records sales. The owner agent only reads.

## Features

| Area | What it does |
|---|---|
| Voice sale | Push-to-talk, number words such as "saade untaalis sau", read-back, spoken correction, confirmation |
| Checks | Duplicate lot, missing field, unregistered buyer, quantity above or well below declared, unusual rate, below MSP |
| Credit | Credit limit and overdue days checked before booking |
| Approval | Owner approves, approves with an advance, or rejects |
| Booking | Sale slip with commission, market fee and labour; buyer and farmer ledger |
| Farmer confirmation | Farmer replies *haan* or *galat* (mock WhatsApp inbox) |
| Disputes | Owner keeps, corrects or reverses a disputed sale; the farmer is told |
| Questions | By voice or text: dues, overdue buyers, today's commission, recent sales |
| Rules | Owner changes commission, fees, labour, advance % and overdue limit from the owner page |
| Sign-in | Google sign-in (Firebase) with owner and clerk roles |

### Safety rules enforced in code, not left to the model
- A sale cannot be booked unless the checks passed, any required approval was given, and the clerk confirmed.
- A buyer is matched only on the distinctive part of the name, and only if it points to one buyer.
- Rule values from the data store are range-checked; if they cannot be read, the last good values stay.
- A sale keeps the percentages it was booked with, even if rules change later.
- The owner page's voice and the owner agent cannot book or change sales.

### Roles
| | Owner | Clerk |
|---|---|---|
| Record sales by voice | Yes | Yes |
| Today's sales list | Yes | Yes |
| Farmer inbox | Yes (Google sign-in can also reply) | No |
| Ask about recent sales | Yes | Yes |
| Ask about credit, overdue, totals | Yes | No |
| Owner page: approvals, disputes, rules | Yes | No |

## Google Cloud services used
Gemini Live API and Gemini (Vertex AI), Agent Development Kit, Agent Runtime, Gemini Enterprise (app and data
stores), Cloud Run, Firestore, Firebase Authentication, Cloud Storage, Cloud Build.

## Repository layout
The two folders sit side by side.

```
bolibook-app/            voice app (this folder)
  backend/
    main.py              web server, APIs, /ws voice connection
    agent.py             voice instructions, tool declarations, direct Live API engine
    adk_bridge.py        the same agent on ADK (VOICE_ENGINE=adk)
    tools.py             sale tools, checks and pricing
    disputes.py          farmer replies and dispute settlement
    queries.py           read-only questions
    explain.py           turns rule results into plain sentences
    settings_source.py   reads and writes the rule numbers in the data store
    auth.py              sign-in and roles
    store.py persist.py  working data and Firestore mirroring
    owner_agent.py       sends typed owner questions to the deployed agent
    seed.py              mock data and default rules
  frontend/              munim, owner and farmer pages
  tests/
bolibook-arhtiya/        owner agent (created with agents-cli)
  app/agent.py           agent definition
  app/mandi_tools.py     its read-only tools
```

## Run locally (Windows)
Needs Python 3.11 and the Google Cloud CLI.

```powershell
cd bolibook-app
```
```powershell
python -m venv .venv
```
```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
```
```powershell
gcloud auth application-default login
```
```powershell
copy .env.example .env
```
```powershell
.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
```

Open http://localhost:8000 (use `localhost`, not `127.0.0.1`, for Google sign-in).

**Do not run a local server and the live app at the same time** with `DATA_BACKEND=firestore`: both write the
same database from their own copy.

## Settings (`.env`) — never commit this file
| Name | Meaning |
|---|---|
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | Project and Vertex AI region |
| `LIVE_MODEL`, `LIVE_VOICE` | Voice model and voice |
| `VOICE_ENGINE` | `direct` (default) or `adk` |
| `DATA_BACKEND` | `memory` (default) or `firestore` |
| `RULES_DATA_STORE` | ID of the rule-values data store; empty uses the defaults in `seed.py` |
| `FIREBASE_API_KEY`, `OWNER_EMAILS`, `CLERK_EMAILS` | Google sign-in and roles |
| `SESSION_SECRET` | Long random text that signs the login cookie |
| `APP_PASSCODE` | Simple fallback sign-in, used only without Firebase |
| `GEMINI_API_KEY` | Optional AI Studio key instead of Vertex AI |

The owner agent reads `BOLIBOOK_DATA`, `BOLIBOOK_PROJECT` and `BOLIBOOK_RULES_STORE` from its own `.env`.

## Tests
```powershell
.venv\Scripts\python.exe -m pytest -q tests
```
They cover the tools, checks, approvals, disputes, roles, sign-in, rules and Firestore mirroring (with
stand-ins for Google services). The owner agent has its own tests: `pytest tests/unit` in `bolibook-arhtiya`.

## Deploy
**Voice app (Cloud Run).** Put the settings in a temporary YAML file, then:

```powershell
gcloud run deploy bolibook --source . --region asia-south1 --service-account bolibook-voice@PROJECT.iam.gserviceaccount.com --allow-unauthenticated --max-instances 1 --timeout 3600 --memory 1Gi --env-vars-file env.yaml
```

Delete the YAML file afterwards. Keep one instance: the working copy of the ledger lives in memory.
Add the service URL to Firebase **Authentication > Settings > Authorized domains**.

Service account roles: Vertex AI User, Cloud Datastore User, Discovery Engine Viewer, and a custom role with
`discoveryengine.documents.get` and `discoveryengine.documents.update`.

**Owner agent (Agent Runtime and Gemini Enterprise).** In `bolibook-arhtiya`:

```powershell
agents-cli deploy --project PROJECT --region us-central1
```
```powershell
agents-cli publish gemini --list
```

Register it once with `agents-cli publish gemini`. Its agent identity needs Datastore Viewer and Discovery
Engine Viewer.

## Changing rules
- **Normal way:** owner page > Rules > Save. The apps use the new values within seconds.
- The first rules record is created once in the Gemini Enterprise data store. **Do not re-import it afterwards:**
  it would overwrite values saved by the owner.
- The written documents in the `bolibook-rules` store do not change on Save; they need regenerating and re-importing.

## Known limitations
- **Number accuracy is not measured yet.** With computer-generated speech, a quantity was once missed and the
  model guessed. Short quantities must now be said again, but a wrong value close to the declared one would
  pass, so the clerk must listen to the read-back.
- Response time was about 2 to 3 seconds in our tests.
- The farmer inbox is a mock; no real WhatsApp or SMS is sent. The voice note uses the browser's own voice.
- One commission firm only. No BigQuery analytics, Pub/Sub or Secret Manager.
- Buyer-name matching reads English letters; the agents are instructed to pass names that way.
- On-screen rule sentences are in English; the voice reply follows the user's language.
- Settings, including the session secret, are Cloud Run environment variables.

## Path to production
This is a working prototype, not a production system. What stands between it and a live mandi, in order:
1. **Firestore as the single source of truth.** Today one Cloud Run instance holds the working copy in memory
   and mirrors it to Firestore. Move every read and write to Firestore transactions so the app can run on
   several instances and survive a restart in the middle of a sale.
2. **Secret Manager.** The session secret, reviewer passcodes and keys are Cloud Run environment variables.
   Mount them from Secret Manager and rotate them.
3. **Monitoring and alerts.** Add structured logs, error reporting, uptime checks, alerts on failed saves and
   voice-session errors, and a billing budget alert.
4. **Confirm on screen.** A spoken "yes" is reported by the model. For real money, booking should also need a
   tap on the clerk's screen, and the read-back should be checked against the entry, not only spoken.
5. **Measured number accuracy.** Record real yard audio, replay it, and report how often rate and quantity
   are heard correctly. Set an accuracy bar before any rollout.
6. **Real farmer messages.** Replace the mock inbox with WhatsApp or SMS delivery and delivery status.
7. **Limits and privacy.** Rate limits and session caps (to bound cost), a data-retention and consent policy for
   voice and ledgers, and separate data per commission firm.
8. **Automated releases.** Deploy from CI with a staged rollout and a tested rollback.

## Next steps
Measured accuracy in noisy yards, phone-OTP sign-in, real WhatsApp messages, separate data per firm,
Secret Manager, analytics in BigQuery.

## Costs and clean-up
Uses Vertex AI, Agent Runtime, Cloud Run, Firestore and data stores on the project's billing account. Set a
budget alert, and after the event delete the Cloud Run service, the Agent Runtime deployment and the data
stores if they are no longer needed.
