"""The single way a conversation enters Earshot, whatever its source."""
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from . import db, events, storage


class ConversationIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=200)
    agent: str = Field(min_length=1, max_length=120)
    customer: str = Field(min_length=1, max_length=200)
    channel: Literal["call", "chat", "email"]
    started_at: AwareDatetime
    duration_s: int = Field(ge=0, le=86_400)
    transcript: str = Field(min_length=1, max_length=200_000)


def ingest(tenant_id: str, source: str, item: ConversationIn) -> tuple[str, bool]:
    """Returns (conversation id, created). Sending the same external_id again is a no-op."""
    conversation_id = str(uuid.uuid4())
    # Upload first: a failed insert leaves an unused object, never a row without a transcript.
    uri = storage.put_transcript(tenant_id, conversation_id, item.transcript)
    with db.tenant_tx(tenant_id) as conn:
        row = conn.execute(
            """INSERT INTO conversations (id, tenant_id, source, external_id, agent, customer, channel,
                                          started_at, duration_s, transcript_uri)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (tenant_id, source, external_id) DO NOTHING RETURNING id""",
            (conversation_id, tenant_id, source, item.external_id, item.agent, item.customer,
             item.channel, _utc(item.started_at), item.duration_s, uri)).fetchone()
        if row is None:
            existing = conn.execute("SELECT id FROM conversations WHERE source = %s AND external_id = %s",
                                    (source, item.external_id)).fetchone()
            return str(existing["id"]), False
        events.enqueue(conn, tenant_id, conversation_id)
    return conversation_id, True


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)
