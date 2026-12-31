# Auto Clipper

Autonomous video clipping agent, controlled by Telegram (Discord optional), running on the user's Linux server in `/opt/auto-clipper`.
Not a website. Start with ARCHITECTURE.md, then GAMING_STORY_MODE.md and AUTONOMOUS_VIDEOS.md; status and TODO live in DEVELOPMENT_ROADMAP.md: keep both current.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python deploy/fetch_models.py --whisper
deploy/dev_services.sh start          # PostgreSQL :5440 and Redis :6390, throwaway
.venv/bin/pytest -m "not slow"        # needs ffmpeg and espeak-ng
.venv/bin/pytest                      # everything; ~5 min on 4 cores
.venv/bin/alembic revision --autogenerate -m "..."   # after changing database/models.py
```

Set `PYTEST_SUITE=a..g` to run test files side by side: each letter gets its own database.

## Rules

- Never delete or modify an original video except through the approval flow in `tools/registry.py`.
- The model gets no shell and no raw paths. New abilities go through the registry; publishing, spending or destroying needs `sensitive=True`.
- Only `tools/ffmpeg.py` starts processes, always with argument lists; the exceptions are the offline renderers in `tools/scenes.py` (browser) and `tools/blocky.py` (Blender). User text never enters a filter graph or an unescaped ASS line.
- Every user- or model-supplied path goes through `tools/files.py`, every URL through `tools/download.py`.
- 3D scenes: Claude only fills in the form in `tools/scenes.py`. New words need the list there, the drawing in `tools/stage/`, and pass `tests/test_scenes.py`. Raise `VERSION` when looks change.
- Claude chooses sentences and writes stories; code computes timestamps, cuts and cues.
- Quality marks: measure what can be measured, leave the rest unrated if nobody judged it. An unrated or low mark means not passed.
- Only use footage the user supplied, generated for the job, or licensed stock with its credit stored in `videos.license`.
- Paid pictures and voices go through `llm.check_daily_budget` and `record_cost`; order once, checkpoint, then collect.
- Workers write through `Runner._update` (ownership token). Long steps must poll `cancelled` and checkpoint when done.
- Secrets only in `.env`. Tests must not call real APIs; `tests/fakes.py` speaks the wire formats.
- On the server, stay away from `trading-api` and everything else that is not `auto-clipper-*`.
- Don't call something working until a test or a real run shows it.
