import random

import pytest
from fastapi.testclient import TestClient

from lpr import synth
from lpr.config import Settings
from lpr.pipeline import Pipeline


@pytest.fixture(scope="module")
def pipe():
    return Pipeline(Settings())


def test_day_sample_end_to_end(pipe):
    s = synth.make_sample("day", plate="KL07AB1234", rng=random.Random(3))
    r = pipe.recognize_image(s.image)
    assert r["found"]
    assert r["best"]["text"] == "KL07AB1234"
    assert r["best"]["status"] in ("accepted_fast", "fallback_resolved")


def test_video_pass_produces_exactly_one_event(pipe):
    rng = random.Random(5)
    frames, gt = synth.make_pass("day", n_frames=9, rng=rng)
    events = []
    pipe.process_video(((i, i * 0.4, f) for i, f in enumerate(frames)), events.append)
    assert len(events) == 1
    assert events[0]["plate"] == gt and events[0]["fusion"]["n_used"] >= 2


@pytest.fixture(scope="module")
def client():
    from api.main import app
    with TestClient(app) as c:
        yield c


def token(client, u):
    r = client.post("/api/v1/auth/token", data={"username": u, "password": f"{u}123"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_auth_required_and_problem_json(client):
    r = client.get("/api/v1/events")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")


def test_wrong_password_and_lockout(client):
    for _ in range(5):
        assert client.post("/api/v1/auth/token", data={"username": "viewer", "password": "nope"}).status_code == 401
    assert client.post("/api/v1/auth/token", data={"username": "viewer", "password": "viewer123"}).status_code == 429


def test_recognize_review_rbac_audit(client):
    op = token(client, "operator")
    r = client.post("/api/v1/recognize/sample?condition=day&store=true&seed=3", headers=op)
    assert r.status_code == 200 and r.json()["event"]
    eid = r.json()["event"]["id"]
    crop = client.get(f"/api/v1/events/{eid}/crop", headers=op)
    assert crop.status_code == 200 and crop.headers["x-evidence-verified"] == "true"
    assert client.post(f"/api/v1/events/{eid}/review", json={"action": "correct", "plate": "KL07AB1234", "reason": "t"}, headers=op).status_code == 200
    assert client.post(f"/api/v1/events/{eid}/review", json={"action": "confirm"}, headers=op).status_code == 409
    adm = token(client, "admin")
    assert client.get("/api/v1/export.csv", headers=op).status_code == 403
    assert client.get("/api/v1/export.csv", headers=adm).status_code == 200
    v = client.get("/api/v1/audit/verify", headers=adm).json()
    assert v["ok"] and v["checked"] > 3


def test_watchlist_alert(client):
    adm = token(client, "admin")
    first = client.post("/api/v1/recognize/sample?condition=day&store=false&seed=11", headers=adm).json()
    plate = first["best"]["text"]
    assert client.post("/api/v1/watchlist", json={"plate": plate, "list_type": "deny", "note": "test"}, headers=adm).status_code == 200
    r = client.post("/api/v1/recognize/sample?condition=day&store=true&seed=11", headers=adm).json()
    assert "deny" in r["event"]["watch"]
    alerts = client.get("/api/v1/alerts?unacked=true", headers=adm).json()
    assert any(a["plate"] == plate for a in alerts)


def test_websocket_rejects_bad_token(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/stream?token=bad") as ws:
            ws.receive_text()


def test_admin_bulk_delete_removes_records_and_evidence(client):
    adm, op = token(client, "admin"), token(client, "operator")
    ids = []
    for seed in (31, 32):
        ev = client.post(f"/api/v1/recognize/sample?condition=day&store=true&seed={seed}", headers=adm).json()["event"]
        ids.append(ev["id"])
    assert client.post("/api/v1/events/delete", json={"ids": ids, "reason": "test data"}, headers=op).status_code == 403
    assert client.post("/api/v1/events/delete", json={"ids": ids, "reason": ""}, headers=adm).status_code == 422
    r = client.post("/api/v1/events/delete", json={"ids": ids + ["missing-id"], "reason": "test data"}, headers=adm).json()
    assert r == {"deleted": 2, "not_found": 1}
    for i in ids:
        assert client.get(f"/api/v1/events/{i}", headers=adm).status_code == 404
    log = client.get("/api/v1/audit?action=erase_events", headers=adm).json()["items"][0]
    assert log["detail"]["reason"] == "test data" and "plate" not in str(log["detail"]).lower()
    assert client.get("/api/v1/audit/verify", headers=adm).json()["ok"]
