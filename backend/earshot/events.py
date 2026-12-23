"""Transactional outbox and Pub/Sub publishing.

The event row commits with the conversation, so a crash between the two cannot lose work.
A row is marked published only after Pub/Sub confirms it; a crash in between publishes it
again, which the worker tolerates because complete_analysis() is idempotent.
"""
import json
import logging
from functools import lru_cache

from google.cloud import pubsub_v1

from . import db
from .config import settings
from .logs import event

log = logging.getLogger("outbox")


@lru_cache(maxsize=1)
def _publisher() -> pubsub_v1.PublisherClient:
    return pubsub_v1.PublisherClient()  # honours PUBSUB_EMULATOR_HOST


def publish(payloads: list[dict]) -> None:
    client = _publisher()
    topic = client.topic_path(settings.project, settings.topic)
    futures = [client.publish(topic, json.dumps(p).encode(), tenant_id=p["tenant_id"]) for p in payloads]
    for f in futures:
        f.result(timeout=20)


def enqueue(conn, tenant_id: str, conversation_id: str) -> None:
    conn.execute("INSERT INTO outbox (payload) VALUES (%s)",
                 (json.dumps({"tenant_id": str(tenant_id), "conversation_id": str(conversation_id)}),))


def flush(limit: int = 500) -> int:
    """Publishes pending events. SKIP LOCKED lets several instances flush without overlap."""
    with db.system_tx() as conn:
        rows = conn.execute("SELECT id, payload FROM outbox WHERE published_at IS NULL "
                            "ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED", (limit,)).fetchall()
        if not rows:
            return 0
        publish([r["payload"] for r in rows])
        conn.execute("UPDATE outbox SET published_at = now() WHERE id = ANY(%s)", ([r["id"] for r in rows],))
    event(log, "outbox flushed", published=len(rows))
    return len(rows)


def flush_best_effort() -> None:
    """Called after a request commits. Cloud Scheduler retries whatever fails here."""
    try:
        flush()
    except Exception:
        log.exception("outbox flush failed; the scheduler will retry it")
