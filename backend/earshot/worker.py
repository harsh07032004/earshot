"""Private worker (Cloud Run service 2): Pub/Sub push, bulk import, outbox flush."""
import base64
import binascii
import json
import logging

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from pydantic import BaseModel, Field, ValidationError

from . import analysis, db, events, logs, storage
from .config import settings
from .ingest import ConversationIn, ingest

logs.configure()
log = logging.getLogger("worker")
app = FastAPI(title="Earshot worker", docs_url=None, redoc_url=None, openapi_url=None)
app.middleware("http")(logs.request_logging)


def google_caller(authorization: str = Header("")) -> None:
    """Accepts only a Google-signed token for our audience, from one of our service accounts."""
    if not settings.push_audience:
        if settings.allow_unsigned_push == "1":
            return  # local development: emulators do not sign requests
        raise HTTPException(503, "PUSH_AUDIENCE is not configured")
    try:
        claims = id_token.verify_oauth2_token(authorization.removeprefix("Bearer "), google_requests.Request(),
                                              settings.push_audience)
    except Exception:
        raise HTTPException(401, "Invalid token") from None
    if not claims.get("email_verified") or claims.get("email") not in settings.push_accounts.split(","):
        raise HTTPException(403, "This service account may not call the worker")


class Event(BaseModel):
    tenant_id: str
    conversation_id: str


def process(e: Event) -> str:
    with db.tenant_tx(e.tenant_id) as conn:
        row = conn.execute("SELECT status, transcript_uri FROM conversations WHERE id = %s",
                           (e.conversation_id,)).fetchone()
    if row is None:
        return "unknown"      # a retry cannot fix this, so acknowledge it
    if row["status"] == "done":
        return "duplicate"
    # No database connection is held while the model runs.
    result, model = analysis.analyze(storage.get_transcript(row["transcript_uri"]))
    with db.tenant_tx(e.tenant_id) as conn:
        first = conn.execute(
            "SELECT complete_analysis(%s, %s::numeric, %s, %s, %s, %s, %s, %s, %s::jsonb) AS first",
            (e.conversation_id, result.sentiment, result.intent, result.churn_risk, result.quality_score,
             result.summary, result.next_action, model,
             json.dumps([s.model_dump() for s in result.signals]))).fetchone()["first"]
    return "analyzed" if first else "duplicate"


def record_failure(e: Event, error: Exception) -> bool:
    """Counts the attempt. True when the conversation has used them all up."""
    with db.tenant_tx(e.tenant_id) as conn:
        row = conn.execute(
            """UPDATE conversations SET attempts = attempts + 1, last_error = %s,
                      status = CASE WHEN attempts + 1 >= %s THEN 'failed' ELSE status END
                WHERE id = %s AND status <> 'done' RETURNING status""",
            (f"{type(error).__name__}: {error}"[:500], settings.max_attempts, e.conversation_id)).fetchone()
    return bool(row and row["status"] == "failed")


@app.post("/pubsub/push", dependencies=[Depends(google_caller)])
def push(envelope: dict):
    """2xx acknowledges the message; anything else makes Pub/Sub deliver it again with backoff."""
    try:
        e = Event.model_validate_json(base64.b64decode(envelope["message"]["data"]))
    except (KeyError, TypeError, binascii.Error, ValidationError):
        logs.event(log, "malformed message dropped", logging.ERROR)
        return Response(status_code=204)
    try:
        outcome = process(e)
    except Exception as error:
        gave_up = record_failure(e, error)
        logs.event(log, "analysis failed", logging.ERROR if gave_up else logging.WARNING,
                   conversation_id=e.conversation_id, gave_up=gave_up, error=str(error))
        return Response(status_code=204 if gave_up else 500)
    logs.event(log, "message handled", conversation_id=e.conversation_id, outcome=outcome)
    return Response(status_code=204)


class ImportBatch(BaseModel):
    tenant_id: str
    items: list[ConversationIn] = Field(min_length=1, max_length=200)


@app.post("/internal/import", dependencies=[Depends(google_caller)])
def import_batch(batch: ImportBatch):
    created = sum(ingest(batch.tenant_id, "bucket_import", item)[1] for item in batch.items)
    events.flush_best_effort()
    return {"created": created, "duplicates": len(batch.items) - created}


@app.post("/internal/outbox/flush", dependencies=[Depends(google_caller)])
def flush_outbox():
    """Cloud Scheduler calls this every minute to publish anything a crashed request left behind."""
    return {"published": events.flush()}


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
