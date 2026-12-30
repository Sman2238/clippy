# Architecture

```
Telegram ──► bots/telegram_bot ─┐                         ┌─► Claude API (selection, ranking, review, chat)
Discord  ──► bots/discord_bot ──┤► bots/core ► agent/brain ┤
                                │   commands     tools/registry ► agent/service
                                │                                   │ job row + Celery message
                                │                         PostgreSQL ◄──┴──► Redis
                                │                              ▲            │
                                └──── outbox, progress ────────┤            ▼
                                                               └── workers/pipeline ► ffmpeg, Whisper, OpenCV
```

| Package | Responsibility |
|---|---|
| `config/` | Settings from `.env`, hardware detection, prices, logging with secret redaction |
| `database/` | SQLAlchemy models, Alembic migrations |
| `agent/` | `brain` chat loop, `analysis` clip selection/ranking/review, `memory`, `llm` Claude client and budgets, `service` job operations |
| `tools/` | Deterministic media work: `ffmpeg`, `files`, `download`, `speech`, `vision`, `captions`, `render`, `quality`; plus `registry`, the model's tool list |
| `workers/` | `pipeline` (one job), `recovery`, `celery_app`, `health`, `start` |
| `bots/` | `core` (everything shared), thin Telegram and Discord adapters, optional signed-link server |
| `deploy/` | Inspection, installer, systemd units, backup, model download, development services |

## Pipeline

| Stage | What happens | Checkpoint |
|---|---|---|
| ingest | download / locate, validate container, hash, register | file path, video row |
| transcribe | Whisper with word timing, in ~10-minute chunks split at quiet points | each chunk; whole result cached by file hash |
| speakers | pyannote segmentation + speaker embeddings (sherpa-onnx, local CPU) | cached by hash |
| visuals | one low-resolution decode → PySceneDetect cuts + motion curve | cached by hash |
| select | Claude proposes sentence ranges, code computes cut points, Claude ranks | shortlist, final candidates |
| clips | per clip: framing → audio → render → measure → review → correct → deliver | after every clip |

## Decisions worth knowing

- **PostgreSQL is the truth, Redis is a doorbell.** A job is claimed by an atomic `queued → running` update, so duplicate queue messages do
  nothing. If Redis loses everything, recovery re-sends waiting jobs.
- **Ownership token.** Every write by a worker includes its token. A worker that lost its job (stale heartbeat, restart) cannot overwrite the new owner.
- **Crash counter counts lack of progress.** Three crashes in a row without a completed step fail the job; `/retry` continues from the last checkpoint.
- **Duplicate jobs** are impossible by a partial unique index on active jobs, not by a check in code.
- **Outbox delivery.** Workers write notifications to the database; the bot delivers with backoff. Either side can restart. Delivery is
  at-least-once: a crash between upload and bookkeeping can send a clip twice.
- **Claude never writes a timestamp.** It picks sentence numbers; `analysis.fit` turns them into cut points that respect word boundaries and length limits.
- **Analysis runs on small copies** made by the same ffmpeg seek as the final render, so timing always matches.
- **Captions are ASS via libass**, all filter-graph paths are fixed relative names and user text is escaped, so nothing user-controlled is parsed as a filter.
- **Hardware encoders** (NVENC, Quick Sync, VAAPI) are chosen only after a test encode works, with libx264 as fallback per clip.
- **Own database and Redis instances** on ports 5440 and 6390, localhost only, separate from anything else on the server.
