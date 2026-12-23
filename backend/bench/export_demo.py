"""Writes frontend/src/demo/data.json by running synthetic conversations through the real
ingestion, worker, stored procedures and API. The demo site replays these responses."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests")]


def test_export(api, worker, login, cloud):
    from earshot.sample_data import conversations
    from helpers import deliver
    h = login("admin")
    for item in conversations(420, 90):
        assert api.post("/v1/conversations", json=item, headers=h).status_code == 202
    assert set(deliver(worker, cloud)) == {204}
    items = api.get("/v1/conversations?limit=60", headers=h).json()["items"]
    data = {"dashboard": {str(d): api.get(f"/v1/dashboard?days={d}", headers=h).json() for d in (7, 30, 90)},
            "conversations": items,
            "details": {i["id"]: api.get(f"/v1/conversations/{i['id']}", headers=h).json() for i in items}}
    out = ROOT / "frontend" / "src" / "demo" / "data.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
