"""One tenant must never reach another's data, even through SQL that forgets to filter."""
import uuid

import psycopg
import pytest
from earshot import db
from helpers import deliver

TABLES = ["users", "conversations", "analyses", "signals", "daily_stats", "daily_signals"]


@pytest.fixture
def acme_data(api, worker, login, sample, cloud):
    cid = api.post("/v1/conversations", json=sample(), headers=login()).json()["id"]
    deliver(worker, cloud)
    return cid


def test_api_hides_other_tenants(api, login, acme_data):
    h = login("admin", "globex")
    assert api.get(f"/v1/conversations/{acme_data}", headers=h).status_code == 404
    assert api.get("/v1/conversations", headers=h).json()["items"] == []
    assert api.get("/v1/dashboard", headers=h).json()["totals"]["conversations"] == 0


@pytest.mark.parametrize("table", TABLES)
def test_unfiltered_select_returns_only_own_rows(tenants, acme_data, table):
    def count(tenant):
        with db.tenant_tx(tenant) as conn:
            return conn.execute(f"SELECT count(*) AS n, count(*) FILTER (WHERE tenant_id <> %s) AS foreign_rows "
                                f"FROM {table}", (tenant,)).fetchone()
    assert count(tenants["acme"])["n"] > 0
    assert count(tenants["acme"])["foreign_rows"] == 0
    assert count(tenants["globex"])["foreign_rows"] == 0


@pytest.mark.parametrize("table", TABLES)
def test_no_tenant_means_no_rows(acme_data, table):
    with db.system_tx() as conn:
        assert conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"] == 0


def test_cannot_write_into_another_tenant(tenants):
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.tenant_tx(tenants["globex"]) as conn:
        conn.execute("""INSERT INTO conversations (tenant_id, source, external_id, agent, customer, channel,
                                                   started_at, duration_s, transcript_uri)
                        VALUES (%s, 'api', 'x', 'a', 'c', 'call', now(), 1, 'gs://x')""", (tenants["acme"],))


def test_cannot_complete_another_tenants_conversation(tenants, acme_data):
    with pytest.raises(psycopg.errors.NoDataFound), db.tenant_tx(tenants["globex"]) as conn:
        conn.execute("SELECT complete_analysis(%s, 0, 'general', 'low', 1, 's', 'n', 'm', '[]')", (acme_data,))


def test_a_pooled_connection_forgets_the_last_tenant(tenants):
    for _ in range(12):
        with db.tenant_tx(tenants["acme"]):
            pass
        with db.system_tx() as conn:
            assert conn.execute("SELECT current_tenant() AS t").fetchone()["t"] is None


def test_worker_ignores_a_message_with_mismatched_tenant(worker, tenants, acme_data):
    assert deliver(worker, [{"tenant_id": tenants["globex"], "conversation_id": acme_data}]) == [204]
    assert deliver(worker, [{"tenant_id": tenants["acme"], "conversation_id": str(uuid.uuid4())}]) == [204]
