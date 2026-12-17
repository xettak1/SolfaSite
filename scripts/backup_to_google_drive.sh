#!/usr/bin/env bash
set -Eeuo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this backup as root (for example, through its systemd service)." >&2
    exit 1
fi

: "${PROJECT_DIR:?Set PROJECT_DIR in /etc/solfasite-backup.env}"
: "${RCLONE_REMOTE:?Set RCLONE_REMOTE to the rclone crypt remote and destination path}"
UPLOADS_VOLUME="${UPLOADS_VOLUME:-solfasite-prod_uploads}"

if [[ ! -f "$PROJECT_DIR/docker-compose.prod.yml" || ! -f "$PROJECT_DIR/.env.prod" ]]; then
    echo "Production Compose file or .env.prod not found under PROJECT_DIR=$PROJECT_DIR" >&2
    exit 1
fi
if [[ "$RCLONE_REMOTE" != *:* || "$RCLONE_REMOTE" =~ [[:space:]] ]]; then
    echo "RCLONE_REMOTE must be a remote path such as solfasite-crypt:backups" >&2
    exit 1
fi

remote_name="${RCLONE_REMOTE%%:*}"
remote_type="$(rclone config show "$remote_name" | sed -n 's/^type = //p' | head -n 1)"
if [[ "$remote_type" != "crypt" ]]; then
    echo "Refusing to upload: rclone remote '$remote_name' is not a crypt remote." >&2
    exit 1
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup_dir="$(mktemp -d /var/tmp/solfasite-backup.XXXXXX)"
trap 'rm -rf -- "$backup_dir"' EXIT
umask 077

database_file="$backup_dir/solfa-$stamp.dump"
uploads_file="$backup_dir/uploads-$stamp.tgz"

docker compose \
    -f "$PROJECT_DIR/docker-compose.prod.yml" \
    --env-file "$PROJECT_DIR/.env.prod" \
    exec -T postgres pg_dump -U solfa -Fc solfa > "$database_file"
test -s "$database_file"

docker volume inspect "$UPLOADS_VOLUME" >/dev/null
docker run --rm --network none -v "$UPLOADS_VOLUME:/u:ro" ubuntu:24.04 \
    tar czf - -C /u . > "$uploads_file"
test -s "$uploads_file"
tar -tzf "$uploads_file" >/dev/null

rclone copy "$backup_dir" "$RCLONE_REMOTE" --transfers 2 --checkers 4
echo "Encrypted SolfaSite backup uploaded to $RCLONE_REMOTE ($stamp)."
