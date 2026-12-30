# Database schema

PostgreSQL, defined in `database/models.py`, migrated with Alembic (`database/migrations`). Job status: `queued → running → completed | failed | cancelled`;
`running → queued` on recovery, `failed | cancelled → queued` on `/retry`.

## analyses

Transcript, speakers, cuts, motion, loudness, keyed by file hash and method, shared by all jobs.

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | primary key |
| sha256 | VARCHAR(64) |  |
| kind | VARCHAR(80) |  |
| data | JSONB |  |
| created_at | DATETIME |  |

unique(sha256, kind)

## api_usage

Tokens and cost of every Claude call.

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | primary key |
| owner | VARCHAR(80) |  |
| job_id | VARCHAR(12) | nullable |
| purpose | VARCHAR(40) |  |
| model | VARCHAR(80) |  |
| input_tokens | INTEGER |  |
| output_tokens | INTEGER |  |
| cache_write_tokens | INTEGER |  |
| cache_read_tokens | INTEGER |  |
| cost_usd | DOUBLE |  |
| created_at | DATETIME |  |

index ix_api_usage_created_at(created_at)  
index ix_api_usage_job_id(job_id)  
index ix_api_usage_owner(owner)

## approvals

Sensitive actions waiting for a human.

| Column | Type | Notes |
|---|---|---|
| id | VARCHAR(12) | primary key |
| owner | VARCHAR(80) |  |
| tool | VARCHAR(60) |  |
| arguments | JSONB |  |
| summary | TEXT |  |
| status | VARCHAR(10) |  |
| created_at | DATETIME |  |
| decided_at | DATETIME | nullable |

index ix_approvals_owner(owner)

## chat_messages

Conversation text used as short-term context.

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | primary key |
| owner | VARCHAR(80) |  |
| role | VARCHAR(10) |  |
| text | TEXT |  |
| created_at | DATETIME |  |

index ix_chat_messages_owner(owner)

## memories

Preferences, rules, notes, project facts.

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | primary key |
| owner | VARCHAR(80) |  |
| kind | VARCHAR(20) |  |
| key | VARCHAR(80) |  |
| value | TEXT |  |
| updated_at | DATETIME |  |

unique(owner, kind, key)  
index ix_memories_owner(owner)

## notifications

Outbox delivered by the bots. `dedupe_key` prevents repeats.

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | primary key |
| platform | VARCHAR(20) |  |
| chat_id | VARCHAR(40) |  |
| body | TEXT |  |
| clip_id | VARCHAR(12) | nullable |
| dedupe_key | VARCHAR(120) | nullable |
| attempts | INTEGER |  |
| next_try_at | DATETIME |  |
| delivered_at | DATETIME | nullable |
| failed | BOOLEAN |  |
| created_at | DATETIME |  |

unique(dedupe_key)  
index ix_outbox(platform, next_try_at) where delivered_at IS NULL AND NOT failed

## tool_calls

Audit log of everything the model requested.

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | primary key |
| owner | VARCHAR(80) |  |
| tool | VARCHAR(60) |  |
| arguments | JSONB |  |
| ok | BOOLEAN |  |
| result | TEXT |  |
| created_at | DATETIME |  |

## videos

Source videos. `card` describes the content for the footage library, `license` says where stock or generated clips came from.

| Column | Type | Notes |
|---|---|---|
| id | VARCHAR(12) | primary key |
| owner | VARCHAR(80) |  |
| name | VARCHAR(300) |  |
| path | TEXT |  |
| source | TEXT |  |
| sha256 | VARCHAR(64) |  |
| size_bytes | BIGINT |  |
| duration | DOUBLE |  |
| width | INTEGER |  |
| height | INTEGER |  |
| fps | DOUBLE |  |
| has_audio | BOOLEAN |  |
| deleted | BOOLEAN |  |
| card | JSONB | nullable |
| license | JSONB | nullable |
| created_at | DATETIME |  |

## jobs

One request. `plan` = validated EditPlan, `state` = checkpoints, `worker` = ownership token, `heartbeat_at` = liveness.

| Column | Type | Notes |
|---|---|---|
| id | VARCHAR(12) | primary key |
| owner | VARCHAR(80) |  |
| platform | VARCHAR(20) |  |
| chat_id | VARCHAR(40) |  |
| source_ref | TEXT |  |
| video_id | VARCHAR(12) | → videos.id, nullable |
| kind | VARCHAR(20) |  |
| instructions | TEXT |  |
| plan | JSONB |  |
| state | JSONB |  |
| status | VARCHAR(12) |  |
| stage | VARCHAR(200) |  |
| progress | FLOAT |  |
| attempts | INTEGER |  |
| error | TEXT | nullable |
| dedupe_key | VARCHAR(64) |  |
| cancel_requested | BOOLEAN |  |
| worker | VARCHAR(120) | nullable |
| heartbeat_at | DATETIME | nullable |
| status_message_id | VARCHAR(40) | nullable |
| created_at | DATETIME |  |
| started_at | DATETIME | nullable |
| finished_at | DATETIME | nullable |

index ix_jobs_owner(owner)  
index ix_jobs_status(status)  
unique index uq_active_job(dedupe_key) where status IN ('queued','running')

## clips

Rendered results. `status`: done, rejected (held back by quality control). `quality` holds measurements and review.

| Column | Type | Notes |
|---|---|---|
| id | VARCHAR(12) | primary key |
| job_id | VARCHAR(12) | → jobs.id |
| rank | INTEGER |  |
| title | VARCHAR(300) |  |
| start | DOUBLE |  |
| end | DOUBLE |  |
| candidate | JSONB |  |
| spec | JSONB |  |
| status | VARCHAR(12) |  |
| path | TEXT | nullable |
| size_bytes | BIGINT | nullable |
| score | DOUBLE | nullable |
| quality | JSONB | nullable |
| renders | INTEGER |  |
| created_at | DATETIME |  |

unique(job_id, rank)  
index ix_clips_job_id(job_id)

## narrations

Recorded or generated narrations. `tts_key` identifies a generated one, so the same text is never paid twice.

| Column | Type | Notes |
|---|---|---|
| id | VARCHAR(12) | primary key |
| owner | VARCHAR(80) |  |
| kind | VARCHAR(12) |  |
| name | VARCHAR(300) |  |
| path | TEXT |  |
| sha256 | VARCHAR(64) |  |
| duration | DOUBLE |  |
| script | TEXT | nullable |
| provider | VARCHAR(20) | nullable |
| voice | VARCHAR(80) | nullable |
| tts_key | VARCHAR(64) | nullable |
| created_at | DATETIME |  |

## story_ideas

Every story the agent told, so it does not tell it again.

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | primary key |
| owner | VARCHAR(80) |  |
| job_id | VARCHAR(12) |  |
| genre | VARCHAR(20) |  |
| title | VARCHAR(200) |  |
| premise | TEXT |  |
| script | TEXT |  |
| created_at | DATETIME |  |

## schedules

Automatic daily videos. `last_slot` is claimed before a video starts, so a slot runs once.

| Column | Type | Notes |
|---|---|---|
| id | VARCHAR(12) | primary key |
| owner | VARCHAR(80) |  |
| platform | VARCHAR(20) |  |
| chat_id | VARCHAR(40) |  |
| per_day | INTEGER |  |
| genres | JSONB |  |
| topic | TEXT |  |
| seconds | INTEGER |  |
| first_hour | INTEGER |  |
| last_hour | INTEGER |  |
| timezone | VARCHAR(60) |  |
| active | BOOLEAN |  |
| made | INTEGER |  |
| last_slot | DATETIME | nullable |
| created_at | DATETIME |  |

## Changing the schema

Edit `database/models.py`, then `.venv/bin/alembic revision --autogenerate -m "what changed"`, review the file, and run the installer (or `alembic upgrade head`).
