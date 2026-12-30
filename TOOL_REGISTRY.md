# Tool registry

The complete list of actions the model can request (`tools/registry.py`). There is deliberately no shell, file-write, browse, publish or purchase tool.

Every call: arguments validated against a typed schema (unknown fields rejected) → runs as the requesting user → written to `tool_calls`.
**Approval** means the call only creates a request; the action runs when the user presses Approve (or `/approve <id>`), once.

| Tool | Approval | Purpose | Arguments |
|---|---|---|---|
| `cancel_job` | no | Stop a queued or running job. Clips already finished are kept. | `job_id` |
| `create_clips` | no | Start a background job: transcribe the video, find the best moments, edit, quality-check and deliver finished clips to this chat. Takes minutes to hours depending on length. Only call it when the user wants clips made. | `aspect`, `framing`, `captions`, `caption_position`, `highlight_color`, `background_color`, `progress_bar`, `watermark`, `logo`, `music`, `music_volume`, `normalize_audio`, `video`, `clip_count`, `min_seconds`, `max_seconds`, `focus` |
| `create_story` | no | Gaming Story Mode: start a background job that turns gameplay footage plus narration (a recording, or a script that is read out) into one finished vertical video with word-by-word captions and fast cuts matched to the story. Use it for gameplay plus a story or voiceover; use create_clips for finding highlights in talk videos. | `videos`, `narration`, `script`, `wishes`, `settings` |
| `create_video` | no | Fully autonomous: invent an original story, write and speak it, find or generate the pictures, edit, check and send the finished video. Use it when the user asks for a video or story and gives neither narration nor script ('make me a 45-second Roblox Christmas story', 'create five videos'). For 'another one with a different voice' repeat the last genre and topic with that setting. | `genre`, `topic`, `seconds`, `count`, `visuals`, `settings` |
| `delete_original_video` | **yes** | Permanently delete an original source file. Always needs the user's approval, which is requested automatically. | `video_id` |
| `edit_clip` | no | Re-render one existing clip with a changed look or trimmed/extended start and end. The previous version is kept. | `aspect`, `framing`, `captions`, `caption_position`, `highlight_color`, `background_color`, `progress_bar`, `watermark`, `logo`, `music`, `music_volume`, `normalize_audio`, `clip_id`, `start_shift`, `end_shift` |
| `edit_story` | no | Make a new version of a finished story video: captions, pacing, zoom, music, voice, or other footage for some shots. Everything not mentioned stays exactly the same; with no change at all the video is reproduced as it was. Older versions are kept. | `story`, `settings`, `replace_shots`, `add_videos`, `narration`, `script`, `reshuffle`, `respeak`, `wishes` |
| `footage_library` | no | The user's own gameplay by game, environment and activity, and which picture sources are ready to use. | – |
| `forget` | no | Delete a remembered item by its key. | `key` |
| `job_details` | no | Status, plan, clips and error of one job. | `job_id` |
| `list_assets` | no | Music, logos, caption fonts and narrator voices available on the server. | – |
| `list_clips` | no | Finished clips, newest first, or those of one job. | `job_id` |
| `list_jobs` | no | Recent jobs with status and progress. | – |
| `list_stories` | no | Finished story videos, newest first, with their settings. | – |
| `list_videos` | no | List the source videos this user has added (newest first), plus files waiting in the server's upload folders. | – |
| `read_memory` | no | Everything remembered about this user: preferences, rules, notes, project facts. | – |
| `remember` | no | Save something for future conversations. Use when the user states a lasting preference or rule, not for one-off choices. | `kind`, `key`, `value` |
| `retry_job` | no | Resume a failed or cancelled job from its last completed step. | `job_id` |
| `schedule_videos` | no | Make videos automatically every day ('make one video every day'), or show, pause or resume that. Only when the user asks for it: every video costs AI budget. Videos are sent to this chat and never posted. | `action`, `per_day`, `genres`, `seconds`, `topic`, `first_hour`, `last_hour`, `timezone` |
| `send_clip` | no | Send an existing clip to this chat again. | `clip_id` |
| `story_details` | no | Settings, numbered shot list and quality report of a finished story video. | `story` |
| `usage` | no | AI spending today and this month against the budgets. | – |

## Adding a tool

```python
class MyArgs(Args):
    clip_id: str

@tool("my_tool", "What it does and when to use it.", MyArgs, sensitive=True, summary=lambda ctx, a: f"Do X to clip {a.clip_id}")
def _my_tool(ctx: Context, a: MyArgs):
    ...
```

`create_video` and `schedule_videos` can use paid services only within budgets the server owner set in `.env`; generated clips are off by default.

Anything that publishes, spends money or destroys data must be `sensitive=True`. Look objects up through `ctx.owner` so users stay separated, and raise
`service.UserError` for problems the user should read.

## Media functions (not callable by the model)

`tools/ffmpeg.py` run, probe, frame reader · `files.py` path sandbox · `download.py` safe HTTPS fetch · `speech.py` transcription, diarization, sentences ·
`vision.py` cuts, faces, active speaker, crop path · `captions.py` ASS themes · `render.py` audio and video · `quality.py` measurements ·
story videos: `voice.py` `aligner.py` `narration.py` `footage.py` `visuals.py` `timeline.py` `sound.py` `story_captions.py` `story_render.py` `story_quality.py`
