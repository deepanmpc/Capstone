#!/usr/bin/env bash
# =============================================================================================
#  PlateSense - Hybrid OCR-VLM License Plate Recognition
#  One script to install everything and start the backend + frontend.
#
#  Usage:
#    ./run.sh              install (if needed) and start backend + frontend dev server (hot reload)
#    ./run.sh prod         build the dashboard and serve everything from the backend on one port
#    ./run.sh install      only install / update dependencies
#    ./run.sh test         run the test suite
#    ./run.sh clean        remove .venv, web/node_modules and web/dist (keeps your data/)
#
#  Options (environment variables):
#    BACKEND_PORT=8000  FRONTEND_PORT=5173   ports
#    PYTHON=python3.11                      interpreter to use (3.10 - 3.13; 3.11/3.12 recommended)
#    LPR_DATA_DIR=./data                    database, evidence crops and settings
#    AUTOSTART_SIM=1                        start the simulated gate camera on launch
#    FORCE_INSTALL=1                        reinstall dependencies even if nothing changed
#
#  Works on macOS (incl. Apple Silicon, bash 3.2) and Linux.
# =============================================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

MODE="${1:-dev}"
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
  cat <<EOF

${G}${B}PlateSense is running${N}
  Dashboard     ${B}$url${N}
  API docs      http://localhost:$BACKEND_PORT/api/docs
  Metrics       http://localhost:$BACKEND_PORT/metrics
  Data folder   $LPR_DATA_DIR

  Sign in       admin / admin123   ·   operator / operator123   ·   viewer / viewer123
                (change these in Settings -> Users before any real pilot)

  Try it        Live gate -> Start stream      (simulated camera)
                Recognition lab -> a sample   (step-by-step pipeline)
                Settings -> Data & system -> Seed demo data

  Press ${B}Ctrl+C${N} to stop.
EOF
}

# ---------------------------------------------------------------------------------- modes
case "$MODE" in
  install)
    check_prereqs; install_backend; install_frontend
    ok "Done. Start with ./run.sh"
    ;;
  test)
    check_prereqs; install_backend
    step "Running tests"
    "$VENV/bin/python" -m pytest -q
    ;;
  prod)
    check_prereqs; install_backend; install_frontend; build_frontend
    trap cleanup INT TERM EXIT
    start_backend 0
    banner "http://localhost:$BACKEND_PORT"
    wait
    ;;
  dev)
    check_prereqs; install_backend; install_frontend
    trap cleanup INT TERM EXIT
    start_backend 1
    start_frontend
    banner "http://localhost:$FRONTEND_PORT"
    wait
    ;;
  clean)
    step "Removing .venv, web/node_modules and web/dist"
    rm -rf "$VENV" "$WEB/node_modules" "$WEB/dist"
    ok "clean (your data/ folder was kept)"
    ;;
  -h|--help|help)
    sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
    ;;
  *)
    die "unknown mode '$MODE' - use: ./run.sh [dev|prod|install|test|clean]"
    ;;
esac
