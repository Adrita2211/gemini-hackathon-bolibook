# BoliBook

**Every mandi bid, spoken once, settled right.**

A voice assistant for grain-market commission agents. The clerk (munim) speaks each auction sale in Punjabi,
Hindi or English. BoliBook checks it, gets the owner's (arhtiya's) approval when needed, writes the sale slip
and ledger, and asks the farmer to confirm.

Built for **Build with Google Gemini**, Challenge 4 (Open Innovation).

> **Prototype.** All buyers, farmers, lots, prices, rules and documents are mock demo data.

**Live app:** https://bolibook-205663450722.asia-south1.run.app (sign-in required; only listed accounts)

## Two agents, one ledger

| | Voice agent | Owner agent |
|---|---|---|
| Used by | Munim, and the owner's web page | Arhtiya, in Gemini Enterprise |
| Built with | ADK and Gemini Live | ADK and Gemini |
| Runs on | Cloud Run | Agent Runtime |
| Can change data | Yes, with checks and confirmation | No, read-only |

Both use the same **Firestore** ledger and take rule numbers from a **Gemini Enterprise data store**.

## What is in this repository

| Folder | Contents | Details |
|---|---|---|
| [bolibook-app](bolibook-app) | Voice app: server, web pages, tests | [README](bolibook-app/README.md) |
| [bolibook-arhtiya](bolibook-arhtiya) | Owner agent registered in Gemini Enterprise | [README](bolibook-arhtiya/README.md), [deploy notes](bolibook-arhtiya/DEPLOY_BOLIBOOK.md) |
| [bolibook-docs](bolibook-docs) | Rule settings and written rules for the data stores | `build_rules.py` |

Keep the three folders side by side: the app's tests read from `bolibook-docs`.

## Start here
- **See it:** [demo script](bolibook-app/DEMO_SCRIPT.md)
- **Understand it:** [features, architecture and limitations](bolibook-app/README.md)
- **Run it:** [run locally](bolibook-app/README.md#run-locally-windows)

## Tests
```powershell
cd bolibook-app
```
```powershell
.venv\Scripts\python.exe -m pytest -q tests
```
The owner agent's tests are run with `pytest tests/unit` inside `bolibook-arhtiya`.

## Main limitations
Number accuracy in noisy conditions has not been measured; responses took about 2 to 3 seconds in tests; the
farmer messages are a mock inbox; one commission firm only.

## Secrets
Settings live in `.env` files, which must never be committed. Use `.env.example` as the template.
