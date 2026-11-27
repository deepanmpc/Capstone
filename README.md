# PlateSense — Hybrid OCR-VLM License Plate Recognition

Capstone implementation of **"Hybrid OCR-VLM Based License Plate Recognition System"**
(KL University · Cluster A Software Systems Engineering · AI Systems for Visual Intelligence).

Camera video or images go in. A lightweight OCR reads clear plates on a **fast path**. A frame is escalated to a
**vision-language fallback** (Baidu Unlimited-OCR served by vLLM on the GPU node) only when the OCR confidence is
low, the text breaks the **Indian registration grammar**, or frames of the same vehicle disagree. Readings are
**fused across frames** and every pass is stored with **hash-verified evidence** on a searchable, role-based dashboard.

```
Camera/RTSP/video ─▶ Detect plate ─▶ Track (ByteTrack-style) ─▶ Crop · rectify · enhance ─▶ Primary OCR (PP-OCR)
                                                                                            │
                                     ┌──────────── valid ∧ conf ≥ τ ∧ consistent ───────────┤
                                     ▼                                                      ▼ otherwise
                                 Fast path                                     Fallback reader (VLM / local)
                                     └────────────── Multi-frame fusion (weighted vote) ◀───┘
                                                              │
                                     Event store (SQLite/PostgreSQL + SHA-256 crops) ─▶ REST API + WebSocket ─▶ Dashboard
```

## What's in the box

| Area | Where | Notes |
|---|---|---|
| Indian plate grammar + position-aware correction | `lpr/grammar.py` | Standard, Delhi category letter, BH series; strict HSRP mode; never invents a plate |
| Plate detection | `lpr/detect.py` | YOLOv8 if `ultralytics` + weights are present, otherwise a training-free colour + PP-OCR-DB proposer |
| Crop, 4-point rectification, CLAHE/unsharp/bilateral, two-row split | `lpr/prep.py` | |
| Primary OCR | `lpr/ocr.py` | RapidOCR (PaddleOCR PP-OCR in ONNX, CPU / Apple Silicon), native PaddleOCR or Tesseract; per-character confidence |
| Router (grammar · low_conf · disagree · corrected) | `lpr/router.py` | Report Listing 5.3 + two safety additions (see below) |
| Fallback client + circuit breaker | `lpr/fallback.py` | OpenAI-compatible (vLLM / Ollama / LM Studio) with log-prob confidence; or a local multi-view re-reader when no GPU |
| Tracker + direction | `lpr/tracker.py` | Two-stage ByteTrack-style association with motion prediction |
| Fusion | `lpr/fusion.py` | Confidence-weighted per-character vote (report §4.3.2) |
| Synthetic HSRP data (D3) | `lpr/synth.py` | Day / night / blur / oblique / two-row / dirty scenes and video passes |
| Evaluation harness | `lpr/evaluate.py` | A1–A5 ablation, per-condition EM, τ sweep, route reasons, error list |
| API | `api/` | FastAPI `/api/v1`, OpenAPI at `/api/docs`, RFC 9457 errors, WebSocket `/api/v1/stream`, Prometheus `/metrics` |
| Store | `store/models.py` | `plate_event v1.0` schema, readings, reviews, watchlist, alerts, hash-chained audit log |
| Dashboard | `web/` | React 18 + TypeScript + Tailwind, dark & light themes, keyboard review, responsive |

### Dashboard pages
**Overview** (KPIs, decisions per day, escalation reasons, traffic heatmap, health) · **Live gate** (camera feed with
boxes, live event feed, large-text mode, alert sound) · **Search events** (partial plate, time, camera, status, CSV) ·
**Event evidence drawer** (crop with SHA-256 check, rectified/enhanced images, decision path, per-character confidence,
fusion shares, per-frame readings, review history, lineage, erasure) · **Recognition lab** (upload an image/video or a
generated sample and watch every pipeline stage) · **Review queue** (A = confirm, C = correct, J/K = navigate) ·
**Watchlist & alerts** · **Reports** (repeat visits, plate profile) · **Model evaluation** · **Settings** (thresholds,
fallback provider + connection test, cameras incl. RTSP, users, retention, demo data) · **Audit log** (chain verification).

## Run it

### One command
Needs **Python 3.10 to 3.13** (3.11 or 3.12 recommended, they get the PP-OCRv4 models) and **Node.js 18+**.
```bash
./run.sh
```
On the first run it creates `.venv`, installs the Python and npm packages (skipped later unless the lockfiles
change), downloads openly licensed real photos and videos into `samples/` if that folder is empty, then starts the
backend on :8000 and the dashboard on :5173. Ctrl+C stops everything it started.

| Command | What it does |
|---|---|
| `./run.sh` | install if needed, fetch sample media, and, if Ollama is installed, download, start, warm up and test the vision-language model (`qwen2.5vl:3b`, about 3 GB); then start backend + dashboard at http://localhost:5173 |
| `./run.sh vlm` | the same, but stop with an explanation if the model cannot be set up |
| `./run.sh model` | only set up and test the model, then exit (the Ollama server keeps running) |
| `./run.sh prod` | build the dashboard and serve everything from the backend at http://localhost:8000 (`WITH_VLM=1` adds the model) |
| `./run.sh samples` | top up photos and videos from Wikimedia Commons (road and vehicle footage only; unrelated files are removed) |
| `./run.sh import DIR` | copy your own photos and videos (for example campus gate footage) into `samples/` |
| `./run.sh install` | install or update dependencies only |
| `./run.sh test` | run the test suite |
| `./run.sh clean` | remove `.venv`, `web/node_modules` and `web/dist` (keeps `data/` and `samples/`) |

Options: `BACKEND_PORT=8010 FRONTEND_PORT=5180`, `PYTHON=python3.11`, `FETCH_SAMPLES=0` (no download),
`SAMPLE_PHOTOS=30 SAMPLE_VIDEOS=5`, `WITH_VLM=0` (skip the model), `VLM_MODEL=...`, `VLM_FALLBACK=1` (also use the model as the fallback plate
reader), `AUTOSTART_SIM=1` (start the demo camera), `FORCE_INSTALL=1`. `./run.sh help` lists them.

The model needs Ollama 0.7 or newer (`brew install ollama` or `brew upgrade ollama` on macOS). Without Ollama the
assistant uses its offline parser, and `./run.sh vlm` explains how to install it.

**Deleting records**: administrators can delete one pass (bin icon on its row in Search passes, or Erase in the
evidence view) or several at once (tick them, then Delete selected). A reason is required; the audit log keeps it,
without the plate text.

### Manual setup
```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
(cd web && npm ci && npm run build)
uvicorn api.main:app --port 8000
```
Sign in with `admin / admin123` (also `operator / operator123`, `viewer / viewer123` —
change them in Settings → Users or with `LPR_ADMIN_PASSWORD` etc. before any pilot).

Then: **Live gate → Start stream** runs the built-in camera simulator; **Settings → Data & system → Seed demo data**
fills two weeks of history by running the real pipeline on synthetic plates; **Recognition lab** shows each step.


### Docker
```bash
docker compose up -d --build
```
With the GPU fallback on the lab node (NVIDIA ≥ 16 GB, bf16): `docker compose --profile gpu up -d`.

### Connecting the VLM fallback
Settings → Fallback → *OpenAI-compatible VLM*, then **Save & test**.

* **Lab GPU node (report design):** vLLM serving `baidu/Unlimited-OCR` → base URL `http://<gpu-node>:8000/v1`.
* **Laptop:** any small vision model behind an OpenAI-compatible server, e.g. Ollama at `http://localhost:11434/v1`.
  An 8 GB unified-memory Mac cannot hold a 3B-class VLM in BF16 next to the OS; use a 4-bit quantised model locally
  and keep Unlimited-OCR on the GPU node.
* **No GPU at all:** the default *local multi-view re-reader* keeps the hybrid pipeline working end-to-end (it re-reads
  the crop under several transforms and votes). It is **not** a VLM and every event says which reader was used.

### Ask in plain language
**Ask the records** answers questions about the stored passes. Three kinds of question:

* **Searches over every column**: plate (full or partial), state (several at once: *"any TN or MP vehicles on
  27th November?"*), date and time of day, camera, entering or leaving, decision, source (primary OCR, VLM, local
  re-reader, fused frames, operator), confidence (*"below 80%"*), escalation reason (*"format violations"*), valid or
  invalid format, frames fused and reviewer (*"reviewed by admin"*).
* **Statistics**: *"Which state comes most this week?"*, *"busiest hour today"*, *"passes per camera"*,
  *"average confidence by source"*, *"top 5 plates this month"*, *"entries vs exits"*.
* **Anything else**: *"Summarise today"*, *"anything unusual?"*. The app builds a fact sheet from the database
  (totals, breakdowns, busiest hours, frequent vehicles, latest passes); with a model connected, the model writes
  the answer from that sheet only, and the sheet is shown under the answer.

The question is turned into a validated search; the database answers it and the reply is written from the
returned rows, so nothing is invented. Each answer shows how it was understood. When a model is connected, every
field it proposes must be backed by words in the question (small models tend to fill in filters nobody asked for);
unsupported fields are dropped. **Search passes** has the same parser in its *Describe what you are looking for*
box, which fills the filters for you.

* **Offline parser** (default without Ollama): no model needed; understands all of the above.
* **Vision-language model**: set up automatically by `./run.sh` when Ollama is installed, or in Settings,
  Assistant. It also answers **Ask about this image** on evidence crops and sample photos.
* **Watch rules**: *"Alert me when a Delhi vehicle enters after 10 pm"* proposes a rule; once saved, every new
  pass is checked and a match raises an alert on the Watchlist page.

### Real photos and videos (sample library)
`samples/photos` feeds the Recognition lab's **Real photos** tab (read one, or **Test all photos** for a scored run);
`samples/videos` feeds the **Entry gate (recorded clips)** camera, which plays every clip at real speed like a live
camera. The synthetic camera stays available as **Demo: synthetic plates**. Fill the folders with openly licensed
media (attribution is written to `samples/manifest.csv`) or with your own recordings:
```bash
python scripts/fetch_samples.py commons --photos 30 --videos 5
```
```bash
python scripts/fetch_samples.py import ~/gate-footage
```
Record the true plate for a photo with **Set true plate** (or the `plate` column) so reads can be scored. See `samples/README.md`.

### Real cameras
Settings → Cameras → add `kind = rtsp`, `source = rtsp://user:pass@ip:554/Streaming/Channels/101` (credentials are
never echoed back), set the entry/exit line position, then Start on the Live page. Reconnect uses exponential back-off ≤ 10 s.

### Plate detector weights
Train/fine-tune YOLOv8n on your plate boxes, `pip install ultralytics`, and start with
`LPR_PLATE_WEIGHTS=/path/plate.pt`. Ultralytics is AGPL-3.0 — check the licence obligations for your release.

## Tests
```bash
pytest -q        # 100 tests: grammar, router, fusion, fallback, tracker, pipeline, API/RBAC/audit, samples, assistant
```

## Design decisions beyond the report
* **`corrected` route** — a valid mark that needed ≥ 2 look-alike substitutions is escalated, addressing the
  "valid-but-wrong correction" error class in report Table 7.6.
* **Dual-read consistency check** (switchable) — on the fast path a second, segmented OCR read must agree. It catches
  confidently *dropped* characters (CTC collapsing `JJ` → `J`) that still parse as valid marks. On one synthetic set
  (60 images, seed 42) it cut A4 silent errors from 1.7 % to 0 % but raised the fallback rate from 33 % to 48 %;
  another synthetic run still showed 4.2 %, so treat it as a lever to tune on real data, not a solved problem.
* **Strict HSRP grammar** (switchable) — 2-digit RTO and 4-digit number; rejects fragments such as `GJ80`.
* **One event per pass** — fragment tracks are discarded and same-plate tracks within 8 s are merged.

## About the numbers in the report
The pipeline, tests and dashboard here are real; the figures in the draft report (e.g. 93.6 % EM on 1688 crops) must
be produced from **your** frozen held-out set. Use **Model evaluation → Upload ZIP** (`labels.csv`: `filename,plate[,condition]`)
to generate the A1–A5 table, per-condition accuracy and τ sweep, then copy them into Chapter 7. See `docs/EVALUATION.md`.

More: `docs/TRACEABILITY.md` maps each REQ-ID in the report to code and tests.

## Screenshots
| | |
|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Live gate](docs/screenshots/live.png) |
| ![Recognition lab](docs/screenshots/recognition-lab.png) | ![Model evaluation](docs/screenshots/evaluation.png) |
