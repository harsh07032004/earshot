import pytest
from helpers import deliver


def test_conversation_goes_from_upload_to_dashboard(api, worker, login, sample, cloud):
    h = login()
    r = api.post("/v1/conversations", json=sample(), headers=h)
    assert r.status_code == 202 and r.json()["created"]
    assert deliver(worker, cloud) == [204]

    detail = api.get(f"/v1/conversations/{r.json()['id']}", headers=h).json()
    assert detail["status"] == "done" and detail["churn_risk"] == "high" and detail["intent"] == "cancellation"
    assert {(s["kind"], s["label"]) for s in detail["signals"]} == {
        ("pain_point", "reliability"), ("pain_point", "support_delay"), ("objection", "price"),
        ("churn", "cancellation"), ("churn", "switching"), ("competitor", "Voxly")}
    assert all(s["quote"] in detail["transcript"] for s in detail["signals"])
    assert "tenant_id" not in detail and "transcript_uri" not in detail

    dash = api.get("/v1/dashboard?days=7", headers=h).json()
    assert dash["totals"]["conversations"] == 1 and dash["totals"]["high_churn"] == 1
    assert len(dash["trend"]) == 7 and dash["trend"][-1]["conversations"] == 1
    assert dash["leaderboard"][0]["agent"] == "Asha Rao"


def test_uploading_the_same_call_twice_creates_one(api, login, sample, cloud):
    h = login()
    first, second = (api.post("/v1/conversations", json=sample(), headers=h) for _ in range(2))
    assert (first.status_code, second.status_code) == (202, 200)
    assert first.json()["id"] == second.json()["id"] and not second.json()["created"]
    assert len(cloud) == 1


def test_keyset_pages_cover_everything_once(api, login, sample):
    h = login()
    for n in range(7):  # equal timestamps on purpose: the id breaks the tie
        api.post("/v1/conversations", json=sample(n, started_at="2026-12-01T10:00:00Z"), headers=h)
    seen, cursor = [], None
    while True:
        page = api.get("/v1/conversations", params={"limit": 3, **({"cursor": cursor} if cursor else {})},
                       headers=h).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == 7 and len(set(seen)) == 7


def test_agents_see_only_their_own_conversations(api, worker, login, sample, cloud):
    m = login("manager")
    api.post("/v1/conversations", json=sample(1), headers=m)
    other = api.post("/v1/conversations", json=sample(2, agent="Dev Patel"), headers=m).json()["id"]
    deliver(worker, cloud)
    a = login("agent")
    assert [i["agent"] for i in api.get("/v1/conversations?agent=Dev Patel", headers=a).json()["items"]] == ["Asha Rao"]
    assert api.get(f"/v1/conversations/{other}", headers=a).status_code == 404
    assert api.get("/v1/dashboard", headers=a).json()["totals"]["conversations"] == 1


def test_agents_cannot_upload(api, login, sample):
    assert api.post("/v1/conversations", json=sample(), headers=login("agent")).status_code == 403


@pytest.mark.parametrize("email,password", [("manager@acme.test", "wrong"), ("nobody@acme.test", "correct horse")])
def test_bad_logins_look_the_same(api, tenants, email, password):
    r = api.post("/v1/auth/login", json={"email": email, "password": password})
    assert (r.status_code, r.json()["detail"]) == (401, "Wrong email or password")


@pytest.mark.parametrize("path", ["/v1/dashboard", "/v1/conversations",
                                  "/v1/conversations/00000000-0000-0000-0000-000000000000"])
def test_every_read_needs_a_valid_token(api, tenants, path):
    assert api.get(path).status_code == 401
    assert api.get(path, headers={"Authorization": "Bearer nope"}).status_code == 401


@pytest.mark.parametrize("change", [{"channel": "fax"}, {"duration_s": -1}, {"transcript": ""},
                                    {"started_at": "2026-12-01T10:00:00"}])
def test_invalid_uploads_are_rejected(api, login, sample, change):
    assert api.post("/v1/conversations", json=sample(**change), headers=login()).status_code == 422


def test_bad_cursor_is_a_client_error(api, login):
    assert api.get("/v1/conversations?cursor=%%%", headers=login()).status_code == 422
