from datetime import datetime, timedelta

import pytest

from lpr import assistant as A

NOW = datetime(2026, 11, 27, 15, 30, tzinfo=A.IST)   # a Friday
CAMS = {"gate-entry": "Entry gate (recorded clips)", "gate-1": "Demo: synthetic plates"}


def q(text):
    return A.validate(A.parse_rules(text, CAMS, NOW), CAMS)


def test_plate_and_last_seen():
    r = q("When was KA 03 HF 7333 last seen?")
    assert r.intent == "last_seen" and r.plate == "KA03HF7333"


def test_partial_plate_search():
    r = q("show plates starting with KL07")
    assert r.intent == "search" and r.plate == "KL07"


def test_state_by_name_direction_and_yesterday_evening_window():
    r = q("Which Karnataka vehicles entered after 10 pm yesterday?")
    assert r.state == "KA" and r.direction == "entry" and r.hour_from == 22 and r.hour_to == 24
    assert r.start.startswith("2026-11-26T00:00") and r.end.startswith("2026-11-27T00:00")


def test_count_this_week():
    r = q("How many Kerala cars came in this week?")
    assert r.intent == "count" and r.state == "KL" and r.direction == "entry"
    assert r.start.startswith("2026-11-23")          # Monday


def test_repeat_visits():
    r = q("Vehicles seen more than 3 times in the last 7 days")
    assert r.intent == "repeat_visits" and r.min_visits == 4
    assert datetime.fromisoformat(r.start) == NOW - timedelta(days=7)


def test_review_status_and_night():
    r = q("passes at night that still need review")
    assert r.status == ["review_pending"] and (r.hour_from, r.hour_to) == (20, 6)


def test_bharat_series():
    assert q("any Bharat series vehicles today?").state == "BH"


def test_alerts_deny_list():
    r = q("show deny-list alerts")
    assert r.intent == "alerts" and r.list_type == "deny"


def test_monitor_rule():
    r = q("Alert me when a Delhi vehicle leaves after 10 pm")
    assert r.intent == "monitor" and r.state == "DL" and r.direction == "exit" and r.hour_from == 22


def test_lowercase_words_are_not_state_codes():
    r = q("show me what came up at the gate")
    assert r.state is None and r.plate is None


def test_between_hours():
    r = q("exits between 8 and 10 am")
    assert r.direction == "exit" and (r.hour_from, r.hour_to) == (8, 10)


def test_hour_window_wraps_midnight():
    qq = A.Query(hour_from=20, hour_to=6)
    assert A.in_hour_window(datetime(2026, 1, 1, 23, tzinfo=A.IST), qq)
    assert A.in_hour_window(datetime(2026, 1, 1, 3, tzinfo=A.IST), qq)
    assert not A.in_hour_window(datetime(2026, 1, 1, 12, tzinfo=A.IST), qq)


def test_validate_rejects_untrusted_model_output():
    r = A.validate({"intent": "drop table", "plate": "<script>", "state": "XX", "status": ["deleted", "review_pending"],
                    "direction": "sideways", "start": "not a date", "hour_from": 99, "limit": 100000, "camera": "../etc"}, CAMS)
    assert r.intent == "search" and r.plate == "SCRIPT" and r.state is None and r.status == ["review_pending"]
    assert r.direction is None and r.start is None and r.hour_from is None and r.limit == 200 and r.camera is None


def test_validate_accepts_state_name_and_camera_name():
    r = A.validate({"state": "Tamil Nadu", "camera": "entry gate"}, CAMS)
    assert r.state == "TN" and r.camera == "gate-entry"


# ------------------------------------------------------------------------------------------ API
@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from api.main import app
    with TestClient(app) as c:
        yield c


def H(c, u="admin"):
    return {"Authorization": "Bearer " + c.post("/api/v1/auth/token", data={"username": u, "password": f"{u}123"}).json()["access_token"]}


def test_ask_search_answers_from_rows(client):
    h = H(client)
    ev = client.post("/api/v1/recognize/sample?condition=day&store=true&seed=3", headers=h).json()["event"]
    r = client.post("/api/v1/assistant/ask", json={"question": f"When was {ev['plate_display']} last seen?"}, headers=h).json()
    assert r["parser"] == "rules" and r["kind"] == "last_seen"
    assert r["items"][0]["id"] == ev["id"] and ev["plate_display"] in r["answer"]
    r = client.post("/api/v1/assistant/ask", json={"question": "how many passes today"}, headers=h).json()
    assert r["kind"] == "count" and r["total"] >= 1


def test_watch_rule_raises_alert(client):
    h = H(client)
    first = client.post("/api/v1/recognize/sample?condition=day&store=false&seed=21", headers=h).json()["best"]
    state = first["grammar"]["state"] or "KA"
    rule = client.post("/api/v1/assistant/rules", json={"text": f"alert me for {state} vehicles", "query": {"state": state}}, headers=h)
    assert rule.status_code == 200
    ev = client.post("/api/v1/recognize/sample?condition=day&store=true&seed=21", headers=h).json()["event"]
    assert "rule" in ev["watch"]
    alerts = client.get("/api/v1/alerts?unacked=true", headers=h).json()
    assert any(a["list_type"] == "rule" and a["event_id"] == ev["id"] for a in alerts)
    assert client.post("/api/v1/assistant/rules", json={"text": "everything", "query": {}}, headers=h).status_code == 422


def test_ask_monitor_proposes_rule_without_saving(client):
    h = H(client)
    before = len(client.get("/api/v1/assistant/rules", headers=h).json())
    r = client.post("/api/v1/assistant/ask", json={"question": "Notify me when a Delhi vehicle enters after 10 pm"}, headers=h).json()
    assert r["kind"] == "monitor" and r["rule"]["query"]["state"] == "DL"
    assert len(client.get("/api/v1/assistant/rules", headers=h).json()) == before


def test_visual_question_requires_model_then_uses_it(client, monkeypatch):
    import httpx
    from api.state import RT
    h = H(client)
    ev = client.post("/api/v1/recognize/sample?condition=day&store=true&seed=5", headers=h).json()["event"]
    assert client.post("/api/v1/assistant/ask-image", json={"question": "Is the plate damaged?", "event_id": ev["id"]}, headers=h).status_code == 409

    class Resp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": "<b>No</b>, the plate looks intact."}}]}
    seen = {}
    def fake_post(url, json=None, **kw):
        seen["body"] = json
        return Resp()
    monkeypatch.setattr(httpx, "post", fake_post)
    old = RT.settings.assistant.provider
    RT.settings.assistant.provider = "openai_compatible"
    try:
        r = client.post("/api/v1/assistant/ask-image", json={"question": "Is the plate damaged?", "event_id": ev["id"]}, headers=h).json()
    finally:
        RT.settings.assistant.provider = old
    assert r["answer"] == "No, the plate looks intact."           # HTML stripped: model output is untrusted
    content = seen["body"]["messages"][1]["content"]
    assert content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_model_parser_failure_falls_back_to_rules(client, monkeypatch):
    import httpx
    from api.state import RT
    def boom(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "post", boom)
    old = RT.settings.assistant.provider
    RT.settings.assistant.provider = "openai_compatible"
    try:
        r = client.post("/api/v1/assistant/ask", json={"question": "how many Kerala vehicles today"}, headers=H(client)).json()
    finally:
        RT.settings.assistant.provider = old
    assert r["parser"] == "rules" and r["note"] and r["query"]["state"] == "KL"
