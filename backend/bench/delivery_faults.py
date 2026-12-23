"""End-to-end delivery test on Google's Pub/Sub emulator with a worker that keeps crashing.

Every conversation is published three times. The worker fails 15% of the time before doing any
work and 10% of the time after committing but before acknowledging (the case that double-counts
in a careless consumer). At the end, stored results are compared with a clean calculation.
"""
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
ADMIN = os.environ["ADMIN_DATABASE_URL"]
os.environ["DATABASE_URL"] = ADMIN.replace("postgres:postgres@", "earshot_app:earshot@")
os.environ.setdefault("JWT_SECRET", "x" * 32)
os.environ["ALLOW_UNSIGNED_PUSH"] = "1"
assert os.getenv("PUBSUB_EMULATOR_HOST") and os.getenv("STORAGE_EMULATOR_HOST"), "start the emulators first"

import psycopg  # noqa: E402
import uvicorn  # noqa: E402
from earshot import analysis, db, events, storage, worker  # noqa: E402
from earshot.config import settings  # noqa: E402
from earshot.ingest import ConversationIn, ingest  # noqa: E402
from earshot.sample_data import conversations  # noqa: E402
from google.cloud import pubsub_v1  # noqa: E402

N, COPIES, PORT = int(os.getenv("N", "500")), 3, 8081
tally = {"deliveries": 0, "crashed_before_work": 0, "crashed_after_commit": 0, "duplicates_ignored": 0}
lock, rng, real_process = threading.Lock(), random.Random(11), worker.process


def flaky(e):
    with lock:
        roll = rng.random()
        tally["deliveries"] += 1
        tally["crashed_before_work"] += roll < 0.15
    if roll < 0.15:
        raise RuntimeError("injected crash before work")
    outcome = real_process(e)
    with lock:
        tally["duplicates_ignored"] += outcome == "duplicate"
        tally["crashed_after_commit"] += roll > 0.90
    if roll > 0.90:
        raise RuntimeError("injected crash after commit, before ack")
    return outcome


def setup() -> str:
    with psycopg.connect(ADMIN, autocommit=True) as c:
        assert c.info.dbname.endswith("_test"), "refusing to reset a database that is not a test database"
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        c.execute((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
        c.execute("ALTER ROLE earshot_app PASSWORD 'earshot'")
        tid = str(c.execute("INSERT INTO tenants (slug, name) VALUES ('b', 'B') RETURNING id").fetchone()[0])
    if not storage._client().bucket(settings.bucket).exists():
        storage._client().create_bucket(settings.bucket)
    publisher, subscriber = pubsub_v1.PublisherClient(), pubsub_v1.SubscriberClient()
    topic = publisher.topic_path(settings.project, settings.topic)
    publisher.create_topic(name=topic)
    subscriber.create_subscription(request={
        "name": subscriber.subscription_path(settings.project, "analyze"), "topic": topic, "ack_deadline_seconds": 30,
        "push_config": {"push_endpoint": f"http://{os.getenv('PUSH_HOST', 'localhost')}:{PORT}/pubsub/push"}})
    return tid


def stored(tenant: str) -> dict:
    with db.tenant_tx(tenant) as conn:
        return conn.execute("""SELECT (SELECT count(*) FROM conversations WHERE status = 'done')::int AS done,
            (SELECT count(*) FROM analyses)::int AS analyses, (SELECT count(*) FROM signals)::int AS signals,
            (SELECT coalesce(sum(conversations), 0) FROM daily_stats)::int AS rollup_conversations,
            (SELECT coalesce(sum(quality_sum), 0) FROM daily_stats)::int AS rollup_quality,
            (SELECT coalesce(sum(mentions), 0) FROM daily_signals)::int AS rollup_signals""").fetchone()


if __name__ == "__main__":
    tenant = setup()
    worker.process = flaky
    server = uvicorn.Server(uvicorn.Config(worker.app, host="0.0.0.0", port=PORT, log_config=None))
    threading.Thread(target=server.run, daemon=True).start()

    items = [ConversationIn(**c) for c in conversations(N, 30)]
    clean = [analysis.analyze(i.transcript)[0] for i in items]
    start = time.perf_counter()
    with ThreadPoolExecutor(8) as ex:
        ids = [i for i, _ in ex.map(lambda item: ingest(tenant, "bench", item), items)]
    while events.flush():
        pass
    for _ in range(COPIES - 1):
        events.publish([{"tenant_id": tenant, "conversation_id": i} for i in ids])

    quiet_since, last = time.time(), -1
    while time.time() - quiet_since < 15 and time.perf_counter() - start < 240:  # until deliveries stop
        time.sleep(0.5)
        if tally["deliveries"] != last:
            last, quiet_since = tally["deliveries"], time.time()

    expected = {"done": N, "analyses": N, "signals": sum(len(a.signals) for a in clean), "rollup_conversations": N,
                "rollup_quality": sum(a.quality_score for a in clean),
                "rollup_signals": sum(len(a.signals) for a in clean)}
    actual = dict(stored(tenant))
    print(json.dumps({"conversations": N, "published": N * COPIES, **tally, "expected": expected, "stored": actual,
                      "exact_match": actual == expected}, indent=2))
    server.should_exit = True
    sys.exit(actual != expected)
