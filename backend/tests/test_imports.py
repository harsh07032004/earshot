import json
import os
from types import SimpleNamespace

import main as function
import pytest
from earshot import db
from functions_framework import create_app


def test_parse_reports_bad_lines_and_keeps_good_ones(sample):
    good, bad = function.parse([json.dumps(sample()), "", "{oops", json.dumps({"agent": "x"}), "[1]"])
    assert len(good) == 1 and [n for n, _ in bad] == [3, 4, 5]


@pytest.fixture
def run_function(worker, monkeypatch, sample):
    """Runs the function through functions-framework (a Flask app) with a real CloudEvent request."""
    def run(name, lines):
        blob = SimpleNamespace(download_as_text=lambda: "\n".join(lines))
        client = SimpleNamespace(bucket=lambda b: SimpleNamespace(blob=lambda n: blob))
        monkeypatch.setattr(function.storage, "Client", lambda: client)
        monkeypatch.setenv("WORKER_URL", "")
        monkeypatch.setattr(function.requests, "post", lambda url, json, **kw: worker.post(url, json=json))
        # functions-framework loads its own copy of the module, so patch what that copy imports.
        app = create_app("import_transcripts", os.path.abspath(function.__file__), "cloudevent").test_client()
        return app.post("/", json={"bucket": "b", "name": name}, headers={
            "ce-id": "1", "ce-source": "//storage.googleapis.com", "ce-specversion": "1.0",
            "ce-type": "google.cloud.storage.object.v1.finalized"}).status_code
    return run


def test_bucket_import_is_repeatable(run_function, tenants, sample, cloud):
    lines = [json.dumps(sample(n)) for n in range(150)] + ["{broken"]
    name = f"imports/{tenants['acme']}/dec.jsonl"
    assert run_function(name, lines) == 200 and run_function(name, lines) == 200
    with db.tenant_tx(tenants["acme"]) as conn:
        assert conn.execute("SELECT count(*) AS n FROM conversations").fetchone()["n"] == 150
    assert len(cloud) == 150


def test_other_objects_are_ignored(run_function, tenants, cloud):
    assert run_function("exports/report.csv", ["x"]) == 200 and cloud == []


@pytest.mark.skipif(not os.getenv("CRM_MYSQL_HOST"), reason="needs a MySQL server (CI provides one)")
def test_mysql_sync_is_incremental(tenants, cloud):
    import mysql_crm_sync as sync
    crm = sync.connect()
    with crm.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS call_log")
        cur.execute("DROP TABLE IF EXISTS agents")
        cur.execute("CREATE TABLE agents (id INT PRIMARY KEY, name VARCHAR(120) NOT NULL)")
        cur.execute("""CREATE TABLE call_log (id INT PRIMARY KEY AUTO_INCREMENT, agent_id INT NOT NULL,
            customer_name VARCHAR(200) NOT NULL, channel VARCHAR(10) NOT NULL, started_at DATETIME NOT NULL,
            duration_s INT NOT NULL, transcript TEXT NOT NULL, FOREIGN KEY (agent_id) REFERENCES agents(id))""")
        cur.execute("INSERT INTO agents VALUES (1, 'Asha Rao')")

        def add(n):
            cur.executemany("INSERT INTO call_log (agent_id, customer_name, channel, started_at, duration_s, "
                            "transcript) VALUES (1, %s, 'call', '2026-12-01 10:00:00', 60, 'Customer: thanks')",
                            [(f"Customer {i}",) for i in range(n)])
            crm.commit()
        add(25)
        assert sync.sync(tenants["acme"], crm, batch=10) == {"read": 25, "created": 25, "watermark": 25}
        assert sync.sync(tenants["acme"], crm)["read"] == 0
        add(5)
        assert sync.sync(tenants["acme"], crm)["created"] == 5
        with db.tenant_tx(tenants["acme"]) as conn:  # losing the watermark must not create duplicates
            conn.execute("UPDATE sync_state SET watermark = 0")
        assert sync.sync(tenants["acme"], crm) == {"read": 30, "created": 0, "watermark": 30}
    assert len(cloud) == 30


def test_storage_round_trip_against_the_emulator(tenants):
    if not os.getenv("STORAGE_EMULATOR_HOST"):
        pytest.skip("needs the Cloud Storage emulator (CI provides one)")
    from earshot import storage
    text = "Customer: ₹499 is fine, धन्यवाद"
    assert storage.get_transcript(storage.put_transcript(tenants["acme"], "c1", text)) == text
