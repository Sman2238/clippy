"""Gaming Story Mode in the tool registry. Imported by tools/registry.py."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, create_model

from agent import autopilot, story_service
from tools import story_captions, voice
from tools.registry import Args, Context, tool
from tools.story_specs import DEFAULT_SECONDS, GENRES, MOODS, NULLABLE, Genre, Origin, StoryStyle

_optional = {k: (f.annotation | None, Field(None, description=(f.description or "") + (" 'none' resets it" if k in NULLABLE else ""))) for k, f in StoryStyle.model_fields.items()}
StorySettings = create_model("StorySettings", __base__=Args, __doc__="Leave everything the user did not mention unset.", **_optional)
KEYS = tuple(StoryStyle.model_fields)


def _changes(a) -> dict:
    return {k: getattr(a, k) for k in KEYS}


class CreateStoryArgs(Args):
    videos: list[str] | None = Field(None, description="Gameplay: video ids, server file names or https links. Unset = everything sent since the last story, else the last story's footage")
    narration: str | None = Field(None, description="Narration id, server audio file, or 'latest'. Unset with a script = the script is read out by a generated voice")
    script: str | None = Field(None, description="The user's story text, word for word. With a narration it only corrects the caption spelling")
    wishes: str | None = Field(None, description="What to show or avoid, in the user's terms")
    settings: StorySettings | None = None


@tool("create_story", "Gaming Story Mode: start a background job that turns gameplay footage plus narration (a recording, or a script that is read out) into one finished "
      "vertical video with word-by-word captions and fast cuts matched to the story. Use it for gameplay plus a story or voiceover; use create_clips for finding highlights in talk "
      "videos.", CreateStoryArgs)
def _create(ctx: Context, a: CreateStoryArgs):
    script = story_service.verbatim(a.script, ctx.message) if a.script else None
    job, created = story_service.create_story(ctx.owner, ctx.platform, ctx.chat_id, videos=a.videos, narration=a.narration, script=script, changes=_changes(a.settings) if a.settings else {},
                                              wishes=a.wishes or "", instructions=ctx.message)
    p = job.plan["story"]
    return {"job": job.id, "note": "started" if created else "an identical job is already running", "gameplay_videos": len(p["videos"]),
            "narration": p["narration"] or "generated from the script", "settings": p["style"]}


class EditStoryArgs(Args):
    story: str = Field("latest", description="Story id or 'latest'")
    settings: StorySettings | None = Field(None, description="Only what changes. Relative wishes ('bigger', 'faster') are relative to the story's current settings")
    replace_shots: list[int] | None = Field(None, description="Numbers of shots that need a different picture; see story_details. 3D scenes are made anew as described in wishes")
    add_videos: list[str] | None = Field(None, description="The user's own footage to use instead, for replace_shots or the whole story")
    narration: str | None = None
    script: str | None = Field(None, description="A new script, read out by the generated voice")
    reshuffle: bool = Field(False, description="Choose all footage anew, or make all 3D scenes anew")
    respeak: list[int] | None = Field(None, description="Numbers of sentences to record again in another reading; see story_details. Only for stories written by create_video")
    wishes: str | None = Field(None, description="New guidance on what footage to show")


@tool("edit_story", "Make a new version of a finished story video: captions, pacing, zoom, music, voice, or other footage for some shots. Everything not mentioned stays exactly the same; "
      "with no change at all the video is reproduced as it was. Older versions are kept.", EditStoryArgs)
def _edit(ctx: Context, a: EditStoryArgs):
    job, created = story_service.edit_story(ctx.owner, ctx.platform, ctx.chat_id, a.story, changes=_changes(a.settings) if a.settings else {}, replace_shots=a.replace_shots,
                                            add_videos=a.add_videos, narration=a.narration, script=story_service.verbatim(a.script, ctx.message) if a.script else None,
                                            reshuffle=a.reshuffle, respeak=a.respeak, wishes=a.wishes or "", instructions=ctx.message)
    return {"job": job.id, "note": "started" if created else "already running", "settings": job.plan["story"]["style"]}


class StoryArgs(Args):
    story: str = Field("latest", description="Story id or 'latest'")


@tool("story_details", "Settings, numbered shot list and quality report of a finished story video.", StoryArgs)
def _details(ctx: Context, a: StoryArgs):
    return story_service.summary(story_service.get_story(ctx.owner, a.story), shots=True)


@tool("list_stories", "Finished story videos, newest first, with their settings.")
def _list(ctx: Context, _: Args):
    return [story_service.summary(c) for c in story_service.list_stories(ctx.owner)]


class CreateVideoArgs(Args):
    genre: Genre = Field("custom", description="roblox, minecraft, scary, mystery (gaming mysteries), funny, facts (true facts, no fiction), custom (anything else)")
    topic: str | None = Field(None, description="What it should be about, in the user's words; unset = invent freely")
    seconds: int | None = Field(None, ge=10, le=180, description=f"Length; default {DEFAULT_SECONDS}")
    count: int = Field(1, ge=1, le=autopilot.MAX_AT_ONCE, description="How many different videos")
    visuals: list[Origin] | None = Field(None, description="Only if the user asks for a particular source: scenes (3D animation made here, free, the default), generated (AI clips, also when they say Kling), library (own gameplay), stock (licensed)")
    settings: StorySettings | None = None


@tool("create_video", "Fully autonomous: invent an original story, write and speak it, find or generate the pictures, edit, check and send the finished video. Use it when the user asks for a "
      "video or story and gives neither narration nor script ('make me a Roblox Christmas story', 'create five videos'). For 'another one with a different voice' repeat the "
      "last genre and topic with that setting.", CreateVideoArgs)
def _create_video(ctx: Context, a: CreateVideoArgs):
    jobs = autopilot.create(ctx.owner, ctx.platform, ctx.chat_id, genre=a.genre, topic=a.topic or "", seconds=a.seconds or DEFAULT_SECONDS, count=a.count, visual_sources=a.visuals,
                            changes=_changes(a.settings) if a.settings else {}, instructions=ctx.message)
    return {"jobs": [j.id for j in jobs], "note": "started; progress and the finished video arrive by themselves", "settings": jobs[0].plan["story"]["style"]}


class ScheduleArgs(Args):
    action: Literal["set", "pause", "resume", "show"] = Field(description="'set' replaces the whole schedule: include what should stay as it is")
    per_day: int | None = Field(None, ge=1, le=autopilot.MAX_AT_ONCE)
    genres: list[Genre] | None = Field(None, description="Taken in turn")
    seconds: int | None = Field(None, ge=10, le=180)
    topic: str | None = None
    first_hour: int | None = Field(None, ge=0, le=23, description="Hour of the first video of the day, local time; default 9")
    last_hour: int | None = Field(None, ge=0, le=23, description="Hour of the last one; default 20")
    timezone: str | None = Field(None, description="IANA name such as Europe/Zurich. Ask if unknown and hours matter; default UTC")


@tool("schedule_videos", "Make videos automatically every day ('make one video every day'), or show, pause or resume that. Only when the user asks for it: every video costs AI budget. Videos are "
      "sent to this chat and never posted.", ScheduleArgs)
def _schedule(ctx: Context, a: ScheduleArgs):
    x = autopilot.current(ctx.owner)
    if a.action == "set":
        given = {k: v for k, v in a.model_dump(exclude={"action"}).items() if v is not None}
        old = {k: getattr(x, k) for k in ("per_day", "genres", "seconds", "topic", "first_hour", "last_hour", "timezone")} if x else {"per_day": 1, "genres": ["custom"]}
        x = autopilot.schedule(ctx.owner, ctx.platform, ctx.chat_id, **(old | given))
    elif a.action != "show":
        x = autopilot.pause(ctx.owner, a.action == "resume")
    return autopilot.describe(x) if x else "There is no schedule."


@tool("footage_library", "The user's own gameplay by game, environment and activity, and which picture sources are ready to use.")
def _footage(ctx: Context, _: Args):
    return story_service.library(ctx.owner)


def assets() -> dict:
    return {"caption_fonts": list(story_captions.fonts()), "local_voices": list(voice.LOCAL_VOICES), "openai_voices": list(voice.OPENAI_VOICES), "music_moods": [f"mood:{m}" for m in MOODS], "genres": list(GENRES)}
