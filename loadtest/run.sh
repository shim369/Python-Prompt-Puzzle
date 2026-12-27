#!/usr/bin/env bash
# Load test against local containers with the size they have in Azure. Needs Docker Desktop,
# Node.js and .env, and a running `docker compose` PostgreSQL. Nothing external is called.
#   loadtest/run.sh [database round trip in ms] [seconds] [vCPU]
set -euo pipefail
cd "$(dirname "$0")/.."

rtt=${1:-2} seconds=${2:-60} cpus=${3:-0.5}
set -a
# shellcheck disable=SC1091
. ./.env
set +a
port=${PP_POSTGRES_PORT:-5432}
db=prompt_puzzle_load
psql() { docker compose exec -T postgres psql -U prompt_puzzle -d prompt_puzzle -qc "$1"; }

cleanup() {
  docker logs pp-load-api 2>&1 | grep -E '"level": ?"(error|critical)"' | head -5 || true
  docker rm -f pp-load-api pp-load-net >/dev/null 2>&1 || true
  if [ -n "${llm:-}" ]; then kill "$llm" 2>/dev/null || true; fi
  psql "DROP DATABASE IF EXISTS $db WITH (FORCE)" || true
}
trap cleanup EXIT

docker build -q -f apps/api/Dockerfile -t prompt-puzzle-api . >/dev/null
psql "DROP DATABASE IF EXISTS $db WITH (FORCE)"
psql "CREATE DATABASE $db"
# From here on, only the throwaway database.
export PP_DATABASE_URL="postgresql://prompt_puzzle:$PP_POSTGRES_PASSWORD@localhost:$port/$db"
unset PP_GEMINI_API_KEY
{
  uv run alembic -c apps/api/alembic.ini upgrade head
  uv run prompt-puzzle setup-game
  uv run prompt-puzzle create-tenant load --requests-per-minute 1000
} >/dev/null
LOAD_API_KEY=$(PP_GEMINI_API_KEY='' uv run prompt-puzzle create-key load --requests-per-minute 1000 2>/dev/null)
export LOAD_API_KEY

# About as slow as Gemini in the phase 5 evaluation.
FAKE_LLM_PORT=18082 FAKE_LLM_DELAY_MS=800 node apps/web/e2e/fake-llm.mjs &
llm=$!
# The proxy's network is shared with the API, which sees the database on its own localhost.
docker run -d --name pp-load-net -p 127.0.0.1:18000:8000 -v "$PWD/loadtest:/loadtest:ro" \
  prompt-puzzle-api python /loadtest/delay_proxy.py 5432 host.docker.internal "$port" "$rtt" >/dev/null
docker run -d --name pp-load-api --network container:pp-load-net --cpus "$cpus" --memory "$(awk "BEGIN { print $cpus * 2048 }")m" --read-only --tmpfs /tmp \
  -e PP_DATABASE_URL="postgresql://prompt_puzzle:$PP_POSTGRES_PASSWORD@localhost:5432/$db" \
  -e PP_DATABASE_TIMEOUT_SECONDS=10 -e PP_SESSION_COOKIE_SECURE=false -e PP_SESSION_SECRET="$(openssl rand -hex 32)" \
  -e PP_OLLAMA_BASE_URL=http://host.docker.internal:18082/v1 \
  -e PP_MODEL_ROUTES='{"default":"ollama/fake","mock":"mock/mock"}' prompt-puzzle-api >/dev/null
curl -fsS --retry 40 --retry-all-errors --retry-delay 1 -o /dev/null http://127.0.0.1:18000/readyz 2>/dev/null

echo "database round trip: $rtt ms, $cpus vCPU"
uv run locust -f loadtest/locustfile.py --headless -u 52 -r 10 -t "${seconds}s" --reset-stats --only-summary --loglevel ERROR
