# Gaming Story Mode

Send gameplay and a narration (or a written script); get a vertical story video with word-timed captions and fast cuts.
Everything is edited on your server with FFmpeg.

## Use

1. Send one or more gameplay videos.
2. Send a voice message, an audio file, or the script as text ("make a story with this script: …").
3. Change it by chat: "bigger captions", "faster cuts", "replace shot 4", "use the bella voice".

`/story` does the same without natural language. `/settings story …` stores lasting preferences. Every finished video has a `.project.json` beside it, and
rendering the same project again gives the same frames.

## How it is made

| Step | What happens |
|---|---|
| Voice | Your recording, or the script read by the narrator voice. Long pauses are shortened |
| Words | Each word is timed by forced alignment against the script, or by Whisper when there is none |
| Footage | Usable moments are measured (menus, black frames and freezes excluded) and described by Claude once per file |
| Match | Claude proposes moments per phrase; code decides cuts and avoids repeats |
| Render | 1080×1920, 30 fps, H.264 around 14 Mbps, AAC, about -14 LUFS, peak below -1 dBTP |
| Check | Caption timing, loudness, black or frozen frames, repeats and a visual review; faulty shots are replaced and it is rendered again |

If Claude is unreachable, footage is chosen by motion alone and the message says so.

## Voices

`TTS_PROVIDER=local` is free and runs on the server. `elevenlabs` and `openai` need a key in `.env` and bill your account there.
**Neither hosted voice has been used with a real key yet.**

## Limits

- The reference video was a custom 3D animation in which every shot was made for its line. Ordinary gameplay can only be matched to the closest moment.
- The reference recording had no sound, so its narration style could not be studied.
- Local narrator voices are English only.
