#!/usr/bin/env bash
# Installs or updates Auto Clipper in /opt/auto-clipper on Debian/Ubuntu.
#   sudo deploy/install.sh [--yes] [--no-whisper]
# Leaves every other application alone: own user, own PostgreSQL cluster (5440), own Redis (6390).
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"; APP=/opt/auto-clipper; DATA=/var/lib/auto-clipper; USR=autoclipper
YES=0; WHISPER=--whisper
for a in "$@"; do case "$a" in --yes) YES=1 ;; --no-whisper) WHISPER= ;; *) echo "unknown option $a"; exit 2 ;; esac; done
die() { echo "ERROR: $*" >&2; exit 1; }
step() { echo; echo "==> $*"; }
listening() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

[ "$(id -u)" = 0 ] || die "run with sudo"
[ -d /run/systemd/system ] || die "systemd is not running here"
command -v apt-get >/dev/null || die "this installer supports Debian and Ubuntu"
if [ -d "$APP" ] && [ "$(ls -A "$APP")" ] && [ ! -f "$APP/agent/brain.py" ]; then die "$APP exists and is not Auto Clipper; not touching it"; fi
for p in 5440 6390; do
  if listening $p && ! systemctl is-active -q auto-clipper-postgres auto-clipper-redis; then die "port $p is already used by something else"; fi
done
bash "$SRC/deploy/inspect.sh"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11 or newer is needed (Ubuntu 24.04 / Debian 12 have it)"
echo
echo "This will install missing packages (ffmpeg, PostgreSQL and Redis binaries, python3-venv), create the user '$USR',"
echo "and set up services named auto-clipper-*. Existing services and databases are not changed or restarted."
if [ $YES = 0 ]; then read -rp "Continue? [y/N] " r; [[ "$r" =~ ^[Yy]$ ]] || exit 1; fi

step "Packages"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l NEEDRESTART_SUSPEND=1   # never restart other services
need=()
command -v ffmpeg >/dev/null || need+=(ffmpeg)
command -v curl >/dev/null || need+=(curl)
command -v espeak-ng >/dev/null || need+=(espeak-ng)   # pronounces names and slang the narrator voice does not know
python3 -c 'import ensurepip' 2>/dev/null || need+=(python3-venv)
FRESH_REDIS=0
command -v redis-server >/dev/null || { need+=(redis-server); FRESH_REDIS=1; }
if ! ls /usr/lib/postgresql/*/bin/postgres >/dev/null 2>&1; then
  need+=(postgresql)
  if [ ! -e /etc/postgresql-common/createcluster.conf ]; then  # we bring our own cluster; don't create a default one on 5432
    mkdir -p /etc/postgresql-common; echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf
  fi
fi
if [ ${#need[@]} -gt 0 ]; then
  apt-get update -q
  apt-get install -y -q --no-upgrade --no-install-recommends "${need[@]}"
  [ $FRESH_REDIS = 0 ] || systemctl disable -q --now redis-server 2>/dev/null || true  # only the instance we just introduced
else echo "nothing to install"; fi
PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)"
if [ -f "$DATA/postgres/PG_VERSION" ]; then PGBIN="/usr/lib/postgresql/$(cat "$DATA/postgres/PG_VERSION")/bin"; fi

step "Application"
id $USR >/dev/null 2>&1 || useradd --system --home-dir $DATA --shell /usr/sbin/nologin $USR
for g in video render; do getent group $g >/dev/null && usermod -aG $g $USR; done
if [ -f "$APP/agent/brain.py" ]; then systemctl stop auto-clipper-worker auto-clipper-telegram auto-clipper-discord auto-clipper-links 2>/dev/null || true; fi
mkdir -p $APP $DATA
if [ "$SRC" != "$(readlink -f $APP)" ]; then
  tar -C "$SRC" --exclude=./.git --exclude=./.venv --exclude=./.env --exclude=./storage --exclude=./logs --exclude='__pycache__' -cf - . | tar -C $APP --no-same-owner -xf -
fi
mkdir -p $APP/storage/{uploads,processing,completed,failed,voices,library,footage,backups} $APP/logs $APP/models $APP/assets/{music,logos,sfx}
[ -x $APP/.venv/bin/python ] || python3 -m venv $APP/.venv
$APP/.venv/bin/pip install -q --upgrade pip
$APP/.venv/bin/pip install -q -r $APP/requirements.txt
if grep -qi '^DISCORD_ENABLED=true' $APP/.env 2>/dev/null; then $APP/.venv/bin/pip install -q -r $APP/requirements-discord.txt; fi
python3 -m compileall -q $APP/{agent,bots,config,database,tools,workers}

step "Configuration"
if [ ! -f $APP/.env ]; then
  DBPW="$(openssl rand -hex 24)"; RPW="$(openssl rand -hex 24)"
  sed -e "s|^DATABASE_URL=.*|DATABASE_URL=postgresql+psycopg://autoclipper:$DBPW@127.0.0.1:5440/autoclipper|" \
      -e "s|^REDIS_URL=.*|REDIS_URL=redis://:$RPW@127.0.0.1:6390/0|" \
      -e "s|^LINK_SIGNING_KEY=.*|LINK_SIGNING_KEY=$(openssl rand -hex 32)|" $APP/.env.example > $APP/.env.new
  chmod 640 $APP/.env.new; mv $APP/.env.new $APP/.env
fi
DBPW="$(sed -n 's|^DATABASE_URL=.*://autoclipper:\([^@]*\)@.*|\1|p' $APP/.env)"
RPW="$(sed -n 's|^REDIS_URL=redis://:\([^@]*\)@.*|\1|p' $APP/.env)"
[ -n "$DBPW" ] && [ -n "$RPW" ] || die "DATABASE_URL or REDIS_URL in $APP/.env is not in the expected form"
mkdir -p $DATA/redis
cat > $DATA/redis.conf <<R
bind 127.0.0.1
port 6390
dir $DATA/redis
requirepass $RPW
appendonly yes
maxmemory 256mb
maxmemory-policy noeviction
R
chown -R root:$USR $APP; chmod -R g+rX,o-rwx $APP/.env
chown -R $USR:$USR $APP/storage $APP/logs $APP/models
chown $USR:$USR $DATA $DATA/redis $DATA/redis.conf; chmod 750 $DATA; chmod 600 $DATA/redis.conf
if [ ! -f $DATA/postgres/PG_VERSION ]; then
  pw="$(mktemp)"; echo "$DBPW" > "$pw"; chown $USR "$pw"
  runuser -u $USR -- "$PGBIN/initdb" -D $DATA/postgres -U autoclipper --auth=scram-sha-256 --pwfile="$pw" --encoding=UTF8 --locale=C.UTF-8 >/dev/null
  rm -f "$pw"
  cat >> $DATA/postgres/postgresql.conf <<P
port = 5440
listen_addresses = '127.0.0.1'
unix_socket_directories = '$DATA'
max_connections = 60
shared_buffers = 128MB
P
fi

step "Services"
for f in $APP/deploy/systemd/*; do sed "s|@PGBIN@|$PGBIN|" "$f" > "/etc/systemd/system/$(basename "$f")"; done
systemctl daemon-reload
systemctl enable -q --now auto-clipper-postgres auto-clipper-redis
PGPASSWORD="$DBPW" "$PGBIN/psql" -h 127.0.0.1 -p 5440 -U autoclipper -d postgres -Atc "select 1 from pg_database where datname='autoclipper'" | grep -q 1 \
  || PGPASSWORD="$DBPW" "$PGBIN/createdb" -h 127.0.0.1 -p 5440 -U autoclipper autoclipper
cd $APP
runuser -u $USR -- .venv/bin/python -m alembic upgrade head

step "Local AI models"
runuser -u $USR -- env HOME=$DATA .venv/bin/python deploy/fetch_models.py $WHISPER \
  || echo "WARNING: a model could not be downloaded; run this again when the network allows it"

step "3D animation"   # a headless browser that only draws the scenes in tools/stage; it never gets network access
scenes() {
  $APP/.venv/bin/playwright install-deps chromium-headless-shell &&
  runuser -u $USR -- env HOME=$DATA PLAYWRIGHT_BROWSERS_PATH=$APP/models/browser .venv/bin/playwright install --only-shell --no-progress chromium &&
  runuser -u $USR -- env HOME=$DATA .venv/bin/python -m tools.scenes
}
scenes || echo "WARNING: 3D scenes do not work yet; videos use your other picture sources until this installer succeeds here"

step "Starting"
systemctl enable -q --now auto-clipper-worker auto-clipper-health.timer auto-clipper-backup.timer
on() { grep -q "^$1=..*" $APP/.env; }
if on TELEGRAM_BOT_TOKEN; then systemctl enable -q auto-clipper-telegram; systemctl restart --no-block auto-clipper-telegram; fi
if grep -qi '^DISCORD_ENABLED=true' $APP/.env && on DISCORD_BOT_TOKEN; then systemctl enable -q auto-clipper-discord; systemctl restart --no-block auto-clipper-discord; fi
if on PUBLIC_BASE_URL; then systemctl enable -q auto-clipper-links; systemctl restart --no-block auto-clipper-links; fi
systemctl restart auto-clipper-worker
echo
if on TELEGRAM_BOT_TOKEN && on ANTHROPIC_API_KEY; then echo "Done. Send /start to your bot."
else echo "Almost done: put your keys in $APP/.env, then run this installer again."; fi
