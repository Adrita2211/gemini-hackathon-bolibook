"""Sends a typed question to the arhtiya agent deployed on Agent Runtime (the one in Gemini Enterprise)."""
import json
import os

DEFAULT_AGENT = "projects/205663450722/locations/us-central1/reasoningEngines/2304742672952197120"


def ask(question, user_id):
    """Blocking call: run it in a thread. Returns the agent's text answer."""
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    resource = os.getenv("ARHTIYA_AGENT", DEFAULT_AGENT).strip()
    location = resource.split("/")[3]
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    url = f"https://{location}-aiplatform.googleapis.com/v1/{resource}:streamQuery?alt=sse"
    body = {"class_method": "async_stream_query", "input": {"user_id": user_id, "message": question}}
    with AuthorizedSession(creds).post(url, json=body, stream=True, timeout=120) as r:
        if r.status_code != 200:
            raise RuntimeError(f"agent returned HTTP {r.status_code}: {r.text[:300]}")
        r.encoding = "utf-8"
        return parse(r.iter_lines(decode_unicode=True))


def parse(lines):
    """Pull the text out of the event stream (plain JSON lines or SSE 'data:' lines)."""
    answer = []
    for line in lines:
        line = (line or "").strip()
        if line.startswith("data:"):
            line = line[5:].strip()
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        if event.get("code") and event.get("message"):
            raise RuntimeError(event["message"][:300])
        for part in (event.get("content") or {}).get("parts") or []:
            if part.get("text") and not part.get("thought") and not event.get("partial"):
                answer.append(part["text"])
    return "".join(answer).strip()
