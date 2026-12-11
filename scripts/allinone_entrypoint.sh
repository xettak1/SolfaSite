#!/usr/bin/env bash
# All-in-one runtime for the solfasitefull image.
# Starts Postgres + Redis + MinIO, runs migrations, then the API, worker and
# beat. Data lives inside the container unless volumes are mounted
# (/var/lib/postgresql, /var/lib/redis, /data/minio).
set -Eeuo pipefail

log() { echo "[solfasitefull] $*"; }

# Run a command as a given user (root is required for pg_ctlcluster / chown).
as_pg() { setpriv --reuid=postgres --regid=postgres --clear-groups "$@"; }

wait_for() { # wait_for <timeout-seconds> <cmd...>
  local i=0 max=$(( $1 * 2 ))
  shift
  while ! "$@" >/dev/null 2>&1; do
    i=$((i + 1))
    if [ "$i" -ge "$max" ]; then
      echo "timeout after $1s waiting for: $*" >&2
      return 1
    fi
    sleep 0.5
  done
}

mkdir -p /data/minio /app/data/uploads /app/.config/AudiverisLtd/audiveris /var/run/postgresql
chown -R 10001:0 /data/minio /app/data/uploads
chown postgres:postgres /var/run/postgresql

# --- Postgres (packaged cluster, created at image build) ------------------
log "starting postgres"
pg_ctlcluster 16 main start
wait_for 60 pg_isready -h 127.0.0.1 -p 5432

if [ "$(as_pg psql -h /var/run/postgresql -U postgres -d postgres -tAc \
      "select 1 from pg_roles where rolname='solfa'")" != "1" ]; then
  as_pg psql -h /var/run/postgresql -U postgres -d postgres \
    -c "create role solfa login password 'solfa' superuser"
fi
if [ "$(as_pg psql -h /var/run/postgresql -U postgres -d postgres -tAc \
      "select 1 from pg_database where datname='solfa'")" != "1" ]; then
  as_pg psql -h /var/run/postgresql -U postgres -d postgres \
    -c "create database solfa owner solfa"
fi
log "postgres ready (database solfa)"

# --- Redis ----------------------------------------------------------------
log "starting redis"
setpriv --reuid=redis --regid=redis --clear-groups \
  redis-server --bind 127.0.0.1 --port 6379 --dir /var/lib/redis --logfile "" &
REDIS_PID=$!
wait_for 30 redis-cli -h 127.0.0.1 -p 6379 ping
log "redis ready"

# --- MinIO ----------------------------------------------------------------
log "starting minio"
setpriv --reuid=10001 --regid=0 --clear-groups \
  /opt/minio/minio server /data/minio --address :9000 --console-address :9001 &
MINIO_PID=$!
wait_for 60 curl -sf http://127.0.0.1:9000/minio/health/live
log "minio ready"

# --- S3 bucket (path-style; MinIO has no virtual-host DNS) ----------------
log "ensuring s3 bucket"
setpriv --reuid=10001 --regid=0 --clear-groups uv run --no-sync python - <<'PY'
import os

import boto3
from botocore.client import Config

s3 = boto3.client(
    "s3",
    config=Config(s3={"addressing_style": "path"}),
    endpoint_url=os.environ["S3_ENDPOINT_URL"],
    aws_access_key_id=os.environ["S3_ACCESS_KEY"],
    aws_secret_access_key=os.environ["S3_SECRET_KEY"],
)
bucket = os.environ["S3_BUCKET"]
try:
    s3.head_bucket(Bucket=bucket)
except Exception:
    s3.create_bucket(Bucket=bucket)
print(f"[solfasitefull] bucket ready: {bucket}")
PY

# --- schema ---------------------------------------------------------------
log "running migrations"
setpriv --reuid=10001 --regid=0 --clear-groups uv run --no-sync alembic upgrade head

# --- application processes ------------------------------------------------
log "starting api, worker and beat"
setpriv --reuid=10001 --regid=0 --clear-groups \
  uv run --no-sync uvicorn --app-dir services/api app.main:app --host 0.0.0.0 --port 8000 &
API_PID=$!
setpriv --reuid=10001 --regid=0 --clear-groups \
  uv run --no-sync celery -A workers.tasks:celery_app worker -l info --concurrency=1 &
WORKER_PID=$!
setpriv --reuid=10001 --regid=0 --clear-groups \
  uv run --no-sync celery -A workers.tasks:celery_app beat -l info &
BEAT_PID=$!

cleanup() {
  trap - TERM INT
  log "stopping services"
  kill "$API_PID" "$WORKER_PID" "$BEAT_PID" 2>/dev/null || true
  kill "$REDIS_PID" "$MINIO_PID" 2>/dev/null || true
  pg_ctlcluster 16 main stop -m fast >/dev/null 2>&1 || true
}
trap 'cleanup; exit 0' TERM INT

status=0
wait -n "$API_PID" "$WORKER_PID" "$BEAT_PID" || status=$?
log "a service exited with status $status; stopping the rest"
cleanup
exit "$status"
