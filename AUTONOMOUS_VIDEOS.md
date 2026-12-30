# Autonomous videos

"Make me a 45-second Roblox Christmas story." The agent writes it, speaks it, finds the pictures, edits, checks and sends the MP4 with title, description and hashtags.

## Use

| Say | Or without the chat model |
|---|---|
| Make a scary Minecraft story | `/create minecraft 45 a scary story` |
| Create five videos | `/create roblox x5` (at most 10) |
| Make one video every day | `/schedule 1 roblox,scary 45 Europe/Zurich` |
| Stop the daily videos | `/schedule off` |
| Bigger captions, faster cuts, another voice, more energetic voice | plain language |
| Read sentence 3 again | plain language |

Genres: `roblox`, `minecraft`, `scary`, `mystery`, `funny`, `facts`, `custom`. Length 10 to 180 seconds.
Videos are only sent to your chat, never posted.

## Where the pictures come from

Tried in the order of `VISUAL_SOURCES`. **At least one must be ready.** Otherwise the agent says what is missing and makes no video.

| Source | Needs | Notes |
|---|---|---|
| `generated` | `FAL_KEY`, `VIDEO_MODEL`, `VIDEO_USD_PER_SECOND`, `VISUAL_BUDGET_USD` above 0 | Paid, off by default. Orders are saved before waiting, so a restart does not pay twice |
| `library` | Your recordings in `storage/library/<game>/`, or sent in the chat | Catalogued by game, environment, activity and look. Recently shown scenes are avoided |
| `stock` | Free `PEXELS_API_KEY` | Credited in the description. Not used for Roblox, Minecraft or other named games unless you ask |

For Roblox and Minecraft, ten or more minutes of varied gameplay in the library is the practical start. Use only footage you may use.

## Script

Claude writes to a word count that fits the voice. Code checks length, hook and similarity to earlier stories; a separate strict reading marks story and hook, and
weak drafts are rewritten (`SCRIPT_REWRITES`). Stories are labelled as fiction. `facts` videos drop claims the second reading doubts, **but nothing is checked
against sources: verify before posting.**

## Voice, music, effects

- Each sentence is its own recording with its own delivery. Unclear ones are recorded a second time; single ones can be replaced later.
- The free local voice supports pace and pauses. ElevenLabs adds real emotional delivery: set `TTS_PROVIDER=elevenlabs`, `ELEVENLABS_API_KEY` and `TTS_VOICE`.
- Music and effects are synthesised by the program, so there are no rights to clear. Files in `assets/music` can be chosen by name. A file in `assets/sfx` whose
  name starts with an effect (`whoosh`, `impact`, `riser`, `pop`, `ding`, `sting`, `heartbeat`, `glitch`) replaces it.

## Quality check

Ten marks from 1 to 10; every one must reach `STORY_MIN_SCORE` (8).

| Mark | Based on |
|---|---|
| Story, opening hook | second reading by Claude |
| Narration | pace, melody, words understood on a second listen, pauses. Not how human it sounds: that is for your ears |
| Audio mix | loudness, peaks, distance between voice and music |
| Caption timing | measured against the speech in the finished file |
| Caption look, footage fit, picture quality, editing | Claude looking at one picture per shot, lowered by measured faults |
| Overall | average, limited by the weakest mark |

Faults it can fix (shots, caption position, caption timing, music level) are corrected and rendered again, up to `QC_MAX_CORRECTIONS` times. If a mark stays low or
could not be given, the video is still sent, **labelled as not passed**.

## Schedule

Start times are spread between the first and last hour (default 9 to 20) in your time zone. A start missed by more than three hours is skipped. The daily budget
stops everything.

## Not yet proven

Real Claude scripts, real gameplay, fal.ai, Pexels and hosted voices have not been run with real keys; tests use local stand-ins for them.
