"""Gaming Story Mode in the tool registry. Imported by tools/registry.py."""
from __future__ import annotations

from pydantic import Field, create_model

from agent import story_service
from tools import story_captions, voice
from tools.registry import Args, Context, tool
from tools.story_specs import NULLABLE, StoryStyle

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
    replace_shots: list[int] | None = Field(None, description="Numbers of shots that need different footage; see story_details")
    add_videos: list[str] | None = None
    narration: str | None = None
    script: str | None = Field(None, description="A new script, read out by the generated voice")
    reshuffle: bool = Field(False, description="Choose all footage anew")
    wishes: str | None = Field(None, description="New guidance on what footage to show")


@tool("edit_story", "Make a new version of a finished story video: captions, pacing, zoom, music, voice, or other footage for some shots. Everything not mentioned stays exactly the same; "
      "with no change at all the video is reproduced as it was. Older versions are kept.", EditStoryArgs)
def _edit(ctx: Context, a: EditStoryArgs):
    job, created = story_service.edit_story(ctx.owner, ctx.platform, ctx.chat_id, a.story, changes=_changes(a.settings) if a.settings else {}, replace_shots=a.replace_shots,
                                            add_videos=a.add_videos, narration=a.narration, script=story_service.verbatim(a.script, ctx.message) if a.script else None,
                                            reshuffle=a.reshuffle, wishes=a.wishes or "", instructions=ctx.message)
    return {"job": job.id, "note": "started" if created else "already running", "settings": job.plan["story"]["style"]}


class StoryArgs(Args):
    story: str = Field("latest", description="Story id or 'latest'")


@tool("story_details", "Settings, numbered shot list and quality report of a finished story video.", StoryArgs)
def _details(ctx: Context, a: StoryArgs):
    return story_service.summary(story_service.get_story(ctx.owner, a.story), shots=True)


@tool("list_stories", "Finished story videos, newest first, with their settings.")
def _list(ctx: Context, _: Args):
    return [story_service.summary(c) for c in story_service.list_stories(ctx.owner)]


def assets() -> dict:
    return {"caption_fonts": list(story_captions.fonts()), "local_voices": list(voice.LOCAL_VOICES), "openai_voices": list(voice.OPENAI_VOICES)}
