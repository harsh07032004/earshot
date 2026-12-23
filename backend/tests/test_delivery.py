"""Pub/Sub delivers at least once. These tests check that the results are exactly once."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from earshot import analysis, db, events
from earshot.config import settings
from helpers import deliver


def counts(tenant):
    with db.tenant_tx(tenant) as conn:
        return tuple(conn.execute("""SELECT (SELECT count(*) FROM analyses) AS a,
            (SELECT count(*) FROM signals) AS s, (SELECT coalesce(sum(conversations), 0) FROM daily_stats) AS d,
            (SELECT coalesce(sum(mentions), 0) FROM daily_signals) AS m""").fetchone().values())


def test_duplicate_deliveries_change_nothing(api, worker, login, sample, cloud, tenants):
    api.post("/v1/conversations", json=sample(), headers=login())
    deliver(worker, cloud)
    before = counts(tenants["acme"])
    assert deliver(worker, cloud * 5) == [204] * 5
    assert counts(tenants["acme"]) == before


def test_simultaneous_deliveries_count_once(api, worker, login, sample, cloud, tenants):
    api.post("/v1/conversations", json=sample(), headers=login())
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda _: deliver(worker, cloud)[0], range(8)))
    assert codes == [204] * 8
    assert counts(tenants["acme"]) == (1, 6, 1, 6)


def test_failure_is_retried_and_then_given_up(api, worker, login, sample, cloud, monkeypatch):
    h = login()
    cid = api.post("/v1/conversations", json=sample(), headers=h).json()["id"]

    def broken(_):
        raise TimeoutError("model timed out")
    with monkeypatch.context() as m:
        m.setattr(analysis, "analyze", broken)
        codes = [deliver(worker, cloud)[0] for _ in range(settings.max_attempts)]
    assert codes == [500] * (settings.max_attempts - 1) + [204]
    assert api.get(f"/v1/conversations/{cid}", headers=h).json()["status"] == "failed"

    assert deliver(worker, cloud) == [204]  # replaying the message once the model is back still works
    assert api.get(f"/v1/conversations/{cid}", headers=h).json()["status"] == "done"


def test_malformed_messages_are_dropped_not_retried(worker, tenants):
    assert worker.post("/pubsub/push", json={"message": {"data": "%%%"}}).status_code == 204
    assert worker.post("/pubsub/push", json={}).status_code == 204


def test_outbox_survives_a_pubsub_outage(api, login, sample, cloud, monkeypatch):
    def down(_):
        raise ConnectionError("pubsub is down")
    monkeypatch.setattr(events, "publish", down)
    assert api.post("/v1/conversations", json=sample(), headers=login()).status_code == 202
    monkeypatch.setattr(events, "publish", cloud.extend)
    assert events.flush() == 1 and len(cloud) == 1
    assert events.flush() == 0


def test_rollups_match_a_full_rebuild(api, worker, login, sample, cloud, tenants):
    h = login()
    for n in range(6):
        api.post("/v1/conversations", json=sample(n, agent=["Asha Rao", "Dev Patel"][n % 2]), headers=h)
    deliver(worker, cloud * 2)
    query = """SELECT (SELECT jsonb_agg(to_jsonb(d) ORDER BY agent, channel) FROM daily_stats d) AS stats,
                      (SELECT jsonb_agg(to_jsonb(s) ORDER BY agent, kind, label) FROM daily_signals s) AS signals"""
    with db.tenant_tx(tenants["acme"]) as conn:
        live = conn.execute(query).fetchone()
        conn.execute("CALL rebuild_rollups()")
        assert conn.execute(query).fetchone() == live


def test_worker_rejects_unsigned_calls_in_the_cloud(worker, monkeypatch):
    from earshot import worker as module
    monkeypatch.setattr(module, "settings", type("S", (), {"push_audience": "https://worker", "push_accounts": "a@b"}))
    for path in ("/pubsub/push", "/internal/import", "/internal/outbox/flush"):
        assert worker.post(path, json={}).status_code == 401


@pytest.mark.parametrize("claims,code", [({"email": "push@p.iam", "email_verified": True}, 204),
                                         ({"email": "someone@else", "email_verified": True}, 403),
                                         ({"email": "push@p.iam", "email_verified": False}, 403)])
def test_only_our_service_account_may_push(worker, monkeypatch, claims, code):
    from earshot import worker as module
    monkeypatch.setattr(module, "settings", type("S", (), {"push_audience": "https://worker",
                                                           "push_accounts": "push@p.iam"}))
    monkeypatch.setattr(module.id_token, "verify_oauth2_token", lambda *a: claims)
    assert worker.post("/pubsub/push", json={}, headers={"Authorization": "Bearer x"}).status_code == code
