# BoliBook Arhtiya: the owner's agent

A read-only assistant for a grain-market commission agent (arhtiya), used inside **Gemini Enterprise**.
The owner asks about buyers, credit, sales and rules in English, Hindi or Punjabi.

Part of [BoliBook](../README.md). Sales are recorded by the separate [voice app](../bolibook-app/README.md);
both work on the same Firestore ledger.

> **Prototype.** All buyers, farmers, sales and rules are mock demo data.

## Example questions
- "Which buyers are overdue more than 30 days?"
- "How much does Garg Traders owe?"
- "What was today's commission?"
- "What was the last sale?"
- "गर्ग ट्रेडर्स का कितना पैसा बाकी है?"
- "What is our commission and market fee?"

## What it can do
| Tool | Answers |
|---|---|
| `get_overdue_buyers` | Buyers overdue by more than N days (the firm's limit if no number is given) |
| `get_buyer_credit` | One buyer's limit, outstanding, overdue amount and available credit |
| `get_todays_summary` | Today's lots, sales and commission (India time) |
| `get_recent_sales` | The latest sale slips |
| `get_fee_rules` | Commission, market fee, labour and approval limits |
| `get_msp` | Minimum support price and typical rate for a crop |

It **cannot** book, approve, correct or reverse anything. Asked to, it points to the BoliBook approval screen.

It only answers from its tools. If the ledger or rules cannot be read, it says so and does not substitute
demo figures. A buyer name is matched only if it points to exactly one registered buyer.

## How it fits
```
Owner --> Gemini Enterprise app --> this agent (Agent Runtime) --> Firestore (ledger, read-only)
                                                              \-> data store (rule values, read-only)
```
The voice app's owner page also sends typed questions to this same deployed agent.

Built with the Agent Development Kit (ADK), model `gemini-3.8-flash`, scaffolded with `agents-cli`.

## Layout
```
app/
  agent.py          agent definition and instructions
  mandi_tools.py    the six read-only tools
  seed_data.py      mock data used when no live ledger is configured
  fast_api_app.py   server wrapper from the scaffold
tests/
  unit/             tool tests (no cloud access needed)
  eval/             sample owner questions for evaluation
```

## Settings (`.env`, never commit)
| Name | Meaning |
|---|---|
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | Project and model location |
| `GOOGLE_GENAI_USE_ENTERPRISE` | `true` to call Gemini through Google Cloud |
| `BOLIBOOK_DATA` | `firestore` to read the live ledger; empty uses the mock data |
| `BOLIBOOK_PROJECT` | Project that holds Firestore and the data store |
| `BOLIBOOK_RULES_STORE` | ID of the rule-values data store; empty uses the bundled rules |

Without the live ledger, "today's summary" returns fixed demo figures and says so.

## Test
Needs Python 3.11 to 3.13 and `uv`.

```powershell
agents-cli install
```
```powershell
uv run pytest tests/unit
```

Try it locally with `agents-cli playground`. This calls Gemini, so sign in first with
`gcloud auth application-default login`.

## Deploy and register
```powershell
agents-cli deploy --project PROJECT --region us-central1
```
Register once in Gemini Enterprise:

```powershell
agents-cli publish gemini --list
```
```powershell
agents-cli publish gemini --gemini-app-id APP_RESOURCE_NAME --registration-type adk --display-name "BoliBook Arhtiya" --description "Answers an arhtiya's questions about buyer credit, overdue payments, sales and rules."
```

Later deploys update the registered agent; no need to register again.

### Access the agent needs
The agent runs with its own agent identity. Grant it, on the project:
- Cloud Datastore Viewer (read the ledger)
- Discovery Engine Viewer (read the rule values)

If the first deploy fails reading the permissions policy, enable the Cloud Resource Manager API.

**Note:** under agent identity, the standard Firestore library was rejected in our deployment. The tools
therefore read Firestore over its REST API with the certificate-aware session, which keeps token protection on.

## Limitations
- One commission firm; no per-owner data separation.
- Written rule documents are searched by the Gemini Enterprise general chat, not by this agent. This agent
  reads the rule **values**.
- It does not list farmer disputes.

## Scaffold files not used
`deployment/terraform`, `Dockerfile`, `GEMINI.md` and the integration tests come from the `agents-cli` scaffold. This project is deployed with `agents-cli deploy` (see above), not with Terraform.
