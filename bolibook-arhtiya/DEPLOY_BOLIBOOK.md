# Deploy the arhtiya agent and register it in Gemini Enterprise

Run these in **Cloud Shell** (the >_ icon in the Google Cloud console, project `bolibook`).
Not yet run end to end: if a step errors, send the message.

## 0. Prerequisites (console, once)
- Billing linked to `bolibook` (done). APIs enabled: Vertex AI (done).
- A Gemini Enterprise app exists (Gemini Enterprise > Apps > Create app). Note its App ID.

## 1. Upload the project
In Cloud Shell: menu (three dots) > Upload > choose `bolibook-arhtiya.zip`. Then:
```bash
unzip -o bolibook-arhtiya.zip -d bolibook-arhtiya && cd bolibook-arhtiya
```

## 2. Install the tools
```bash
pip install --user agent-starter-pack uv
export PATH="$HOME/.local/bin:$PATH"
agents-cli install
```

## 3. Try it in Cloud Shell first (optional)
```bash
agents-cli run "Which buyers are overdue more than 30 days?"
```
Expected: 3 buyers, about 3.4 lakh (Mittal & Sons, Garg Traders, R.K. Foods).

## 4. Deploy to Agent Runtime
```bash
gcloud config set project bolibook
agents-cli deploy
```
This writes the deployed agent's resource name into `deployment_metadata.json`.

## 5. Register in Gemini Enterprise
```bash
agents-cli publish gemini --list
agents-cli publish gemini --gemini-app-id "<the engine resource name from --list>" \
  --display-name "BoliBook Arhtiya" \
  --description "Answers an arhtiya's questions about buyer credit, overdue payments, daily sales, commission, fee rules and MSP."
```
Then open the Gemini Enterprise app, find **BoliBook Arhtiya** under agents, and ask:
"Which buyers are overdue more than 30 days?"

## Notes
- Data is mock, bundled in `app/seed_data.py`. The agent does not yet see sales booked in the voice app;
  that needs both apps to read the same Firestore/BigQuery data.
- Cost: deployment and calls use your hackathon credit. Delete the Agent Runtime deployment when not demoing.
