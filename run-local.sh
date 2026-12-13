#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -f .env ]]; then
    printf '%s\n' 'Создайте .env из .env.example или запустите make up для Docker.'
    exit 1
fi
set -a
source ./.env
set +a
export COOKIE_SECURE=false
export PYTHONDONTWRITEBYTECODE=1
export MODEL_DIR="${MODEL_DIR:-$PWD/.local-models}"
python_bin="$(command -v "${PYTHON_BIN:-python3}")"
ml_url="${ML_URL:-http://127.0.0.1:8001}"
ml_pid=""
backend_pid=""
cleanup() {
    if [[ -n "$backend_pid" ]]; then kill "$backend_pid" 2>/dev/null || true; fi
    if [[ -n "$ml_pid" ]]; then kill "$ml_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

(cd ml_service && exec "$python_bin" -m uvicorn app.api:app --host 127.0.0.1 --port 8001) &
ml_pid=$!
for attempt in {1..45}; do
    if curl --fail --silent "$ml_url/health" > /dev/null; then break; fi
    if ! kill -0 "$ml_pid" 2>/dev/null; then exit 1; fi
    sleep 1
done
curl --fail --silent "$ml_url/health" > /dev/null
(cd backend && "$python_bin" -m app.seed)
(cd backend && exec "$python_bin" -m uvicorn app.main:app --host 127.0.0.1 --port 8000) &
backend_pid=$!
(cd web_app && npm ci && npm run dev -- --host 127.0.0.1)
