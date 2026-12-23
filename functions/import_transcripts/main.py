"""Cloud Function (2nd gen): a JSONL file dropped at gs://<bucket>/imports/<tenant id>/ is
validated line by line and sent to the worker in batches. Re-running a file is safe, because
the worker ignores external_ids it already has."""
import json
import os
import re

import functions_framework
import google.auth.transport.requests
import requests
from google.cloud import storage
from google.oauth2 import id_token

PATH = re.compile(r"^imports/([0-9a-f-]{36})/.+\.jsonl$")
REQUIRED = {"external_id", "agent", "customer", "channel", "started_at", "duration_s", "transcript"}
BATCH = 100


def parse(lines):
    """Splits lines into valid records and (line number, reason) rejects."""
    good, bad = [], []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            bad.append((number, "not valid JSON"))
            continue
        missing = REQUIRED - record.keys() if isinstance(record, dict) else REQUIRED
        if missing:
            bad.append((number, f"missing {', '.join(sorted(missing))}"))
        else:
            good.append({k: record[k] for k in REQUIRED})
    return good, bad


def _headers():
    audience = os.environ.get("WORKER_AUDIENCE")
    if not audience:
        return {}
    token = id_token.fetch_id_token(google.auth.transport.requests.Request(), audience)
    return {"Authorization": f"Bearer {token}"}


@functions_framework.cloud_event
def import_transcripts(event):
    match = PATH.match(event.data["name"])
    if not match:
        return  # some other object in the bucket
    blob = storage.Client().bucket(event.data["bucket"]).blob(event.data["name"])
    good, bad = parse(blob.download_as_text().splitlines())
    created = 0
    for i in range(0, len(good), BATCH):
        reply = requests.post(f"{os.environ['WORKER_URL']}/internal/import", headers=_headers(), timeout=120,
                              json={"tenant_id": match.group(1), "items": good[i:i + BATCH]})
        reply.raise_for_status()  # fails the function, and the event is retried
        created += reply.json()["created"]
    print(json.dumps({"severity": "WARNING" if bad else "INFO", "message": "import finished",
                      "object": event.data["name"], "created": created, "rejected": bad[:20],
                      "rejected_count": len(bad)}))
