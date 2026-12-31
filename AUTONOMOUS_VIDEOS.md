# Autonomous videos

"Make me a Roblox Christmas story." The agent writes it, speaks it, finds the pictures, edits, checks and sends the MP4 with title, description and hashtags.

## Use

| Say | Or without the chat model |
|---|---|
| Make a scary Minecraft story | `/create minecraft 100 a scary story` |
| Create five videos | `/create roblox x5` (at most 10) |
| Make one video every day | `/schedule 1 roblox,scary 100 Europe/Zurich` |
| Stop the daily videos | `/schedule off` |
| Bigger captions, faster cuts, another voice, more energetic voice | plain language |
| Read sentence 3 again | plain language |
| Make shot 4 again and show the castle | plain language |
| Use my gameplay | plain language |

Genres: `roblox`, `minecraft`, `scary`, `mystery`, `funny`, `facts`, `custom`. Length 10 to 180 seconds; without a length, about 110.
Videos are only sent to your chat, never posted.

## The cheapest setup

This is the default. Only Claude costs anything, estimated at two to five cents per video with `claude-haiku-5-5`.

| Part | Free choice |
|---|---|
| Voice | `TTS_PROVIDER=local` |
| Pictures | 3D scenes animated on your server; or your own recordings, or a free Pexels key |
| Music, effects, captions, rendering | made on your server |
| Kling, ElevenLabs | off until you set a key and, for Kling, a budget |

If the stories feel weak, set `CLAUDE_WRITER_MODEL=claude-sonnet-5-6`: only the scripts then cost more, a few cents each.

## Where the pictures come from

Tried in the order of `VISUAL_SOURCES`. **At least one must be ready.** Otherwise the agent says what is missing and makes no video.

| Source | Needs | Notes |
|---|---|---|
| `scenes` | Nothing: the installer sets it up | **Default.** Toy-like 3D animation, one scene per sentence. Free |
| `generated` | `KLING_API_KEY` and `VISUAL_BUDGET_USD` above 0 (or `FAL_KEY`, `VIDEO_MODEL`, `VIDEO_USD_PER_SECOND`) | Paid, off by default. A restart does not pay twice |
| `library` | Your recordings in `storage/library/<game>/`, or sent in the chat | Catalogued by game, environment, activity and look. Recently shown scenes are avoided |
| `stock` | Free `PEXELS_API_KEY` | Credited in the description. Not used for Roblox, Minecraft or other named games unless you ask |

### 3D scenes

Claude describes a scene for every sentence: who, where, doing what, with which face, what is on the set, where the camera stands and what happens. It can only choose from
fixed lists: 32 places, 17 kinds of figures, 11 outfits, 7 hairstyles, 71 things, 32 actions, 11 faces, weather, light and events. Code checks the description, arranges the set,
frames it so that nothing important is cut off, and films it at 720×1280. Signs, screens and letters can carry up to 24 characters, and a short text such as `-1` can float above a head.
Faces blink, cry and talk. Backgrounds are slightly out of focus and lights glow, like in a film.

- Every scene is a file of its own. After a crash or a change only the missing scenes are filmed.
- A scene the quality check rejects is described and filmed again. "Make shot 4 again" does the same.
- Filming 49 scenes, almost two minutes of story, took roughly six to eight minutes on 4 cores with four browsers; on fewer cores it takes several times longer. On a slow server set `SCENE_FPS=15`.
- The style is original. It resembles block games but uses no brand, logo or existing character.
- To use your recordings first, put `library` at the front of `VISUAL_SOURCES`, or ask for it.

### Your own gameplay

For Roblox and Minecraft, ten or more minutes of varied gameplay in the library is the practical start. Use only footage you may use.

### Kling

The best-looking source: every sentence gets a shot made for it, as long as the sentence, with the same style and character throughout.

1. Create an API key on Kling's developer platform and add API balance. **Credits in the Kling app do not count for the API.**
2. In `.env`: `KLING_API_KEY=…` and, for example, `VISUAL_BUDGET_USD=6`. Restart the services.

| Model | 45 seconds at 720p | at 1080p |
|---|---|---|
| `kling-3.0` (default, 720p) | about $4.50 | about $6 |
| `kling-3.0-turbo` | about $6 | about $7.50 |
| `kling-4.0-flash` | about $5 | – |
| `kling-4.0` | about $8.50 | about $12.50 |

These include rounding each shot up to whole seconds. **The default length is about 110 seconds, two and a half times as much**: ask for a length, or set the budget accordingly. With a smaller budget the shots get shorter and are reused more. The cost also counts against
`DAILY_BUDGET_USD` (10): raise it for more than two such videos a day.
Kling is only used when the sources before it cannot deliver. To prefer it, put `generated` first in `VISUAL_SOURCES`, or ask for "Kling pictures".

### Blender studio (blocky characters, first stage)

`SCENE_RENDERER=blender` films the same scene descriptions with Blender instead of the browser. `tools/blender/` holds one reusable character (six blocks on a skeleton; clothes, hair, skin, hats,
glasses, colours, size and face are options), its moves (idle, walk, run, jump, wave, talk, turn, sit, throw, fall, doze and a few held poses), three sets and the cameras (wide, medium, close, extreme, low,
high, over the shoulder; push, pull, slide, orbit, rise, shake). Positions, turning towards each other, move changes, blinking, mouth and camera distance are decided by code.

- Sets: a village (snow or green), a hall with a counter (bank, shop, office) and a street with a public building. All other places are played in one of them.
- Things: seats, table, box, present, plant, sign, clock, car (glowing = police), money bag, and in the hand letter, coin, phone, medal, book, lantern, key. Others are left out and logged.
- Not yet: animals and creatures (played by people), weather other than snow and confetti, most hats besides cap, beanie, top hat and Santa hat.

Therefore the browser is still the default.

Setting it up by hand (the installer does not do it yet), about 1 GB:

```bash
sudo apt-get install -y libegl1 libegl-mesa0 libgl1-mesa-dri
```
```bash
uv venv -p 3.13 /opt/auto-clipper/models/blender
```
```bash
uv pip install -p /opt/auto-clipper/models/blender/bin/python bpy==5.2.6
```

Speed without a graphics card, measured on 4 cores: about 0.6 s per picture, that is 16 s of work for each second of film; a two-minute story takes roughly half an hour to film. `SCENE_FPS=15` makes it a third shorter.

## Script

Stories come in two forms: a strange rule with growing danger (scary, mysterious, sad, epic), and a comedy in which "you" completely misunderstand a disaster (funny, and the default without a clear mood).

Stories follow the form that works best for this kind of video: one strange rule of the world, short examples, a personal stake, a clue planted early, a turn that
changes the meaning of what came before. A danger grows in steps, and the video ends on its climax: the last sentence is the most intense moment, with nothing after it. A second look at the script scores hook, story and climax separately; a script that ends quietly is written again. The music grows with the story. Sentences are short, so the picture changes often.

Claude writes to a word count that fits the voice. Code checks length, hook and similarity to earlier stories; a separate strict reading marks story and hook, and
weak drafts are rewritten (`SCRIPT_REWRITES`). Stories are labelled as fiction. `facts` videos drop claims the second reading doubts, **but nothing is checked
against sources: verify before posting.**

## Voice, music, effects

- Each sentence is its own recording with its own delivery. Unclear ones are recorded a second time; single ones can be replaced later.
- Characters can speak their own lines. With the free local voice, men, women, old people, children and villains each sound different and their mouths move. With ElevenLabs or
  OpenAI the one voice you chose speaks all lines.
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

Real Claude scripts, real gameplay, Kling, fal.ai, Pexels and hosted voices have not been run with real keys; tests use local stand-ins for them.
