# Deployment

Needs Debian 12+ or Ubuntu 24.04+ with systemd, Python 3.11+, 4 GB RAM (8+ recommended), and disk for your videos. A GPU is optional.

## Before you start

1. **Telegram bot**: message [@BotFather](https://t.me/BotFather), `/newbot`, copy the token.
2. **Claude API key**: create one at [platform.claude.com](https://platform.claude.com/settings/keys).
3. **Your Telegram user ID**: leave the list empty at first, send `/start` to your bot, and it replies with your ID.

## Install

```bash
bash deploy/inspect.sh
```
```bash
sudo deploy/install.sh
```
```bash
sudo nano /opt/auto-clipper/.env
```
```bash
sudo /opt/auto-clipper/deploy/install.sh --yes
```

The installer shows the inspection report and asks before changing anything. It installs only packages that are missing, never upgrades or restarts
others, and refuses to continue if `/opt/auto-clipper` or ports 5440/6390 belong to something else. Run it again to update; settings and data stay.

For the 3D scenes it also downloads a headless Chromium (about 280 MB on disk, into `/opt/auto-clipper/models/browser`) and the system libraries it needs, then draws a test scene.
If that fails you get a warning and everything else works. An `.env` from an earlier version keeps its old `VISUAL_SOURCES`; put `scenes` in front:

```bash
sudo sed -i 's/^VISUAL_SOURCES=.*/VISUAL_SOURCES=scenes,library,stock,generated/' /opt/auto-clipper/.env
```
```bash
sudo systemctl restart auto-clipper-worker auto-clipper-telegram
```

Check it at any time:

```bash
cd /opt/auto-clipper && sudo -u autoclipper .venv/bin/python -m tools.scenes
```

## Services

| Unit | Role |
|---|---|
| `auto-clipper-postgres` | own cluster in `/var/lib/auto-clipper/postgres`, 127.0.0.1:5440 |
| `auto-clipper-redis` | own instance, append-only file, 127.0.0.1:6390 |
| `auto-clipper-worker` | rendering; low CPU/IO priority, memory capped at 80 % |
| `auto-clipper-telegram` | the bot, with a systemd watchdog |
| `auto-clipper-discord` | optional |
| `auto-clipper-links` | optional signed downloads, 127.0.0.1:8765 |
| `auto-clipper-health.timer` | every 5 minutes; messages the first allowed Telegram user when something fails |
| `auto-clipper-backup.timer` | daily database dump to `storage/backups`, kept 14 days |

All start at boot, restart after crashes, and run without any login session. No public port is opened.

```bash
systemctl status 'auto-clipper-*'
```
```bash
journalctl -u auto-clipper-worker -f
```
```bash
cd /opt/auto-clipper && sudo -u autoclipper .venv/bin/python -m workers.health
```

Application logs are in `/opt/auto-clipper/logs` (`errors.log` collects errors from every service).

## Getting videos in

Telegram's cloud lets bots receive 20 MB and send 50 MB. For longer videos:

- **Copy to the server**, then tell the bot the file name:
  `scp talk.mp4 you@server:/tmp/` then `sudo install -o autoclipper -m 640 /tmp/talk.mp4 /opt/auto-clipper/storage/uploads/`
- **Direct https link** to a video file. Web pages such as YouTube links are not supported.
- **Other folders**: list them in `ALLOWED_MEDIA_DIRS` (the `autoclipper` user needs read access).
- **Self-hosted Bot API server** ([tdlib/telegram-bot-api](https://github.com/tdlib/telegram-bot-api), run with `--local`): set `TELEGRAM_API_BASE` and raise the two
  limits to 2000. Its download folder must be readable by `autoclipper`.

Music goes in `assets/music`, logos (PNG) in `assets/logos`. Use only music you have the rights to.
Gameplay for autonomous videos goes in `storage/library/<game>/`, own sound effects in `assets/sfx` ([details](AUTONOMOUS_VIDEOS.md)).

## Commands

`/create [genre seconds topic]` `/schedule [per day genres seconds zone|on|off]` `/story` `/start` `/help` `/status` `/upload` `/jobs` `/clips [job]` `/settings [name value|reset]` `/memory [rule|note|forget …]` `/cancel [id]` `/retry [id]` `/usage`.
They work even when Claude is unavailable. Everything else is plain language. On Discord, mention the bot (or DM it) and use `!` instead of `/`.

## Discord

In the [developer portal](https://discord.com/developers/applications) create a bot, enable **Message Content Intent**, invite it with *Send Messages* and
*Attach Files*. Set `DISCORD_ENABLED=true`, the token, `DISCORD_ALLOWED_USERS` and `DISCORD_ALLOWED_GUILDS`, then run the installer again.

## Download links for big exports

Set `PUBLIC_BASE_URL=https://clips.example.com`, run the installer, and point a TLS reverse proxy at `127.0.0.1:8765`. Links are signed and expire after
`LINK_TTL_HOURS`. Without this, the bot tells you the file's path on the server.

## Backup and restore

`sudo systemctl start auto-clipper-backup` makes a backup now. Dumps are on the same disk, so copy `storage/backups`, `storage/uploads` and `.env` elsewhere too.

```bash
sudo systemctl stop auto-clipper-worker auto-clipper-telegram
```
```bash
cd /opt/auto-clipper && sudo bash -c 'pg_restore --clean --if-exists --no-owner -d "$(sed -n "s|^DATABASE_URL=postgresql+psycopg|postgresql|p" .env)" storage/backups/db-YYYYMMDD-HHMMSS.dump'
```
```bash
sudo systemctl start auto-clipper-worker auto-clipper-telegram
```

## Troubleshooting

| Symptom | Check |
|---|---|
| Bot is silent | `systemctl status auto-clipper-telegram`; is your ID in `TELEGRAM_ALLOWED_USERS`? Restart the service after editing `.env` |
| "API key was rejected" | `ANTHROPIC_API_KEY`, then restart worker and telegram |
| Job stays queued | `workers.health`; another job may be using the only slot |
| Transcription is slow | `python -m config.resources` shows the chosen model; set `WHISPER_MODEL=base` for speed |
| Wrong words in captions | a larger `WHISPER_MODEL`, or set `WHISPER_LANGUAGE` |
| Whisper model missing | the server must reach huggingface.co once: `sudo -u autoclipper .venv/bin/python deploy/fetch_models.py --whisper` |
| "Not enough disk space" | free space or lower `MIN_FREE_DISK_GB`, then `/retry` |
| "budget is used up" | `/usage`; raise `DAILY_BUDGET_USD` or `JOB_BUDGET_USD` |

## Uninstall

`sudo systemctl disable --now auto-clipper-{telegram,discord,links,worker,redis,postgres}.service auto-clipper-{health,backup}.timer`, then remove `/etc/systemd/system/auto-clipper-*`, `/opt/auto-clipper` and `/var/lib/auto-clipper`. This deletes your
videos, clips and database, so copy out what you want to keep first.
