#!/usr/bin/env bash
# =============================================================================================
#  PlateSense - Hybrid OCR-VLM License Plate Recognition
#  One script to install everything and start the backend + frontend.
#
#  Usage:
#    ./run.sh              install (if needed), fetch real sample photos/videos, set up the local vision-language
#                          model when Ollama is installed (download, start, warm up, test), start backend + frontend
#    ./run.sh vlm          same, but stop with an explanation if the model cannot be set up
#    ./run.sh prod         build the dashboard and serve everything from the backend on one port (add WITH_VLM=1 for the model)
#    ./run.sh samples      top up openly licensed photos/videos from Wikimedia Commons into samples/
#    ./run.sh model        only set up and test the Ollama model, then exit
#    ./run.sh import DIR   copy your own photos/videos (e.g. campus gate footage) into samples/
#    ./run.sh install      only install / update dependencies
#    ./run.sh test         run the test suite
#    ./run.sh clean        remove .venv, web/node_modules and web/dist (keeps data/ and samples/)
#
#  Options (environment variables):
#    BACKEND_PORT=8000  FRONTEND_PORT=5173   ports
#    PYTHON=python3.11                      interpreter to use (3.10 - 3.13; 3.11/3.12 recommended)
#    LPR_DATA_DIR=./data                    database, evidence crops and settings
#    FETCH_SAMPLES=0                        do not download sample media on first run
#    SAMPLE_PHOTOS=30  SAMPLE_VIDEOS=5      how many to download
#    WITH_VLM=0                             skip the vision-language model even if Ollama is installed
#    VLM_MODEL=qwen2.5vl:3b                 Ollama model (about 3 GB; fits an 8 GB Mac)
#    VLM_FALLBACK=1                         also use that model as the fallback plate reader
#    AUTOSTART_SIM=1                        start the demo (synthetic) camera on launch
#    FORCE_INSTALL=1                        reinstall dependencies even if nothing changed
#
#  Works on macOS (incl. Apple Silicon, bash 3.2) and Linux.
# =============================================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

MODE="${1:-dev}"
ARG2="${2:-}"
if [ "$MODE" = "vlm" ]; then MODE="dev"; WITH_VLM=1; fi
WITH_VLM="${WITH_VLM:-auto}"     # auto: use Ollama when it is installed
VLM_MODEL="${VLM_MODEL:-qwen2.5vl:3b}"
OLLAMA_URL="http://127.0.0.1:11434"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
VENV="$ROOT/.venv"
WEB="$ROOT/web"
export LPR_DATA_DIR="${LPR_DATA_DIR:-$ROOT/data}"

# ---------------------------------------------------------------------------------- output helpers
if [ -t 1 ]; then B=$'\033[1m'; G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; C=$'\033[36m'; N=$'\033[0m'
else B=""; G=""; Y=""; R=""; C=""; N=""; fi
step() { printf '%s==>%s %s%s%s\n' "$C" "$N" "$B" "$*" "$N"; }
ok()   { printf '  %s✓%s %s\n' "$G" "$N" "$*"; }
warn() { printf '  %s!%s %s\n' "$Y" "$N" "$*"; }
die()  { printf '%sError:%s %s\n' "$R" "$N" "$*" >&2; exit 1; }

hash_of() {  # portable sha256 of one or more files
  if command -v sha256sum >/dev/null 2>&1; then cat "$@" | sha256sum | cut -d' ' -f1
  else cat "$@" | shasum -a 256 | cut -d' ' -f1; fi
}

# ---------------------------------------------------------------------------------- prerequisites
find_python() {
  local cands="${PYTHON:-} python3.12 python3.11 python3.13 python3.10 python3 python"
  local p
  for p in $cands; do
    [ -z "$p" ] && continue
    if command -v "$p" >/dev/null 2>&1 &&
       "$p" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

check_prereqs() {
  step "Checking prerequisites"
  PY="$(find_python)" || die "Python 3.10-3.13 not found. Install Python 3.11 or 3.12:
    macOS:  brew install python@3.12
    Ubuntu: sudo apt install python3.12 python3.12-venv"
  ok "Python: $("$PY" --version 2>&1) ($PY)"
  local minor; minor="$("$PY" -c 'import sys; print(sys.version_info[1])')"
  if [ "$minor" -ge 13 ]; then
    warn "Python 3.13 gets the older PP-OCRv3 OCR models; 3.11/3.12 get PP-OCRv4 (more accurate)."
  fi
  if ! "$PY" -c 'import venv, ensurepip' >/dev/null 2>&1; then
    die "The venv module is missing. On Ubuntu/Debian: sudo apt install python3-venv (or python3.X-venv)"
  fi

  if [ "$MODE" != "test" ]; then
    command -v node >/dev/null 2>&1 || die "Node.js 18+ not found. Install it:
    macOS:  brew install node
    Ubuntu: https://nodejs.org (or: curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash - && sudo apt install nodejs)"
    command -v npm >/dev/null 2>&1 || die "npm not found (it ships with Node.js)."
    local nmaj; nmaj="$(node -p 'process.versions.node.split(".")[0]')"
    [ "$nmaj" -ge 18 ] || die "Node.js $(node --version) is too old - need 18 or newer."
    ok "Node: $(node --version), npm $(npm --version)"
  fi
}

# ---------------------------------------------------------------------------------- installation
install_backend() {
  step "Backend dependencies (Python virtualenv in .venv)"
  if [ ! -x "$VENV/bin/python" ]; then
    "$PY" -m venv "$VENV" || die "could not create virtualenv"
    ok "created .venv"
  fi
  local stamp="$VENV/.requirements.sha256" want
  want="$(hash_of requirements.txt requirements-dev.txt)"
  if [ "${FORCE_INSTALL:-0}" = "1" ] || [ ! -f "$stamp" ] || [ "$(cat "$stamp")" != "$want" ]; then
    "$VENV/bin/python" -m pip install --upgrade pip --quiet
    "$VENV/bin/python" -m pip install -r requirements-dev.txt || die "pip install failed (see messages above)"
    echo "$want" > "$stamp"
    ok "installed Python packages"
  else
    ok "Python packages up to date"
  fi
  "$VENV/bin/python" -c 'import fastapi, cv2, rapidocr_onnxruntime, sqlalchemy, argon2' 2>/dev/null \
    || die "Python packages did not import correctly - rerun with FORCE_INSTALL=1 ./run.sh"
}

install_frontend() {
  step "Frontend dependencies (web/node_modules)"
  local stamp="$WEB/node_modules/.lock.sha256" want
  want="$(hash_of "$WEB/package.json" "$WEB/package-lock.json")"
  if [ "${FORCE_INSTALL:-0}" = "1" ] || [ ! -f "$stamp" ] || [ "$(cat "$stamp")" != "$want" ]; then
    (cd "$WEB" && npm ci --no-audit --no-fund) || die "npm ci failed (see messages above)"
    echo "$want" > "$stamp"
    ok "installed npm packages"
  else
    ok "npm packages up to date"
  fi
}

build_frontend() {
  step "Building the dashboard (web/dist)"
  (cd "$WEB" && npm run build --silent) || die "dashboard build failed"
  ok "built web/dist"
}

# ---------------------------------------------------------------------------------- sample media
count_media() {  # count_media DIR ext1 ext2 ...
  local dir="$1"; shift
  local n=0 f ext
  [ -d "$dir" ] || { echo 0; return; }
  for f in "$dir"/*; do
    [ -f "$f" ] || continue
    ext="$(printf '%s' "${f##*.}" | tr '[:upper:]' '[:lower:]')"
    for e in "$@"; do [ "$ext" = "$e" ] && n=$((n + 1)); done
  done
  echo "$n"
}

sample_counts() {
  N_PHOTOS="$(count_media "$ROOT/samples/photos" jpg jpeg png webp bmp)"
  N_VIDEOS="$(count_media "$ROOT/samples/videos" mp4 webm mov avi mkv ogv)"
}

fetch_samples() {
  step "Downloading openly licensed photos and videos (Wikimedia Commons)"
  if "$VENV/bin/python" scripts/fetch_samples.py commons --photos "${SAMPLE_PHOTOS:-30}" --videos "${SAMPLE_VIDEOS:-5}"; then
    ok "attribution written to samples/manifest.csv"
  else
    warn "download did not finish (no network, or Commons unreachable). The app still runs; retry with ./run.sh samples"
  fi
}

ensure_samples() {
  # drop earlier downloads that are not road or vehicle footage (your own files are never touched)
  "$VENV/bin/python" scripts/fetch_samples.py prune | sed 's/^/  /' || true
  sample_counts
  if { [ "$N_PHOTOS" -eq 0 ] || [ "$N_VIDEOS" -eq 0 ]; } && [ "${FETCH_SAMPLES:-1}" != "0" ]; then
    fetch_samples
    sample_counts
  fi
  step "Sample library"
  ok "$N_PHOTOS photos in samples/photos, $N_VIDEOS videos in samples/videos"
  if [ "$N_PHOTOS" -gt 0 ]; then
    warn "check the photos: some downloads may not show a readable plate. Set the true plate in the Recognition lab to score them"
  fi
}

# ---------------------------------------------------------------------------------- vision-language model (optional)
ollama_up() { curl -s -m 2 "$OLLAMA_URL/api/tags" >/dev/null 2>&1; }

vlm_fail() {   # vlm_fail MESSAGE: in "vlm" mode stop, otherwise fall back to the offline parser
  warn "$1"
  if [ "$WITH_VLM" = "1" ]; then die "the vision-language model could not be set up (see above)"; fi
  warn "continuing with the offline parser for Ask the records"
}

version_ge() {  # version_ge A B: true when A >= B (dotted numbers)
  [ "$(printf '%s\n%s\n' "$2" "$1" | sort -t. -k1,1n -k2,2n -k3,3n | head -n1)" = "$2" ]
}

setup_vlm() {
  [ "$WITH_VLM" = "0" ] && return 0
  if ! command -v ollama >/dev/null 2>&1; then
    if [ "$WITH_VLM" = "1" ]; then
      warn "Ollama is not installed. macOS: brew install ollama (or https://ollama.com/download). Linux: curl -fsSL https://ollama.com/install.sh | sh"
      die "install Ollama, then run ./run.sh again"
    fi
    return 0
  fi
  step "Vision-language model ($VLM_MODEL via Ollama)"
  local ver
  ver="$(ollama --version 2>/dev/null | grep -Eo '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n1 || true)"
  if [ -n "$ver" ] && ! version_ge "$ver" "0.7.0"; then
    vlm_fail "Ollama $ver is too old for vision models (needs 0.7.0 or newer). Update it: brew upgrade ollama"
    return 0
  fi
  if ! ollama_up; then
    OLLAMA_KEEP_ALIVE="${OLLAMA_KEEP_ALIVE:-30m}" ollama serve >/dev/null 2>&1 &
    OLLAMA_PID=$!
    PIDS="$PIDS $OLLAMA_PID"
    local i
    for i in $(seq 1 30); do ollama_up && break; sleep 1; done
    if ! ollama_up; then vlm_fail "could not start 'ollama serve'"; return 0; fi
    ok "started the Ollama server"
  else
    ok "Ollama server already running${ver:+ (version $ver)}"
  fi
  if ! ollama list 2>/dev/null | awk 'NR>1 {print $1}' | grep -qx "$VLM_MODEL"; then
    ok "downloading $VLM_MODEL (first time only, about 3 GB)"
    if ! ollama pull "$VLM_MODEL"; then vlm_fail "could not download $VLM_MODEL"; return 0; fi
  fi
  ok "model $VLM_MODEL is installed; loading it and sending a test question"
  # Warm the model into memory (kept for 30 min), then ask one question through the OpenAI-compatible
  # endpoint the app itself uses, so a broken setup shows up here instead of on the first question.
  if ! "$VENV/bin/python" - "$OLLAMA_URL" "$VLM_MODEL" <<'PY'
import json, sys, time, urllib.request
base, model = sys.argv[1], sys.argv[2]
def post(path, body, timeout):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)
t = time.time()
post("/api/generate", {"model": model, "prompt": "Reply with OK.", "stream": False, "keep_alive": "30m"}, 300)
loaded = time.time() - t
t = time.time()
r = post("/v1/chat/completions", {"model": model, "temperature": 0, "max_tokens": 40, "messages": [
    {"role": "user", "content": "In one short sentence: what is a vehicle registration plate?"}]}, 120)
answer = (r["choices"][0]["message"]["content"] or "").strip().replace("\n", " ")
print(f"  model loaded in {loaded:.0f} s; test answer in {time.time() - t:.1f} s: {answer[:110]}")
sys.exit(0 if answer else 1)
PY
  then
    vlm_fail "$VLM_MODEL did not answer the test question"
    return 0
  fi
  export LPR_ASSISTANT_PROVIDER=openai_compatible LPR_ASSISTANT_URL="$OLLAMA_URL/v1" LPR_ASSISTANT_MODEL="$VLM_MODEL"
  ok "assistant connected: Ask the records and Ask about this image now use $VLM_MODEL"
  if [ "${VLM_FALLBACK:-0}" = "1" ]; then
    export LPR_FALLBACK_PROVIDER=openai_compatible LPR_VLM_URL="$OLLAMA_URL/v1" LPR_VLM_MODEL="$VLM_MODEL"
    ok "fallback plate reader also uses $VLM_MODEL"
  fi
}

# ---------------------------------------------------------------------------------- process control
port_free() {
  "$VENV/bin/python" - "$1" <<'PY'
import socket, sys
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # ignore TIME_WAIT from a just-stopped server
try:
    s.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
}

wait_for_backend() {
  local i
  for i in $(seq 1 90); do
    if "$VENV/bin/python" -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:$BACKEND_PORT/api/v1/health', timeout=2)" 2>/dev/null; then
      return 0
    fi
    if [ -n "${BACK_PID:-}" ] && ! kill -0 "$BACK_PID" 2>/dev/null; then
      return 1
    fi
    sleep 1
  done
  return 1
}

PIDS=""
cleanup() {
  trap - INT TERM EXIT
  if [ -n "$PIDS" ]; then
    printf '\n'; step "Stopping"
    # shellcheck disable=SC2086
    kill $PIDS 2>/dev/null || true
    wait 2>/dev/null || true
    ok "backend and frontend stopped"
  fi
}

start_backend() {
  local reload="$1"
  port_free "$BACKEND_PORT" || die "port $BACKEND_PORT is already in use - stop that process or run BACKEND_PORT=8010 ./run.sh"
  mkdir -p "$LPR_DATA_DIR"
  export LPR_CORS="http://localhost:$FRONTEND_PORT,http://127.0.0.1:$FRONTEND_PORT"
  if [ "${AUTOSTART_SIM:-0}" = "1" ]; then export LPR_AUTOSTART_SIM=1; fi
  step "Starting backend on :$BACKEND_PORT"
  local args="api.main:app --host 0.0.0.0 --port $BACKEND_PORT"
  if [ "$reload" = "1" ]; then
    args="$args --reload --reload-dir lpr --reload-dir api --reload-dir store"
  fi
  # shellcheck disable=SC2086
  "$VENV/bin/python" -m uvicorn $args &
  BACK_PID=$!
  PIDS="$PIDS $BACK_PID"
  wait_for_backend || die "backend did not start - see the messages above"
  ok "backend ready (first start also loads the OCR models)"
}

start_frontend() {
  port_free "$FRONTEND_PORT" || die "port $FRONTEND_PORT is already in use - run FRONTEND_PORT=5180 ./run.sh"
  step "Starting frontend dev server on :$FRONTEND_PORT"
  (cd "$WEB" && LPR_API_PORT="$BACKEND_PORT" LPR_WEB_PORT="$FRONTEND_PORT" \
     exec node node_modules/vite/bin/vite.js --host 0.0.0.0 --clearScreen false) &
  PIDS="$PIDS $!"
  sleep 2
}

banner() {
  local url="$1"
  local assist="offline parser (./run.sh vlm adds a vision-language model)"
  if [ -n "${LPR_ASSISTANT_MODEL:-}" ]; then assist="$LPR_ASSISTANT_MODEL via Ollama"; fi
  cat <<EOF

${G}${B}PlateSense is running${N}
  Dashboard     ${B}$url${N}
  API docs      http://localhost:$BACKEND_PORT/api/docs
  Metrics       http://localhost:$BACKEND_PORT/metrics
  Data folder   $LPR_DATA_DIR

  Sign in       admin / admin123   ·   operator / operator123   ·   viewer / viewer123
                (change these in Settings -> Users before any real pilot)

  Samples       $N_PHOTOS photos, $N_VIDEOS videos in samples/
  Assistant     $assist

  Try it        Live camera -> Entry gate (recorded clips) -> Start stream
                Recognition lab -> Real photos -> Test all photos
                Ask the records -> "Vehicles seen more than 3 times in the last 7 days"

  Press ${B}Ctrl+C${N} to stop.
EOF
}

# ---------------------------------------------------------------------------------- modes
case "$MODE" in
  install)
    check_prereqs; install_backend; install_frontend
    ok "Done. Start with ./run.sh"
    ;;
  model)
    check_prereqs; install_backend
    trap cleanup INT TERM EXIT
    WITH_VLM=1 setup_vlm
    PIDS=""   # leave the Ollama server running for the next ./run.sh
    ok "model ready. Start the app with ./run.sh"
    ;;
  samples)
    check_prereqs; install_backend
    "$VENV/bin/python" scripts/fetch_samples.py prune | sed 's/^/  /' || true
    fetch_samples; sample_counts
    ok "$N_PHOTOS photos and $N_VIDEOS videos in samples/"
    ;;
  import)
    [ -n "$ARG2" ] || die "usage: ./run.sh import /path/to/your/photos-or-videos"
    [ -d "$ARG2" ] || die "folder not found: $ARG2"
    check_prereqs; install_backend
    "$VENV/bin/python" scripts/fetch_samples.py import "$ARG2"
    sample_counts; ok "$N_PHOTOS photos and $N_VIDEOS videos in samples/"
    ;;
  test)
    check_prereqs; install_backend
    step "Running tests"
    "$VENV/bin/python" -m pytest -q
    ;;
  prod)
    check_prereqs; install_backend; install_frontend; build_frontend; ensure_samples
    trap cleanup INT TERM EXIT
    setup_vlm
    start_backend 0
    banner "http://localhost:$BACKEND_PORT"
    wait
    ;;
  dev)
    check_prereqs; install_backend; install_frontend; ensure_samples
    trap cleanup INT TERM EXIT
    setup_vlm
    start_backend 1
    start_frontend
    banner "http://localhost:$FRONTEND_PORT"
    wait
    ;;
  clean)
    step "Removing .venv, web/node_modules and web/dist"
    rm -rf "$VENV" "$WEB/node_modules" "$WEB/dist"
    ok "clean (data/ and samples/ were kept)"
    ;;
  -h|--help|help)
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
    ;;
  *)
    die "unknown mode '$MODE' - use: ./run.sh [dev|vlm|prod|model|samples|import DIR|install|test|clean]"
    ;;
esac
