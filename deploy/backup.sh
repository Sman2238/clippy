#!/usr/bin/env bash
# Database backup (kept 14 days) and cleanup of old working files. Original videos and finished clips are never touched.
# Restore: see DEPLOYMENT.md
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${BACKUP_DIR:-storage/backups}"
mkdir -p "$OUT"
URL="$(.venv/bin/python -c 'from config.settings import get_settings as g; print(g().database_url.replace("+psycopg", ""))')"
PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)"
F="$OUT/db-$(date -u +%Y%m%d-%H%M%S).dump"
PGDATABASE="$URL" "$PGBIN/pg_dump" --format=custom --no-owner --file="$F.part" -d "$URL"
"$PGBIN/pg_restore" --list "$F.part" >/dev/null   # prove the archive is readable before trusting it
mv "$F.part" "$F"
find "$OUT" -name 'db-*.dump' -mtime +14 -delete
.venv/bin/python - <<'PY'
import shutil, time
from sqlalchemy import select
from config.settings import get_settings
from database.models import ACTIVE, Job
from database.session import session_scope
s = get_settings()
with session_scope() as db:
    active = set(db.scalars(select(Job.id).where(Job.status.in_(ACTIVE))))
for root in (s.processing, s.failed):  # scratch data only
    for d in root.iterdir():
        if d.is_dir() and d.name not in active and time.time() - d.stat().st_mtime > 14 * 86400:
            shutil.rmtree(d)
PY
echo "backup written: $F ($(du -h "$F" | cut -f1))"
