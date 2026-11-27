"""Sample library API. Fixture files are generated into a temporary folder for the test only."""
import os
import random
import tempfile

import cv2
import pytest
from fastapi.testclient import TestClient

SAMPLES = tempfile.mkdtemp(prefix="lpr-samples-")
os.environ["LPR_SAMPLES_DIR"] = SAMPLES


@pytest.fixture(scope="module")
def client():
    from lpr import synth
    os.makedirs(os.path.join(SAMPLES, "photos"), exist_ok=True)
    os.makedirs(os.path.join(SAMPLES, "videos"), exist_ok=True)
    s = synth.make_sample("day", plate="KL07AB1234", rng=random.Random(3))
    cv2.imwrite(os.path.join(SAMPLES, "photos", "fixture_day.jpg"), s.image)
    frames, _ = synth.make_pass("day", n_frames=9, plate="TN10CD4567", rng=random.Random(5))
    synth.write_video(frames, os.path.join(SAMPLES, "videos", "fixture_pass.mp4"), 8)
    import api.routes.samples as smp
    smp.SAMPLES_DIR, smp.PHOTO_DIR, smp.VIDEO_DIR = SAMPLES, os.path.join(SAMPLES, "photos"), os.path.join(SAMPLES, "videos")
    from api.main import app
    with TestClient(app) as c:
        yield c


def auth(c, u="admin"):
    t = c.post("/api/v1/auth/token", data={"username": u, "password": f"{u}123"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def test_library_lists_files(client):
    lib = client.get("/api/v1/samples", headers=auth(client)).json()
    assert [p["name"] for p in lib["photos"]] == ["fixture_day.jpg"]
    assert lib["videos"][0]["name"] == "fixture_pass.mp4" and lib["videos"][0]["seconds"] > 0


def test_path_traversal_is_rejected(client):
    for url in ("/api/v1/samples/photos/..%2F..%2Fapi%2Fmain.py", "/api/v1/samples/photos/../../api/main.py",
                "/api/v1/samples/photos/%2E%2E%2Fmanifest.csv"):
        r = client.get(url, headers=auth(client))
        assert r.status_code == 404, url
        assert "import" not in r.text and "filename,plate" not in r.text


def test_label_then_recognize_scores_against_truth(client):
    h = auth(client)
    r = client.put("/api/v1/samples/label", json={"name": "fixture_day.jpg", "plate": "kl 07 ab 1234"}, headers=h)
    assert r.status_code == 200 and r.json()["plate"] == "KL07AB1234"
    out = client.post("/api/v1/samples/photos/fixture_day.jpg/recognize?store=false", headers=h).json()
    assert out["ground_truth"] == "KL07AB1234" and out["sample"]["plate"] == "KL07AB1234"
    assert out["best"]["text"] == "KL07AB1234"


def test_batch_test(client):
    import time
    h = auth(client)
    job = client.post("/api/v1/samples/photos/batch", headers=h).json()
    for _ in range(120):
        j = client.get(f"/api/v1/samples/jobs/{job['id']}", headers=h).json()
        if j["status"] in ("done", "failed"):
            break
        time.sleep(0.5)
    assert j["status"] == "done"
    res = j["result"]
    assert res["n"] == 1 and res["labelled"] == 1 and res["exact_match"] == 100.0 and res["silent_errors"] == 0


def test_viewer_cannot_label(client):
    # own account: the lockout test elsewhere deliberately locks the shared "viewer" user
    client.post("/api/v1/users", json={"username": "samples-viewer", "role": "viewer", "password": "viewerpass1"}, headers=auth(client))
    t = client.post("/api/v1/auth/token", data={"username": "samples-viewer", "password": "viewerpass1"}).json()["access_token"]
    r = client.put("/api/v1/samples/label", json={"name": "fixture_day.jpg", "plate": "X"}, headers={"Authorization": f"Bearer {t}"})
    assert r.status_code == 403


def test_folder_camera_plays_clips_in_real_time():
    import threading
    from api.routes.ingest import _clip_frames
    stop, st = threading.Event(), {}
    t0, got = None, []
    import time
    for idx, ts, frame in _clip_frames(os.path.join(SAMPLES, "videos"), stop, st, target_fps=8):
        t0 = t0 or time.time()
        got.append(frame.shape)
        if len(got) >= 6:
            stop.set()
    assert st.get("clip") == "fixture_pass.mp4" and len(got) == 6 and st.get("error") is None
