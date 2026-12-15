#!/usr/bin/env bash
# Launches the whole SteamSense stack for local development:
#   PostgreSQL (docker) -> Analytics (FastAPI :8000) -> Gateway (Express :3000) -> Client (Vite :5173)
# Ctrl+C stops every service. Pass --down to also stop the Postgres container on exit.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/analytics/steamsenseVenv"
STOP_DB=false
DOCKER=(docker)
[[ "${1:-}" == "--down" ]] && STOP_DB=true

PIDS=()

cleanup() {
  trap - INT TERM EXIT
  echo -e "\n[start] Stopping services..."
  for pid in "${PIDS[@]}"; do
    # The whole process group, so reloader children (tsx, vite, uvicorn) die too
    kill -- -"$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  if $STOP_DB; then
    echo "[start] Stopping PostgreSQL container..."
    "${DOCKER[@]}" compose -f "$ROOT/docker-compose.yml" stop postgres
  fi
  echo "[start] Done."
}
trap cleanup INT TERM EXIT

run() {
  local name="$1" color="$2" dir="$3"; shift 3
  (
    cd "$dir"
    exec "$@" 2>&1 | sed -u "s/^/\x1b[${color}m[${name}]\x1b[0m /"
  ) &
  PIDS+=("$!")
}

set -m

command -v docker >/dev/null || { echo "docker not found"; exit 1; }
command -v npm >/dev/null || { echo "npm not found"; exit 1; }
[[ -x "$VENV/bin/uvicorn" ]] || { echo "uvicorn not found in $VENV — create the venv and install the analytics deps first"; exit 1; }
if ! docker info >/dev/null 2>&1; then
  echo "[start] Docker needs elevated permissions; using sudo (you may be asked for your password)"
  DOCKER=(sudo docker)
fi
[[ -f "$ROOT/gateway/.env" ]] || echo "[start] Warning: gateway/.env missing (see gateway/.env.example)"

for app in gateway client; do
  if [[ ! -d "$ROOT/$app/node_modules" ]]; then
    echo "[start] Installing $app dependencies..."
    (cd "$ROOT/$app" && npm install)
  fi
done

echo "[start] Starting PostgreSQL and waiting until it is healthy..."
"${DOCKER[@]}" compose -f "$ROOT/docker-compose.yml" up -d --wait postgres

run analytics 35 "$ROOT/analytics" "$VENV/bin/uvicorn" main:app --reload --port 8000
run gateway   33 "$ROOT/gateway"   npm run dev
run client    36 "$ROOT/client"    npm run dev

echo "[start] All services launched:"
echo "        Client     http://localhost:5173"
echo "        Gateway    http://localhost:3000"
echo "        Analytics  http://localhost:8000/docs"
echo "[start] Press Ctrl+C to stop."

wait -n
echo "[start] A service exited unexpectedly."
