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
    assert r.states == ["KA"] and r.direction == "entry" and r.hour_from == 22 and r.hour_to == 24
    assert r.start.startswith("2026-11-26T00:00") and r.end.startswith("2026-11-27T00:00")


def test_count_this_week():
    r = q("How many Kerala cars came in this week?")
    assert r.intent == "count" and r.states == ["KL"] and r.direction == "entry"
    assert r.start.startswith("2026-11-23")          # Monday


def test_repeat_visits():
    r = q("Vehicles seen more than 3 times in the last 7 days")
    assert r.intent == "repeat_visits" and r.min_visits == 4
    assert datetime.fromisoformat(r.start) == NOW - timedelta(days=7)


def test_review_status_and_night():
    r = q("passes at night that still need review")
    assert r.status == ["review_pending"] and (r.hour_from, r.hour_to) == (20, 6)


def test_bharat_series():
    assert q("any Bharat series vehicles today?").states == ["BH"]


def test_alerts_deny_list():
    r = q("show deny-list alerts")
    assert r.intent == "alerts" and r.list_type == "deny"


def test_monitor_rule():
    r = q("Alert me when a Delhi vehicle leaves after 10 pm")
    assert r.intent == "monitor" and r.states == ["DL"] and r.direction == "exit" and r.hour_from == 22


def test_lowercase_words_are_not_state_codes():
    r = q("show me what came up at the gate")
    assert r.states == [] and r.plate is None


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
    assert r.intent == "search" and r.plate is None and r.states == [] and r.status == ["review_pending"]   # letters-only "plate" dropped
    assert r.direction is None and r.start is None and r.hour_from is None and r.limit == 200 and r.cameras == []


def test_several_states_and_ordinal_month_date():
    r = q("any TN or MP vechiles at 27th November?")
    assert r.states == ["TN", "MP"] and r.plate is None and r.direction is None and r.status == []
    assert r.start.startswith("2026-11-27T00:00") and r.end.startswith("2026-11-28T00:00")
    assert r.hour_from is None and r.min_visits is None and r.list_type is None


def test_state_names_and_future_date_means_last_year():
    r = q("Tamil Nadu and Kerala cars on 3 December")
    assert set(r.states) == {"TN", "KL"} and r.start.startswith("2025-12-03")


def test_capitalised_english_is_not_a_state():
    assert q("AS SOON AS POSSIBLE SHOW CARS").states == []
    assert q("vehicles from AS").states == ["AS"]


def test_grounding_drops_fields_the_question_never_asked_for():
    # the output qwen2.5vl:3b actually returned for this question
    text = "any TN or MP vechiles at 27th November?"
    model = {"intent": "search", "plate": "TN", "state": "TN", "direction": "entry", "status": ["review_pending"],
             "camera": "gate-entry", "start": "2026-11-27T00:00:00+05:30", "end": "2026-11-27T23:59:59+05:30",
             "hour_from": 0, "hour_to": 23, "min_visits": 2, "list_type": "watch"}
    r = A.validate(A.ground(model, A.parse_rules(text, CAMS, NOW), text, CAMS), CAMS)
    assert r.states == ["TN", "MP"] and r.plate is None and r.direction is None and r.status == [] and r.cameras == []
    assert r.hour_from is None and r.min_visits is None and r.list_type is None and r.intent == "search"


def test_grounding_keeps_supported_model_fields():
    text = "Which Kerala cars left after 9 pm yesterday?"
    model = {"intent": "search", "states": ["KL"], "direction": "exit", "hour_from": 21, "hour_to": 24}
    r = A.validate(A.ground(model, A.parse_rules(text, CAMS, NOW), text, CAMS), CAMS)
    assert r.states == ["KL"] and r.direction == "exit" and (r.hour_from, r.hour_to) == (21, 24) and r.start


@pytest.mark.parametrize("text,check", [
    ("Which state comes most this week?", lambda r: r.intent == "stats" and r.group_by == "state" and r.start),
    ("busiest hour yesterday", lambda r: r.group_by == "hour"),
    ("average confidence by source", lambda r: r.group_by == "source" and r.metric == "avg_conf"),
    ("top 5 plates this month", lambda r: r.group_by == "plate" and r.limit == 5),
    ("entries vs exits today", lambda r: r.group_by == "direction" and r.direction is None),
    ("passes with confidence below 80%", lambda r: r.conf_max == 0.8),
    ("plates read by the VLM", lambda r: r.sources == ["vlm"] and r.status == []),
    ("invalid plates that need review", lambda r: r.valid is False and r.status == ["review_pending"]),
    ("passes fused from more than 5 frames", lambda r: r.readings_min == 6),
    ("reviewed by admin", lambda r: r.reviewed_by == "admin"),
    ("manual uploads today", lambda r: r.cameras == ["upload"]),
    ("format violations on the entry gate", lambda r: r.reasons == ["grammar"] and r.cameras == ["gate-entry"] and r.direction is None),
    ("summarise this week", lambda r: r.intent == "summary"),
    ("Kerala cars that left after 9 pm with high confidence", lambda r: r.states == ["KL"] and r.direction == "exit" and r.conf_min == 0.95),
])
def test_every_column_is_understood(text, check):
    cams = {**CAMS, "upload": "Manual upload"}
    r = A.validate(A.parse_rules(text, cams, NOW), cams)
    assert check(r), r.as_dict()


def test_validate_accepts_state_name_and_camera_name():
    r = A.validate({"state": "Tamil Nadu", "camera": "entry gate"}, CAMS)
    assert r.states == ["TN"] and r.cameras == ["gate-entry"]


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
    assert r["kind"] == "monitor" and r["rule"]["query"]["states"] == ["DL"]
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
    assert r["parser"] == "rules" and r["note"] and r["query"]["states"] == ["KL"]


def test_ask_several_states_finds_all_of_them(client):
    """Regression: 'any TN or MP vehicles ...' must return both, whatever their camera, direction or status."""
    from store.models import Event, SessionLocal, now
    h = H(client)
    with SessionLocal() as db:
        rows = [Event(plate="TN69FIN3523", plate_display="TN 69 FIN 3523", plate_format="standard", state_code="TN", valid=True,
                      confidence=0.87, status="operator_corrected", source="operator", camera_id="gate-1", direction="entry",
                      first_seen=now(), last_seen=now(), pipeline_version="test"),
                Event(plate="MP07W2255", plate_display="MP 07 W 2255", plate_format="standard", state_code="MP", valid=True,
                      confidence=0.99, status="accepted_fast", source="ocr", camera_id="upload", direction="unknown",
                      first_seen=now(), last_seen=now(), pipeline_version="test")]
        db.add_all(rows)
        db.commit()
        ids = {e.id for e in rows}
    r = client.post("/api/v1/assistant/ask", json={"question": "any TN or MP vehicles today?"}, headers=h).json()
    assert ids <= {e["id"] for e in r["items"]}, r["understood"]


def test_stats_and_summary_from_rows(client):
    h = H(client)
    r = client.post("/api/v1/assistant/ask", json={"question": "passes per camera"}, headers=h).json()
    assert r["kind"] == "stats" and r["groups"] and sum(g["count"] for g in r["groups"]) == r["total"]
    r = client.post("/api/v1/assistant/ask", json={"question": "busiest hour today"}, headers=h).json()
    assert r["kind"] == "stats" and "Busiest hour" in r["answer"]
    r = client.post("/api/v1/assistant/ask", json={"question": "summarise today"}, headers=h).json()
    assert r["kind"] == "summary" and r["answered_by"] == "facts" and r["facts"]["passes"] >= 1


def test_open_question_answered_by_model_from_facts_only(client, monkeypatch):
    import httpx
    from api.state import RT
    seen = []

    class Resp:
        status_code = 200
        def __init__(self, content): self.content = content
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": self.content}}]}

    def fake_post(url, json=None, **kw):
        seen.append(json)
        sys_msg = json["messages"][0]["content"]
        if "FACTS:" in sys_msg:
            return Resp("**Busy** day: see the facts.")
        return Resp('{"intent": "search"}')          # parser: nothing recognised
    monkeypatch.setattr(httpx, "post", fake_post)
    old = RT.settings.assistant.provider
    RT.settings.assistant.provider = "openai_compatible"
    try:
        r = client.post("/api/v1/assistant/ask", json={"question": "what is going on at the gate?"}, headers=H(client)).json()
    finally:
        RT.settings.assistant.provider = old
    assert r["kind"] == "summary" and r["answered_by"] == "model" and r["answer"] == "Busy day: see the facts."
    assert '"passes"' in seen[-1]["messages"][0]["content"]      # the model was given the database digest


def test_search_passes_filters_every_column(client):
    h = H(client)
    base = client.get("/api/v1/events?limit=200", headers=h).json()["total"]
    lo = client.get("/api/v1/events?conf_max=0.5&limit=200", headers=h).json()
    assert all(e["confidence"] < 0.5 for e in lo["items"])
    hi = client.get("/api/v1/events?conf_min=0.5&limit=200", headers=h).json()
    assert lo["total"] + hi["total"] == base
    night = client.get("/api/v1/events?hour_from=20&hour_to=6&limit=200", headers=h).json()
    day = client.get("/api/v1/events?hour_from=6&hour_to=20&limit=200", headers=h).json()
    assert night["total"] + day["total"] == base
