#!/usr/bin/env bash
# Smoke test for the backend Compose stack (see README "Docker").
# Uses a unique project name, a temporary data dir and its own env file, so it
# never touches ./data, ./.env or the real PostgreSQL volume. Tears everything
# down (volumes included) on exit, also on failure.
#   scripts/smoke_compose.sh            # default 180 s readiness timeout
#   SMOKE_TIMEOUT_SECONDS=60 scripts/smoke_compose.sh
set -euo pipefail

cd "$(dirname "$0")/.."
TIMEOUT="${SMOKE_TIMEOUT_SECONDS:-180}"
PROJECT="screener-smoke-$$-$(date +%s)"
WORK="$(mktemp -d)"
ENV_FILE="$WORK/env"
PASSWORD="smoke-$(date +%s%N)"

mkdir -p "$WORK/data/snapshots"
cat > "$ENV_FILE" <<ENV
POSTGRES_PASSWORD=$PASSWORD
SCREENER_DATABASE_URL=postgresql://screener:$PASSWORD@postgres:5432/screener
SCREENER_DATA_DIR=$WORK/data
ENV

# Ephemeral host port (127.0.0.1::8000) instead of the fixed one, for this run only.
OVERRIDE="$WORK/override.yaml"
cat > "$OVERRIDE" <<'YAML'
services:
  api:
    ports: !override
      - "127.0.0.1::8000"
YAML
compose() { docker compose -p "$PROJECT" --env-file "$ENV_FILE" -f compose.yaml -f "$OVERRIDE" "$@"; }

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "smoke test FAILED (exit $status); compose logs:" >&2
    compose logs --no-color >&2 || true
  fi
  compose down -v --remove-orphans >/dev/null 2>&1 || true
  rm -rf "$WORK"
  exit "$status"
}
trap cleanup EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

command -v docker >/dev/null || fail "docker is not installed"

compose up -d --build

PORT=""
deadline=$((SECONDS + TIMEOUT))
until [ -n "$PORT" ] && curl -fsS "http://127.0.0.1:$PORT/api/v1/health/live" >/dev/null 2>&1; do
  [ "$SECONDS" -lt "$deadline" ] || fail "API not ready within ${TIMEOUT}s"
  PORT="$(compose port api 8000 2>/dev/null | sed 's/.*://' || true)"
  sleep 2
done

BASE="http://127.0.0.1:$PORT/api/v1"
live="$(curl -sS -w '\n%{http_code}' "$BASE/health/live")"
[ "$(echo "$live" | tail -n1)" = 200 ] || fail "live status: $live"
echo "$live" | head -n1 | grep -Eq '"status" *: *"ok"' || fail "live body: $live"

ready="$(curl -sS -w '\n%{http_code}' "$BASE/health/ready")"
[ "$(echo "$ready" | tail -n1)" = 200 ] || fail "ready status: $ready"
echo "$ready" | head -n1 | grep -Eq '"database" *: *"ready"' || fail "database not ready: $ready"

echo "smoke test passed"
