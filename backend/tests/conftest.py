"""Tests run against a real PostgreSQL. Cloud Storage is an emulator when
STORAGE_EMULATOR_HOST is set (CI) and an in-memory stand-in otherwise. Pub/Sub is captured here and
tested for real, against Google's emulator, in backend/bench/delivery_faults.py."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "backend", ROOT / "pipelines", ROOT / "functions" / "import_transcripts"):
    sys.path.insert(0, str(p))
ADMIN_URL = os.getenv("ADMIN_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/earshot_test")
os.environ["JWT_SECRET"] = "test-secret-that-is-longer-than-32-characters"
os.environ["ALLOW_UNSIGNED_PUSH"] = "1"
os.environ["DATABASE_URL"] = ADMIN_URL.replace("postgres:postgres@", "earshot_app:earshot@")

import psycopg  # noqa: E402
import pytest  # noqa: E402
from earshot import analysis, auth, db, events, ratelimit, storage  # noqa: E402
from earshot.config import settings  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def admin():
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        assert conn.info.dbname.endswith("_test"), "refusing to reset a database that is not a test database"
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        conn.execute((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
        conn.execute("ALTER ROLE earshot_app PASSWORD 'earshot'")
        yield conn
    db.pool().close()


@pytest.fixture(autouse=True)
def cloud(monkeypatch):
    """Returns the list of published payloads when no Pub/Sub emulator is configured."""
    published, objects = [], {}
    if os.getenv("STORAGE_EMULATOR_HOST"):
        client = storage._client()
        if not client.bucket(settings.bucket).exists():
            client.create_bucket(settings.bucket)
    else:
        def put(tenant, conversation, text):
            uri = f"gs://test/{tenant}/{conversation}.txt"
            objects[uri] = text
            return uri
        monkeypatch.setattr(storage, "put_transcript", put)
        monkeypatch.setattr(storage, "get_transcript", objects.__getitem__)
    monkeypatch.setattr(events, "publish", published.extend)
    return published


@pytest.fixture
def tenants(admin):
    """Two tenants, each with an admin, a manager and an agent."""
    admin.execute("TRUNCATE tenants, outbox CASCADE")
    out = {}
    for slug in ("acme", "globex"):
        tid = admin.execute("INSERT INTO tenants (slug, name) VALUES (%s, %s) RETURNING id",
                            (slug, slug.title())).fetchone()[0]
        for role, name in (("admin", "Ada Admin"), ("manager", "Mina Manager"), ("agent", "Asha Rao")):
            admin.execute("INSERT INTO users (tenant_id, email, full_name, role, password_hash) "
                          "VALUES (%s, %s, %s, %s, %s)",
                          (tid, f"{role}@{slug}.test", name, role, PASSWORD_HASH))
        out[slug] = str(tid)
    return out


PASSWORD_HASH = auth.hash_password("correct horse")


@pytest.fixture
def api():
    from earshot.api import app
    return TestClient(app)


@pytest.fixture
def worker():
    from earshot.worker import app
    return TestClient(app)


@pytest.fixture
def login(api, tenants):
    def _login(role="manager", slug="acme"):
        r = api.post("/v1/auth/login", json={"email": f"{role}@{slug}.test", "password": "correct horse"})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}
    return _login


@pytest.fixture(autouse=True)
def fresh_process_state():
    ratelimit.reset()
    analysis.analyzer.cache_clear()


CHURN = """Agent: Hello, this is Asha. How can I help?
Customer: The app keeps crashing and I have been waiting a week. This is unacceptable.
Agent: I'm sorry about that. I will raise it today.
Customer: It is too expensive for this. I want to cancel, we are switching to Voxly.
Agent: I understand. Thank you for telling me."""


@pytest.fixture
def sample():
    from datetime import UTC, datetime

    def _sample(n=1, agent="Asha Rao", **over):
        return {"external_id": f"call-{n}", "agent": agent, "customer": "Ravi Traders", "channel": "call",
                "started_at": datetime.now(UTC).isoformat(), "duration_s": 300, "transcript": CHURN, **over}
    return _sample
