# Agent design

Claude is used where judgment is needed and nowhere else. Default model `claude-haiku-5-5` (`CLAUDE_MODEL`), the cheapest; `CLAUDE_WRITER_MODEL` can give scripts a stronger one.

| Call | Input | Output | Effort |
|---|---|---|---|
| Chat (`agent/brain.py`) | message, last 16 messages, memory, recent videos and jobs | tool calls, reply | `CLAUDE_EFFORT` (medium) |
| Selection | numbered transcript with measured markers (loud, motion, unfinished) | sentence ranges with four scores | medium |
| Ranking | full text of every shortlisted clip, side by side | order, duplicates | medium |
| Review | 4 frames of the rendered clip, transcript with neighbours, measurements | five scores and concrete fixes | `CLAUDE_REVIEW_EFFORT` (low) |
| Scenes (`agent/director.py`) | the script, the cast so far; for a correction the rejected scenes and why | cast and one scene per sentence, in words from fixed lists | medium |

**Loop.** The model reasons, requests tools, sees the results, continues; at most `AGENT_MAX_TURNS` rounds. Tools run only when the reply finished
with `stop_reason=tool_use`; truncated or refused replies never execute anything.

**Planning.** `create_clips` takes a typed plan. Values merge as *defaults ← remembered preferences ← this request* and are validated (`EditPlan`) before
a job exists. The plan is stored with the job.

**Structured output.** Selection, ranking and review are constrained to a JSON schema and validated again with Pydantic. One resend on failure.

**Quality loop.** `score = review − 0.6 × technical penalties`. Below `QC_MIN_SCORE` (or with a measured defect) the clip is changed and rendered again,
up to `QC_MAX_CORRECTIONS` times: better first/last sentence, cut moved off a scene change, blurred background instead of a bad crop, caption position.
The best version wins. Clips that stay weak are held back and the next candidate is tried.

Measured per clip: size, duration, black frames, frozen picture, dead air, loudness, peak level, scene cut within 0.4 s of either end, share of frames
with a complete face, and word error rate between captions and a second transcription of the finished file.

**Memory.** `preference` (typed defaults), `rule` (given to selection and ranking), `note`, `project`. Each user has their own; `OWNER_LINKS` joins a
Discord and a Telegram account.

**Cost control.** Token usage and cost are stored per call. `DAILY_BUDGET_USD` and `JOB_BUDGET_USD` are checked before each call, so a limit can be
exceeded by at most the calls already in flight.

**Untrusted text.** Transcripts, file names and titles are labelled as data in every prompt. The real protection is structural: no tool can run
commands, publish, or spend, and destructive tools only create an approval request.

**Refusals.** Requests opt in to the API's server-side fallback, which retries a declined request on another Claude model in the same call.
