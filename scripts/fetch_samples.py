#!/usr/bin/env python3
"""Fill samples/ with REAL, openly licensed photos and videos, or import your own.

    python scripts/fetch_samples.py commons            # photos + videos from Wikimedia Commons
    python scripts/fetch_samples.py commons --photos 40 --videos 6
    python scripts/fetch_samples.py import ~/gate-footage   # copy your own photos/videos in

Only files under CC0, public domain, CC BY or CC BY-SA are downloaded. Each one is recorded in
samples/manifest.csv with its source page, author and licence, which the licences require you to
keep. The `plate` column is left empty: fill it in (or use "Set true plate" in the Recognition lab)
for any photo you want scored, because accuracy is only meaningful against a plate a person read.

No third-party packages are needed (urllib only). Needs network access to commons.wikimedia.org and
upload.wikimedia.org.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.environ.get("LPR_SAMPLES_DIR", os.path.join(ROOT, "samples"))
PHOTOS, VIDEOS = os.path.join(SAMPLES, "photos"), os.path.join(SAMPLES, "videos")
MANIFEST = os.path.join(SAMPLES, "manifest.csv")
FIELDS = ["filename", "plate", "condition", "source_url", "author", "licence"]
API = os.environ.get("LPR_COMMONS_API", "https://commons.wikimedia.org/w/api.php")
# Wikimedia asks automated clients to identify themselves; no personal details are sent.
UA = "PlateSense-sample-fetcher/1.0 (academic ANPR capstone; https://github.com/deepanmpc/Capstone)"
# Free licences only. "CC BY-NC", "CC BY-ND", GFDL-only and "fair use" files are rejected.
FREE = re.compile(r"^(cc0|public domain|pd[- ]|cc by(-sa)?( \d\.\d)?(\s|$)|cc-by(-sa)?(-\d\.\d)?(\s|$))", re.I)
PHOTO_EXT = (".jpg", ".jpeg", ".png", ".webp")
VIDEO_EXT = (".mp4", ".webm", ".mov", ".avi", ".mkv", ".ogv")

# Where real Indian vehicles with readable plates are most likely. Categories that do not exist are skipped.
PHOTO_CATEGORIES = [
    "Vehicle registration plates of India",
    "Registration plates of India",
    "High-security registration plates of India",
    "Bharat series registration plates",
    "Automobiles in India",
    "Taxis in India",
    "Auto rickshaws in India",
]
PHOTO_SEARCHES = ["India number plate car", "Indian registration plate", "India licence plate vehicle", "HSRP plate India"]
# Videos: road-traffic categories first, then searches whose titles must also name India or an Indian place.
VIDEO_CATEGORY_SEARCHES = ['incategory:"Videos of road traffic in India"', 'incategory:"Road traffic in India"',
                           'incategory:"Videos of traffic in India"', 'incategory:"Videos of streets in India"']
VIDEO_SEARCHES = ["road traffic India", "street traffic Bangalore", "traffic Mumbai road", "traffic Delhi road",
                  "cars on road India", "highway traffic India", "toll plaza India", "traffic junction Chennai"]

# A title must describe vehicles or roads, and must not be about something else that shares a word with them
# (e.g. "Chemical traffic light", a chemistry demonstration).
RELEVANT = re.compile(r"\b(traffic|road|roads|street|streets|highway|expressway|flyover|junction|intersection|toll|"
                      r"car|cars|vehicle|vehicles|auto[- ]?rickshaws?|rickshaws?|taxis?|cabs?|bus|buses|trucks?|lorry|lorries|"
                      r"scooters?|motorcycles?|motorbikes?|bikes?|two[- ]wheelers?|parking|number plates?|registration plates?|"
                      r"licen[cs]e plates?|hsrp)\b", re.I)
IRRELEVANT = re.compile(r"\b(chemical|chemistry|reaction|experiment|laborator(y|ies)|lab|toy|toys|game|gameplay|animation|"
                        r"animated|cartoon|diagram|map|maps|logo|icon|simulation|simulator|rendering|render|3d|model railway|"
                        r"lego|drawing|painting|sketch|screenshot|font|typeface)\b", re.I)
INDIA = re.compile(r"\b(india|indian|delhi|mumbai|bombay|bangalore|bengaluru|chennai|madras|kolkata|calcutta|hyderabad|"
                   r"pune|kerala|kochi|cochin|goa|jaipur|ahmedabad|lucknow|karnataka|tamil|andhra|telangana|gujarat|"
                   r"maharashtra|punjab|rajasthan|vijayawada|guntur|visakhapatnam|vizag|mysore|mysuru|noida|gurgaon|"
                   r"gurugram|chandigarh|bhopal|indore|patna|varanasi|agra|kanpur|nagpur|surat|coimbatore|madurai|"
                   r"thiruvananthapuram|trivandrum|kozhikode|mangalore|mangaluru|odisha|bhubaneswar|assam|guwahati)\b", re.I)


def title_words(title: str) -> str:
    base = re.sub(r"^File:", "", urllib.parse.unquote(title))
    return re.sub(r"[_\-.]+", " ", os.path.splitext(base)[0])


def relevant(title: str, need_india: bool) -> bool:
    t = title_words(title)
    if IRRELEVANT.search(t) or not RELEVANT.search(t):
        return False
    return bool(INDIA.search(t)) if need_india else True


def _ssl_context():
    """python.org builds on macOS often ship without root certificates; use certifi's bundle when present."""
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


SSL = _ssl_context()


def _open(req: urllib.request.Request, timeout: int):
    if req.full_url.startswith("https://"):
        return urllib.request.urlopen(req, timeout=timeout, context=SSL)
    return urllib.request.urlopen(req, timeout=timeout)


def get(params: dict, attempts: int = 4, timeout: int = 40) -> dict:
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json", "formatversion": "2"})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(attempts):
        try:
            with _open(req, timeout) as r:
                return json.load(r)
        except Exception as e:  # network hiccup or rate limit: back off
            if attempt == attempts - 1:
                raise
            print(f"  retry after error: {e}", file=sys.stderr)
            time.sleep(2 ** attempt)
    return {}


def plain(s: str | None) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def file_infos(generator: dict, want_video: bool, width: int = 1600, max_pages: int = 2) -> list[dict]:
    params = {"action": "query", "prop": "imageinfo", "iiprop": "url|mime|size|extmetadata",
              "iiextmetadatafilter": "LicenseShortName|Artist|Credit", **generator}
    if not want_video:
        params["iiurlwidth"] = width
    out, cont, pages = [], {}, 0
    while True:
        pages += 1
        try:
            data = get({**params, **cont})
        except Exception as e:
            print(f"  query failed ({e}); skipping", file=sys.stderr)
            return out
        for page in (data.get("query") or {}).get("pages", []):
            ii = (page.get("imageinfo") or [None])[0]
            if not ii:
                continue
            meta = ii.get("extmetadata") or {}
            out.append({"title": page["title"], "mime": ii.get("mime", ""), "size": ii.get("size", 0),
                        "url": ii.get("thumburl") or ii.get("url"), "orig": ii.get("url"),
                        "page": ii.get("descriptionurl"), "licence": plain((meta.get("LicenseShortName") or {}).get("value")),
                        "author": plain((meta.get("Artist") or {}).get("value")) or plain((meta.get("Credit") or {}).get("value"))})
        cont = data.get("continue") or {}
        if not cont or pages >= max_pages:
            return out


def safe_name(title: str, ext: str) -> str:
    base = re.sub(r"^File:", "", title)
    base = os.path.splitext(base)[0]
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("_")[:80]
    return f"{base}{ext}"


def load_manifest() -> dict[str, dict]:
    if not os.path.exists(MANIFEST):
        return {}
    with open(MANIFEST, newline="", encoding="utf-8-sig") as f:
        return {r["filename"]: r for r in csv.DictReader(f)}


def save_manifest(rows: dict[str, dict]) -> None:
    os.makedirs(SAMPLES, exist_ok=True)
    with open(MANIFEST, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for name in sorted(rows):
            w.writerow({k: rows[name].get(k, "") for k in FIELDS})


def download(url: str, dest: str, max_bytes: int) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    tmp = dest + ".part"
    with _open(req, 120) as r, open(tmp, "wb") as f:
        total = 0
        while chunk := r.read(1 << 16):
            total += len(chunk)
            if total > max_bytes:
                f.close(); os.remove(tmp)
                return False
            f.write(chunk)
    os.replace(tmp, dest)
    return True


def fetch_commons(n_photos: int, n_videos: int, max_video_mb: int) -> None:
    try:   # fail fast when there is no route to Commons, instead of retrying every query
        get({"action": "query", "meta": "siteinfo"}, attempts=1, timeout=12)
    except Exception as e:
        print(f"Cannot reach Wikimedia Commons ({e}).", file=sys.stderr)
        sys.exit(2)
    os.makedirs(PHOTOS, exist_ok=True); os.makedirs(VIDEOS, exist_ok=True)
    rows = load_manifest()
    seen = {r.get("source_url") for r in rows.values()}
    # top up to the requested totals instead of adding the full amount on every run
    have_p = len([f for f in os.listdir(PHOTOS) if f.lower().endswith(PHOTO_EXT)])
    have_v = len([f for f in os.listdir(VIDEOS) if f.lower().endswith(VIDEO_EXT)])
    n_photos, n_videos = max(0, n_photos - have_p), max(0, n_videos - have_v)
    if not n_photos and not n_videos:
        print(f"Already have {have_p} photos and {have_v} videos; nothing to download.")
        return

    def take(cands: list[dict], folder: str, limit: int, video: bool) -> int:
        got = 0
        for c in cands:
            if got >= limit:
                break
            if c["page"] in seen or not FREE.match(c["licence"] or ""):
                continue
            if not relevant(c["title"], c.get("need_india", True)):
                continue
            if video and (not c["mime"].startswith("video/") or c["size"] > max_video_mb * 1e6):
                continue
            if not video and c["mime"] not in ("image/jpeg", "image/png", "image/webp"):
                continue
            ext = os.path.splitext(urllib.parse.urlparse(c["url"]).path)[1].lower() or (".webm" if video else ".jpg")
            name = safe_name(c["title"], ext)
            dest = os.path.join(folder, name)
            try:
                ok = download(c["url"], dest, int(max_video_mb * 1e6) if video else 25_000_000)
            except Exception as e:
                print(f"  skip {name}: {e}", file=sys.stderr)
                continue
            if not ok:
                continue
            rows[name] = {"filename": name, "plate": "", "condition": "", "source_url": c["page"],
                          "author": c["author"][:200], "licence": c["licence"]}
            seen.add(c["page"])
            got += 1
            print(f"  + {name}  [{c['licence']}]")
            time.sleep(0.3)   # be polite to Wikimedia
        return got

    print("Photos")
    cands: list[dict] = []
    for cat in PHOTO_CATEGORIES:   # Indian categories: the place is known, the title still has to show vehicles
        cands += [dict(c, need_india=False) for c in
                  file_infos({"generator": "categorymembers", "gcmtitle": f"Category:{cat}", "gcmtype": "file", "gcmlimit": 50}, False)]
    for q in PHOTO_SEARCHES:
        cands += file_infos({"generator": "search", "gsrnamespace": 6, "gsrsearch": f"{q} filetype:bitmap", "gsrlimit": 50}, False)
    n_p = take(cands, PHOTOS, n_photos, False)

    print("Videos")
    cands = []
    for q in VIDEO_CATEGORY_SEARCHES:
        cands += [dict(c, need_india=False) for c in
                  file_infos({"generator": "search", "gsrnamespace": 6, "gsrsearch": f"{q} filetype:video", "gsrlimit": 30}, True)]
    for q in VIDEO_SEARCHES:
        cands += file_infos({"generator": "search", "gsrnamespace": 6, "gsrsearch": f"{q} filetype:video", "gsrlimit": 30}, True)
    n_v = take(cands, VIDEOS, n_videos, True)
    save_manifest(rows)
    print(f"\nAdded {n_p} photos and {n_v} videos. Attribution is in {os.path.relpath(MANIFEST, ROOT)}.")
    print("Not every result will show a readable plate: look through samples/photos, delete the ones that don't,")
    print("and fill in the `plate` column for the ones you want scored.")


def prune() -> int:
    """Remove earlier Commons downloads whose title fails the relevance check. Your own files are never touched."""
    rows = load_manifest()
    removed = 0
    for name, r in list(rows.items()):
        src = r.get("source_url") or ""
        if "commons.wikimedia.org" not in src:
            continue
        title = src.rsplit("/", 1)[-1]
        if relevant(title, need_india=False):
            continue
        for folder in (PHOTOS, VIDEOS):
            path = os.path.join(folder, name)
            if os.path.exists(path):
                os.remove(path)
        del rows[name]
        removed += 1
        print(f"  - removed {name} (not road or vehicle footage)")
    if removed:
        save_manifest(rows)
    return removed


def import_dir(src: str) -> None:
    os.makedirs(PHOTOS, exist_ok=True); os.makedirs(VIDEOS, exist_ok=True)
    rows = load_manifest()
    n = 0
    for dirpath, _, files in os.walk(os.path.expanduser(src)):
        for f in sorted(files):
            ext = os.path.splitext(f)[1].lower()
            dest = PHOTOS if ext in PHOTO_EXT else VIDEOS if ext in VIDEO_EXT else None
            if not dest:
                continue
            shutil.copy2(os.path.join(dirpath, f), os.path.join(dest, f))
            rows.setdefault(f, {"filename": f, "plate": "", "condition": "", "source_url": "own recording", "author": "", "licence": "own"})
            n += 1
            print(f"  + {f}")
    save_manifest(rows)
    print(f"Imported {n} files. Fill in the `plate` column of samples/manifest.csv to score them.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("commons", help="download openly licensed media from Wikimedia Commons")
    c.add_argument("--photos", type=int, default=30)
    c.add_argument("--videos", type=int, default=5)
    c.add_argument("--max-video-mb", type=int, default=60)
    i = sub.add_parser("import", help="copy your own photos/videos into samples/")
    i.add_argument("folder")
    sub.add_parser("prune", help="remove earlier downloads that are not road or vehicle footage")
    a = ap.parse_args()
    if a.cmd == "commons":
        fetch_commons(a.photos, a.videos, a.max_video_mb)
    elif a.cmd == "prune":
        n = prune()
        print(f"Removed {n} unrelated file{'s' if n != 1 else ''}." if n else "All downloaded samples look relevant.")
    else:
        import_dir(a.folder)


if __name__ == "__main__":
    main()
