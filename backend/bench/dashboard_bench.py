"""Dashboard latency: aggregating raw rows vs. the rollup tables, on the same data and indexes.

    ADMIN_DATABASE_URL=... python backend/bench/dashboard_bench.py [conversations]

Loads one tenant with a year of conversations, checks that both versions return the same
numbers, then times them through the application role with row-level security on.
"""
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
ADMIN = os.environ["ADMIN_DATABASE_URL"]
os.environ["DATABASE_URL"] = ADMIN.replace("postgres:postgres@", "earshot_app:earshot@")
os.environ.setdefault("JWT_SECRET", "x" * 32)
os.environ["ALLOW_UNSIGNED_PUSH"] = "1"

import psycopg  # noqa: E402
from earshot import db  # noqa: E402
from earshot.api import _WINDOW, DASHBOARD_SQL  # noqa: E402

RAW_WINDOW = "c.started_at >= current_date - (%(days)s - 1) AND c.started_at < current_date + 1"
RAW = {
    "totals": f"""SELECT count(*)::int AS conversations, avg(a.sentiment)::float AS sentiment,
                         avg(a.quality_score)::float AS quality,
                         (count(*) FILTER (WHERE a.churn_risk = 'high'))::int AS high_churn
                    FROM conversations c JOIN analyses a ON a.conversation_id = c.id WHERE {RAW_WINDOW}""",
    "trend": f"""SELECT d::date AS day, coalesce(s.n, 0)::int AS conversations, s.sentiment
                   FROM generate_series(current_date - (%(days)s - 1), current_date, '1 day') d
                   LEFT JOIN (SELECT c.started_at::date AS day, count(*) AS n, avg(a.sentiment)::float AS sentiment
                                FROM conversations c JOIN analyses a ON a.conversation_id = c.id
                               WHERE {RAW_WINDOW} GROUP BY 1) s ON s.day = d::date ORDER BY d""",
    "leaderboard": f"""SELECT rank() OVER (ORDER BY avg(a.quality_score) DESC)::int AS rank, c.agent,
                              count(*)::int AS conversations, avg(a.quality_score)::float AS quality,
                              avg(a.sentiment)::float AS sentiment
                         FROM conversations c JOIN analyses a ON a.conversation_id = c.id
                        WHERE {RAW_WINDOW} GROUP BY c.agent ORDER BY rank, agent LIMIT 20""",
    "signals": f"""SELECT kind, label, mentions FROM (
                     SELECT s.kind, s.label, count(*)::int AS mentions,
                            row_number() OVER (PARTITION BY s.kind ORDER BY count(*) DESC, s.label) AS n
                       FROM signals s JOIN conversations c ON c.id = s.conversation_id
                      WHERE {RAW_WINDOW} GROUP BY s.kind, s.label) ranked WHERE n <= 5 ORDER BY kind, n""",
}
ROLLUP = {k: v.format(window=_WINDOW) for k, v in DASHBOARD_SQL.items()}


def load(n: int) -> str:
    with psycopg.connect(ADMIN, autocommit=True) as c:
        assert c.info.dbname.endswith("_test"), "refusing to reset a database that is not a test database"
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        c.execute((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
        c.execute("ALTER ROLE earshot_app PASSWORD 'earshot'; SET TIME ZONE 'UTC'; SELECT setseed(0.42)")
        tid = c.execute("INSERT INTO tenants (slug, name) VALUES ('bench', 'Bench') RETURNING id").fetchone()[0]
        c.execute("""INSERT INTO conversations (tenant_id, source, external_id, agent, customer, channel, started_at,
                                                duration_s, transcript_uri, status)
                     SELECT %s, 'bench', i::text, 'Agent ' || (random() * 39)::int,
                            'Customer ' || (random() * 999)::int,
                            (ARRAY['call', 'chat', 'email'])[1 + (random() * 2)::int],
                            now() - random() * interval '365 days', (random() * 1500)::int, 'gs://bench/' || i, 'done'
                       FROM generate_series(1, %s) i""", (tid, n))
        c.execute("""INSERT INTO analyses SELECT id, tenant_id, round((random() * 2 - 1)::numeric, 3), 'support',
                            (ARRAY['low', 'medium', 'high'])[1 + (random() * 2)::int], (random() * 100)::int,
                            'summary', 'action', 'bench' FROM conversations""")
        c.execute("""INSERT INTO signals (tenant_id, conversation_id, kind, label, quote)
                     SELECT c.tenant_id, c.id, (ARRAY['objection', 'churn', 'buying', 'competitor', 'pain_point',
                            'compliance'])[1 + (random() * 5)::int], 'label ' || (random() * 7)::int, 'quote'
                       FROM conversations c, generate_series(1, 2)""")
        c.execute("SELECT set_config('app.tenant_id', %s, false)", (str(tid),))
        c.execute("CALL rebuild_rollups()")
        c.execute("VACUUM ANALYZE")
        return str(tid)


def fetch(tenant: str, queries: dict, days: int):
    with db.tenant_tx(tenant) as conn:
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        return {k: conn.execute(q, {"days": days, "agent": None}).fetchall() for k, q in queries.items()}


def same(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) < 1e-9
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(map(same, a, b))
    return a == b


def timing(tenant: str, queries: dict, days: int, runs: int = 60) -> dict:
    for _ in range(5):
        fetch(tenant, queries, days)
    ms = []
    for _ in range(runs):
        start = time.perf_counter()
        fetch(tenant, queries, days)
        ms.append((time.perf_counter() - start) * 1000)
    return {"p50_ms": round(statistics.median(ms), 1), "p95_ms": round(statistics.quantiles(ms, n=20)[18], 1)}


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200_000
    tenant = load(n)
    report = {"conversations": n, "signals": 2 * n, "runs": 60, "cpus": os.cpu_count()}
    for days in (30, 90):
        assert same(fetch(tenant, RAW, days), fetch(tenant, ROLLUP, days)), "the two versions disagree"
        report[f"{days}_days"] = {"raw": timing(tenant, RAW, days), "rollup": timing(tenant, ROLLUP, days)}
    db.pool().close()
    print(json.dumps(report, indent=2))
