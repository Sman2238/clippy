#!/usr/bin/env bash
# Throwaway PostgreSQL + Redis for development and tests, on the project's own ports.
# Usage: deploy/dev_services.sh start|stop [state-dir]
set -euo pipefail
STATE="${2:-${TMPDIR:-/tmp}/auto-clipper-dev}"
PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)"
as_pg() { if [ "$(id -u)" = 0 ]; then runuser -u postgres -- "$@"; else "$@"; fi; }
case "${1:-}" in
start)
  mkdir -p "$STATE"/{pg,redis}
  if [ "$(id -u)" = 0 ]; then chown postgres "$STATE/pg"; chmod o+x "$STATE"; fi
  [ -f "$STATE/pg/PG_VERSION" ] || as_pg "$PGBIN/initdb" -D "$STATE/pg" -U autoclipper --auth=trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null
  as_pg "$PGBIN/pg_ctl" -D "$STATE/pg" -w -l "$STATE/pg/server.log" \
    -o "-p 5440 -c listen_addresses=127.0.0.1 -c unix_socket_directories=" start >/dev/null
  for db in autoclipper autoclipper_test; do
    "$PGBIN/createdb" -h 127.0.0.1 -p 5440 -U autoclipper "$db" 2>/dev/null || true
  done
  redis-server --bind 127.0.0.1 --port 6390 --dir "$STATE/redis" --appendonly yes --daemonize yes >/dev/null
  echo "PostgreSQL 127.0.0.1:5440, Redis 127.0.0.1:6390 (state in $STATE)" ;;
stop)
  redis-cli -p 6390 shutdown nosave 2>/dev/null || true
  as_pg "$PGBIN/pg_ctl" -D "$STATE/pg" -m fast stop ;;
*) echo "usage: $0 start|stop [state-dir]"; exit 2 ;;
esac
