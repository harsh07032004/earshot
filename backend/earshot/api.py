"""Public REST API (Cloud Run service 1)."""
import base64
import binascii
import os
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import auth, db, events, logs, ratelimit, storage
from .auth import User, current_user, require
from .ingest import ConversationIn, ingest

logs.configure()
app = FastAPI(title="Earshot API", version="1.0.0")
app.middleware("http")(logs.request_logging)
if origins := [o for o in os.getenv("CORS_ORIGINS", "").split(",") if o]:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
                       allow_headers=["authorization", "content-type"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                             "Strict-Transport-Security": "max-age=31536000"})
    return response


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)  # scrypt cost grows with input


@app.get("/healthz")
def healthz():
    with db.system_tx() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/v1/auth/login")
def login(body: Login, request: Request):
    # Cloud Run appends the real client address last; earlier entries are supplied by the client.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    client = forwarded or (request.client.host if request.client else "unknown")
    keys = {f"ip:{client}": 50, f"account:{client}:{body.email.strip().lower()}": 10}
    if ratelimit.blocked(keys):
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.", {"Retry-After": "900"})
    with db.system_tx() as conn:
        row = conn.execute("SELECT * FROM find_login(%s)", (body.email.strip(),)).fetchone()
    if not auth.verify_password(body.password, row["password_hash"] if row else None):
        ratelimit.record(keys)
        raise HTTPException(401, "Wrong email or password")
    return {"token": auth.issue_token(row), "name": row["full_name"], "role": row["role"],
            "tenant": row["tenant_name"]}


@app.post("/v1/conversations", status_code=202)
def create_conversation(body: ConversationIn, response: Response, tasks: BackgroundTasks,
                        user: User = Depends(require("admin", "manager"))):
    conversation_id, created = ingest(user.tenant_id, "api", body)
    if created:
        tasks.add_task(events.flush_best_effort)
    else:
        response.status_code = 200
    return {"id": conversation_id, "created": created}


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        started, _, row_id = base64.urlsafe_b64decode(cursor.encode()).decode().partition("|")
        return datetime.fromisoformat(started), UUID(row_id)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "Invalid cursor") from None


def _scope(user: User) -> str | None:
    """Agents see only their own conversations; managers and admins see the whole tenant."""
    return user.name if user.role == "agent" else None


@app.get("/v1/conversations")
def list_conversations(user: User = Depends(current_user), limit: int = Query(25, ge=1, le=100),
                       cursor: str | None = None, agent: str | None = None,
                       channel: Literal["call", "chat", "email"] | None = None,
                       churn_risk: Literal["low", "medium", "high"] | None = None):
    where, args = ["true"], []
    if agent := (_scope(user) or agent):
        where.append("c.agent = %s")
        args.append(agent)
    if channel:
        where.append("c.channel = %s")
        args.append(channel)
    if churn_risk:
        where.append("a.churn_risk = %s")
        args.append(churn_risk)
    if cursor:  # keyset pagination: page 1,000 costs the same as page 1
        where.append("(c.started_at, c.id) < (%s, %s)")
        args.extend(_decode_cursor(cursor))
    with db.tenant_tx(user.tenant_id) as conn:
        # `where` holds only the fixed strings above; every value is a bound parameter.
        rows = conn.execute(
            f"""SELECT c.id, c.agent, c.customer, c.channel, c.started_at, c.duration_s, c.status,
                       a.sentiment::float, a.intent, a.churn_risk, a.quality_score, a.summary
                  FROM conversations c LEFT JOIN analyses a ON a.conversation_id = c.id
                 WHERE {' AND '.join(where)}
                 ORDER BY c.started_at DESC, c.id DESC LIMIT %s""",  # nosec B608
            (*args, limit + 1)).fetchall()
    more, rows = len(rows) > limit, rows[:limit]
    last = rows[-1] if rows else None
    next_cursor = base64.urlsafe_b64encode(f"{last['started_at'].isoformat()}|{last['id']}".encode()).decode() \
        if more else None
    return {"items": rows, "next_cursor": next_cursor}


@app.get("/v1/conversations/{conversation_id}")
def get_conversation(conversation_id: UUID, user: User = Depends(current_user)):
    with db.tenant_tx(user.tenant_id) as conn:
        row = conn.execute(
            """SELECT c.*, a.sentiment::float, a.intent, a.churn_risk, a.quality_score, a.summary,
                      a.next_action, a.model
                 FROM conversations c LEFT JOIN analyses a ON a.conversation_id = c.id
                WHERE c.id = %s AND (%s::text IS NULL OR c.agent = %s)""",
            (conversation_id, _scope(user), _scope(user))).fetchone()
        if row is None:  # also the answer for another tenant's id: do not reveal that it exists
            raise HTTPException(404, "Conversation not found")
        signals = conn.execute("SELECT kind, label, quote FROM signals WHERE conversation_id = %s ORDER BY id",
                               (conversation_id,)).fetchall()
    uri = row.pop("transcript_uri")
    for private in ("tenant_id", "last_error", "attempts"):
        row.pop(private)
    return {**row, "signals": signals, "transcript": storage.get_transcript(uri)}


DASHBOARD_SQL = {
    "totals": """SELECT coalesce(sum(conversations), 0)::int AS conversations,
                        (sum(sentiment_sum) / nullif(sum(conversations), 0))::float AS sentiment,
                        (sum(quality_sum)::numeric / nullif(sum(conversations), 0))::float AS quality,
                        coalesce(sum(high_churn), 0)::int AS high_churn
                   FROM daily_stats WHERE {window}""",
    "trend": """SELECT d::date AS day, coalesce(sum(s.conversations), 0)::int AS conversations,
                       (sum(s.sentiment_sum) / nullif(sum(s.conversations), 0))::float AS sentiment
                  FROM generate_series(current_date - (%(days)s - 1), current_date, '1 day') AS d
                  LEFT JOIN (SELECT * FROM daily_stats WHERE {window}) s ON s.day = d::date
                 GROUP BY d ORDER BY d""",
    "leaderboard": """SELECT rank() OVER (ORDER BY sum(quality_sum)::numeric / sum(conversations) DESC)::int AS rank,
                             agent, sum(conversations)::int AS conversations,
                             (sum(quality_sum)::numeric / sum(conversations))::float AS quality,
                             (sum(sentiment_sum) / sum(conversations))::float AS sentiment
                        FROM daily_stats WHERE {window} GROUP BY agent ORDER BY rank, agent LIMIT 20""",
    "signals": """SELECT kind, label, mentions FROM (
                    SELECT kind, label, sum(mentions)::int AS mentions,
                           row_number() OVER (PARTITION BY kind ORDER BY sum(mentions) DESC, label) AS n
                      FROM daily_signals WHERE {window} GROUP BY kind, label) ranked
                   WHERE n <= 5 ORDER BY kind, n""",
}
_WINDOW = ("day > current_date - %(days)s AND day <= current_date "
           "AND (%(agent)s::text IS NULL OR agent = %(agent)s)")


@app.get("/v1/dashboard")
def dashboard(user: User = Depends(current_user), days: int = Query(30, ge=1, le=365)):
    args = {"days": days, "agent": _scope(user)}
    with db.tenant_tx(user.tenant_id) as conn:
        out = {name: conn.execute(sql.format(window=_WINDOW), args).fetchall()
               for name, sql in DASHBOARD_SQL.items()}
    return {**out, "totals": out["totals"][0], "days": days}
