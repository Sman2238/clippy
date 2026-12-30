"""Real worker and bot processes, killed and restarted like a server would."""
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from agent import memory, service
from agent.service import redis_client
from database.models import Clip, Notification
from database.session import session_scope

ROOT = Path(__file__).resolve().parent.parent
O = "telegram:42"
pytestmark = pytest.mark.slow


@pytest.fixture
def spawn():
    procs = []

    def go(kind, **env):
        cmd = {"worker": ["-m", "celery", "-A", "workers.celery_app", "worker", "-B", "-c", "1", "-Q", "clips"], "telegram": ["-m", "bots.telegram_bot"]}[kind]
        p = subprocess.Popen([sys.executable, *cmd], cwd=ROOT, env=os.environ | env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(p)
        return p
    yield go
    for p in procs:
        kill(p)


def kill(p):
    """SIGKILL the whole group: what a power cut looks like to the application."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    p.wait()


def tool(name, **args):
    return [{"type": "tool_use", "name": name, "input": args}]


def test_telegram_conversation_to_finished_clips(video, fakes, spawn):
    spawn("telegram")
    spawn("worker")
    fakes.push_message("hello", user=666)  # stranger
    fakes.push_message("/start", user=666)
    fakes.chat_script = [tool("create_clips", video="latest", clip_count=1, min_seconds=10, max_seconds=30, captions="box"),
                         [{"type": "text", "text": "On it: one vertical clip."}]]
    fakes.push_message("Find the best moment, 10-30 seconds, vertical, purple captions")
    fakes.fail_methods["sendVideo"] = 1  # first upload fails; the outbox must try again
    name, form = fakes.wait(lambda: next(((m, f) for m, f in fakes.sent if m == "sendVideo"), None), 100, "the clip")
    assert form["chat_id"] == "42" and form["video"][4:8] == b"ftyp" and "$40k" in form["caption"]
    fakes.wait(lambda: any("finished: 1 clip" in t for t in fakes.texts()), 20, "the summary")
    assert "On it: one vertical clip." in fakes.texts() and fakes.texts("editMessageText")  # live progress
    strangers = [f["text"] for m, f in fakes.sent if f["chat_id"] == "666"]
    assert strangers == ["This is a private bot. Your Telegram user ID is 666."]
    # approval buttons
    fakes.chat_script = [tool("delete_original_video", video_id=video.id), [{"type": "text", "text": "Please confirm below."}]]
    fakes.push_message("delete the original")
    ask = fakes.wait(lambda: next((f for m, f in fakes.sent if "reply_markup" in f), None), 20, "approval")
    data = __import__("json").loads(ask["reply_markup"])["inline_keyboard"][0]
    fakes.push_button(data[1]["callback_data"], ask["_message"])
    fakes.wait(lambda: any("nothing was changed" in t for t in fakes.texts("editMessageText")), 20, "denial")
    assert Path(video.path).exists()
    from workers.health import report

    ok, checks = report()
    assert ok, checks


def test_video_upload_through_telegram(podcast, fakes, spawn):
    spawn("telegram")
    media = {"file_id": str(podcast[0]), "file_unique_id": "u", "file_size": podcast[0].stat().st_size, "width": 1280, "height": 720, "duration": 45}
    fakes.push_message(video=media | {"file_name": "../../My Talk.mp4"})
    fakes.wait(lambda: any("Got “../../My Talk.mp4”" in t or "What should I make" in t for t in fakes.texts()), 40, "receipt")
    v = service.list_videos(O)[0]
    assert Path(v.path).name.startswith("My Talk")
    fakes.push_message(video=media | {"file_size": 900_000_000})
    fakes.wait(lambda: any("up to 20 MB" in t for t in fakes.texts()), 20, "size explanation")


def test_gameplay_album_and_voice_message_become_a_story(game_files, voiceover, fakes, spawn):
    """The whole path with nothing replaced except Claude and Telegram's servers: Whisper and the aligner run for real."""
    from database.models import Job

    spawn("telegram", STORY_AUTO_START="true")
    spawn("worker")
    for f in game_files:
        fakes.push_message(media_group_id="7", video={"file_id": str(f), "file_unique_id": f.name, "file_size": f.stat().st_size, "width": 1280, "height": 720, "duration": 20,
                                                      "file_name": f.name})
    fakes.wait(lambda: any("run1.mp4" in t and "run2.mp4" in t and "narration" in t for t in fakes.texts()), 40, "one receipt for the album")
    fakes.push_message(voice={"file_id": str(voiceover[0]), "file_unique_id": "v", "file_size": voiceover[0].stat().st_size, "duration": 20, "mime_type": "audio/ogg"})
    fakes.wait(lambda: any("Started your gaming story with 2 gameplay videos and your narration" in t for t in fakes.texts()), 40, "the automatic start")
    _, form = fakes.wait(lambda: next(((m, f) for m, f in fakes.sent if m == "sendVideo"), None), 280, "the finished story")
    assert form["chat_id"] == "42" and form["video"][4:8] == b"ftyp" and "The Dragon Run" in form["caption"]
    with session_scope() as s:
        c = s.query(Clip).join(Job).filter(Job.kind == "story").one()
    assert c.quality["technical"]["issues"] == [], c.quality
    said = " ".join(w["text"] for w in c.spec["story"]["words"]).lower()
    assert "three hours into this run" in said and "castle went dark" in said


def test_one_sentence_in_telegram_makes_a_video(gameplay, fakes, spawn):
    spawn("telegram")
    spawn("worker")
    fakes.chat_script = [tool("create_video", genre="roblox", topic="a Christmas story", seconds=14), [{"type": "text", "text": "On it. I'll send it here."}]]
    fakes.push_message("Make me a 14-second Roblox Christmas story.")
    _, form = fakes.wait(lambda: next(((m, f) for m, f in fakes.sent if m == "sendVideo"), None), 330, "the finished video")
    assert form["chat_id"] == "42" and form["video"][4:8] == b"ftyp" and "Story number 1" in form["caption"]
    fakes.wait(lambda: any("To paste under the video" in t for t in fakes.texts()), 20, "the summary")
    shown = " ".join(fakes.texts() + fakes.texts("editMessageText"))
    assert "14 s roblox video: a Christmas story" in shown and ("writing the story" in shown or "recording the narration" in shown)


def test_kill_minus_nine_mid_render_then_restart(video, fakes, spawn):
    j, _ = service.create_job(O, "telegram", "42", video.id, memory.build_plan(O, {"clip_count": 2, "min_seconds": 10, "max_seconds": 30}))
    w = spawn("worker")
    fakes.wait(lambda: len(service.get_job(O, j.id).clips) == 1 and service.get_job(O, j.id).progress > 84, 100, "first clip done, second rendering")
    first = service.get_job(O, j.id).clips[0]
    before = Path(first.path).stat().st_mtime_ns
    kill(w)
    redis_client().flushdb()  # and Redis lost its queue as well
    assert service.get_job(O, j.id).status == "running"
    spawn("worker")
    fakes.wait(lambda: service.get_job(O, j.id).status == "completed", 100, "completion after restart")
    j = service.get_job(O, j.id)
    assert [c.status for c in j.clips] == ["done", "done"]
    assert j.clips[0].id == first.id and Path(first.path).stat().st_mtime_ns == before  # not rendered twice
    with session_scope() as s:
        assert s.query(Notification).filter(Notification.clip_id.is_not(None)).count() == 2  # and not announced twice
        assert s.query(Clip).count() == 2
    selections = [r for r in fakes.claude_requests if r.get("output_config", {}).get("format", {}).get("schema", {}).get("title") == "Picks"]
    assert len(selections) == 1


async def test_link_server(video, fakes):
    from aiohttp.test_utils import TestClient, TestServer

    from bots.link_server import build
    from config.settings import get_settings

    out = get_settings().completed / "x.mp4"
    out.write_bytes(b"0123456789")
    j, _ = service.create_job(O, "telegram", "42", video.id, memory.build_plan(O, {}))
    with session_scope() as s:
        c = Clip(job_id=j.id, rank=1, title="t", start=0, end=1, candidate={}, path=str(out), status="done")
        s.add(c)
    url = service.clip_link(c.id).removeprefix("https://clips.example.com")
    async with TestClient(TestServer(build())) as cl:
        r = await cl.get(url, headers={"Range": "bytes=2-4"})
        assert r.status == 206 and await r.read() == b"234"
        assert (await cl.get(url[:-1] + ("0" if url[-1] != "0" else "1"))).status == 404
        with session_scope() as s:
            s.get(Clip, c.id).path = "/etc/passwd"
        assert (await cl.get(url)).status == 404
