"""scripts/fetch_samples.py against a local fake of the Commons API (same JSON shape as formatversion=2)."""
import csv
import importlib.util
import json
import os
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def page(title, mime, licence, path, size=1000, artist="<a href='x'>Jane Doe</a>"):
    return {"title": title, "imageinfo": [{"mime": mime, "size": size, "url": f"BASE{path}", "thumburl": f"BASE{path}",
                                           "descriptionurl": f"https://commons.wikimedia.org/wiki/{title}",
                                           "extmetadata": {"LicenseShortName": {"value": licence}, "Artist": {"value": artist}}}]}


class Fake(BaseHTTPRequestHandler):
    base = ""

    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/w/api.php":
            q = urllib.parse.parse_qs(u.query)
            search = q.get("gsrsearch", [""])[0]
            if "filetype:video" in search:
                pages = [page("File:Chemical traffic light.webm", "video/webm", "CC BY 4.0", "/v.webm"),
                         page("File:Traffic in Bangalore.webm", "video/webm", "CC BY-SA 4.0", "/v.webm")]
            elif q.get("gcmtitle", [""])[0] == "Category:Vehicle registration plates of India":
                pages = [page("File:KL 07 car number plate.jpg", "image/jpeg", "CC BY 2.0", "/a.jpg"),
                         page("File:Non commercial plate.jpg", "image/jpeg", "CC BY-NC 2.0", "/b.jpg"),
                         page("File:Plate diagram.svg", "image/svg+xml", "CC0", "/c.svg")]
            else:
                pages = []
            body = json.dumps({"query": {"pages": pages}}).replace("BASE", self.base).encode()
            ctype = "application/json"
        elif u.path in ("/a.jpg", "/b.jpg"):
            body, ctype = b"\xff\xd8\xff\xe0fakejpeg", "image/jpeg"
        elif u.path == "/v.webm":
            body, ctype = b"\x1aE\xdf\xa3fakewebm", "video/webm"
        else:
            self.send_response(404); self.end_headers(); return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def fetcher(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    Fake.base = f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    samples = tempfile.mkdtemp(prefix="lpr-fetch-")
    monkeypatch.setenv("LPR_COMMONS_API", f"{Fake.base}/w/api.php")
    monkeypatch.setenv("LPR_SAMPLES_DIR", samples)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    spec = importlib.util.spec_from_file_location("fetch_samples", os.path.join(ROOT, "scripts", "fetch_samples.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.time.sleep = lambda s: None
    yield mod, samples
    srv.shutdown()


def test_fetch_keeps_free_licences_and_records_attribution(fetcher):
    mod, samples = fetcher
    mod.fetch_commons(n_photos=5, n_videos=2, max_video_mb=10)
    photos = sorted(os.listdir(os.path.join(samples, "photos")))
    videos = sorted(os.listdir(os.path.join(samples, "videos")))
    assert photos == ["KL_07_car_number_plate.jpg"]      # NC licence and SVG rejected
    assert videos == ["Traffic_in_Bangalore.webm"]       # "Chemical traffic light" rejected as unrelated
    rows = {r["filename"]: r for r in csv.DictReader(open(os.path.join(samples, "manifest.csv")))}
    r = rows["KL_07_car_number_plate.jpg"]
    assert r["licence"] == "CC BY 2.0" and r["author"] == "Jane Doe"
    assert r["source_url"].startswith("https://commons.wikimedia.org/wiki/")
    assert r["plate"] == ""                              # never invented


def test_second_run_does_not_duplicate(fetcher):
    mod, samples = fetcher
    mod.fetch_commons(5, 2, 10)
    mod.fetch_commons(5, 2, 10)
    assert len(os.listdir(os.path.join(samples, "photos"))) == 1
    assert len(list(csv.DictReader(open(os.path.join(samples, "manifest.csv"))))) == 2


def test_import_own_files(fetcher, tmp_path):
    mod, samples = fetcher
    (tmp_path / "gate1.jpg").write_bytes(b"\xff\xd8x")
    (tmp_path / "clip.mp4").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("ignored")
    mod.import_dir(str(tmp_path))
    assert os.listdir(os.path.join(samples, "photos")) == ["gate1.jpg"]
    assert os.listdir(os.path.join(samples, "videos")) == ["clip.mp4"]


def test_prune_removes_unrelated_downloads_only(fetcher):
    mod, samples = fetcher
    os.makedirs(os.path.join(samples, "videos"), exist_ok=True)
    open(os.path.join(samples, "videos", "Chemical_traffic_light.webm"), "wb").write(b"x")
    open(os.path.join(samples, "videos", "my_gate.mp4"), "wb").write(b"x")
    mod.save_manifest({
        "Chemical_traffic_light.webm": {"filename": "Chemical_traffic_light.webm",
                                        "source_url": "https://commons.wikimedia.org/wiki/File:Chemical_traffic_light.webm"},
        "my_gate.mp4": {"filename": "my_gate.mp4", "source_url": "own recording"}})
    assert mod.prune() == 1
    assert os.listdir(os.path.join(samples, "videos")) == ["my_gate.mp4"]


def test_tops_up_instead_of_adding_again(fetcher):
    mod, samples = fetcher
    mod.fetch_commons(1, 1, 10)
    mod.fetch_commons(1, 1, 10)      # already at the requested totals
    assert len(os.listdir(os.path.join(samples, "photos"))) == 1
