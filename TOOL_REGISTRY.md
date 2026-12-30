# Tool registry

The complete list of actions the model can request (`tools/registry.py`). There is deliberately no shell, file-write, browse, publish or purchase tool.

Every call: arguments validated against a typed schema (unknown fields rejected) → runs as the requesting user → written to `tool_calls`.
**Approval** means the call only creates a request; the action runs when the user presses Approve (or `/approve <id>`), once.

| Tool | Approval | Purpose | Arguments |
|---|---|---|---|
| `cancel_job` | no | Stop a queued or running job. Clips already finished are kept. | `job_id` |
| `create_clips` | no | Start a background job: transcribe the video, find the best moments, edit, quality-check and deliver finished clips to this chat. Takes minutes to hours depending on length. Only call it when the user wants clips made. | `aspect`, `framing`, `captions`, `caption_position`, `highlight_color`, `background_color`, `progress_bar`, `watermark`, `logo`, `music`, `music_volume`, `normalize_audio`, `video`, `clip_count`, `min_seconds`, `max_seconds`, `focus` |
| `delete_original_video` | **yes** | Permanently delete an original source file. Always needs the user's approval, which is requested automatically. | `video_id` |
| `edit_clip` | no | Re-render one existing clip with a changed look or trimmed/extended start and end. The previous version is kept. | `aspect`, `framing`, `captions`, `caption_position`, `highlight_color`, `background_color`, `progress_bar`, `watermark`, `logo`, `music`, `music_volume`, `normalize_audio`, `clip_id`, `start_shift`, `end_shift` |
| `forget` | no | Delete a remembered item by its key. | `key` |
| `job_details` | no | Status, plan, clips and error of one job. | `job_id` |
| `list_assets` | no | Music and logo files available on the server. | – |
| `list_clips` | no | Finished clips, newest first, or those of one job. | `job_id` |
| `list_jobs` | no | Recent jobs with status and progress. | – |
| `list_videos` | no | List the source videos this user has added (newest first), plus files waiting in the server's upload folders. | – |
| `read_memory` | no | Everything remembered about this user: preferences, rules, notes, project facts. | – |
| `remember` | no | Save something for future conversations. Use when the user states a lasting preference or rule, not for one-off choices. | `kind`, `key`, `value` |
| `retry_job` | no | Resume a failed or cancelled job from its last completed step. | `job_id` |
| `send_clip` | no | Send an existing clip to this chat again. | `clip_id` |
| `usage` | no | AI spending today and this month against the budgets. | – |

## Adding a tool

```python
class MyArgs(Args):
    clip_id: str

@tool("my_tool", "What it does and when to use it.", MyArgs, sensitive=True, summary=lambda ctx, a: f"Do X to clip {a.clip_id}")
def _my_tool(ctx: Context, a: MyArgs):
    ...
```

Anything that publishes, spends money or destroys data must be `sensitive=True`. Look objects up through `ctx.owner` so users stay separated, and raise
`service.UserError` for problems the user should read.

## Media functions (not callable by the model)

`tools/ffmpeg.py` run, probe, frame reader · `files.py` path sandbox · `download.py` safe HTTPS fetch · `speech.py` transcription, diarization, sentences ·
`vision.py` cuts, faces, active speaker, crop path · `captions.py` ASS themes · `render.py` audio and video · `quality.py` measurements
