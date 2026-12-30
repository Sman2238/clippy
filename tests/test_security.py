import http.client
import os
import socket
import time

import pytest

from agent import service
from agent.llm import LLM, BudgetExceeded, LLMError
from agent.analysis import Ranking
from bots.core import Engine, command
from config.logging_setup import redact
from config.settings import get_settings
from database.models import ApiUsage, Approval, ToolCall
from database.session import session_scope
from tools import download, files, registry
from tools.ffmpeg import MediaError, probe


def ctx(owner="telegram:42"):
    return registry.Context(owner, "telegram", "42", "test")


@pytest.mark.parametrize("ref", ["/etc/passwd", "../../../etc/passwd", "../logs/x.mp4"])
def test_paths_outside_media_roots_are_refused(ref):
    with pytest.raises((files.AccessDenied, FileNotFoundError)):
        files.resolve_media(ref)


def test_symlink_escape_is_refused():
    link = get_settings().uploads / "sneaky.mp4"
    link.unlink(missing_ok=True)
    os.symlink("/etc/passwd", link)
    try:
        with pytest.raises((files.AccessDenied, FileNotFoundError)):
            files.resolve_media("sneaky.mp4")
    finally:
        link.unlink()


def test_names_are_sanitised_and_never_overwrite():
    assert files.safe_name("../../a b;rm -rf $x.mp4") == "a b_rm -rf _x.mp4"
    a = files.new_upload_path("dup.mp4")
    a.write_bytes(b"1")
    assert files.new_upload_path("dup.mp4") != a
    a.unlink()


def test_asset_traversal():
    with pytest.raises(FileNotFoundError):
        files.resolve_asset("music", "../../.env.example")


@pytest.mark.parametrize("addr", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.1", "::1", "::ffff:127.0.0.1", "100.64.0.1", "0.0.0.0"])
def test_private_addresses_are_blocked(monkeypatch, addr):
    fam = socket.AF_INET6 if ":" in addr else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(fam, socket.SOCK_STREAM, 6, "", (addr, 443))])
    with pytest.raises(MediaError, match="private"):
        download.download("https://innocent.example/v.mp4")


@pytest.mark.parametrize("url", ["http://example.com/a.mp4", "file:///etc/passwd", "https://u:p@example.com/a.mp4"])
def test_only_plain_https(url):
    with pytest.raises(MediaError):
        download._open(url)


def _fake_http(monkeypatch, responses):
    """Serve canned responses from a local socket through the real redirect/size/type handling."""
    import threading

    srv = socket.create_server(("127.0.0.1", 0))

    def run():
        for body in responses:
            c, _ = srv.accept()
            c.recv(65536)
            c.sendall(body)
            c.close()
    threading.Thread(target=run, daemon=True).start()

    class Plain(http.client.HTTPConnection):
        def __init__(self, host, port, address):
            super().__init__("127.0.0.1", srv.getsockname()[1], timeout=5)
    monkeypatch.setattr(download, "_Pinned", Plain)
    monkeypatch.setattr(download, "public_address", lambda h, p: "x")


def test_download_follows_redirect_and_saves(monkeypatch):
    _fake_http(monkeypatch, [b"HTTP/1.1 302 F\r\nLocation: /real/talk.mp4\r\n\r\n", b"HTTP/1.1 200 OK\r\nContent-Type: video/mp4\r\nContent-Length: 5\r\n\r\nhello"])
    p = download.download("https://x.example/go")
    assert p.name.startswith("talk") and p.read_bytes() == b"hello"
    p.unlink()


def test_download_rejects_pages_truncation_and_oversize(monkeypatch):
    before = set(get_settings().uploads.iterdir())
    _fake_http(monkeypatch, [b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n<html>"])
    with pytest.raises(MediaError, match="web page"):
        download.download("https://x.example/a")
    _fake_http(monkeypatch, [b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nhalf"])
    with pytest.raises((ConnectionError, http.client.IncompleteRead)):
        download.download("https://x.example/a.mp4")
    get_settings().max_video_mb = 0
    _fake_http(monkeypatch, [b"HTTP/1.1 200 OK\r\n\r\nxxxxx"])
    with pytest.raises(MediaError, match="limit"):
        download.download("https://x.example/a.mp4")
    assert set(get_settings().uploads.iterdir()) == before  # nothing left behind


def test_playlists_and_junk_are_not_video(tmp_path):
    (tmp_path / "a.mp4").write_text("#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nfile:///etc/passwd\n#EXT-X-ENDLIST\n")
    (tmp_path / "b.mp4").write_bytes(b"not a video")
    for n in "ab":
        with pytest.raises(MediaError):
            probe(tmp_path / f"{n}.mp4")


def test_registry_rejects_unknown_tools_and_bad_arguments():
    assert registry.execute(ctx(), "run_shell", {"cmd": "id"}) == ("There is no tool called run_shell.", False)
    out, ok = registry.execute(ctx(), "create_clips", {"video": "latest", "clip_count": 5, "shell": "id"})
    assert not ok and "shell" in out
    with session_scope() as s:
        assert s.query(ToolCall).filter_by(ok=False).count() == 2


def test_deletion_needs_the_users_own_approval(video):
    from pathlib import Path

    c = ctx()
    out, ok = registry.execute(c, "delete_original_video", {"video_id": video.id})
    assert ok and "Not done yet" in out and Path(video.path).exists()
    a = c.approvals[0]
    assert "already handled" in registry.decide("telegram:99", a.id, True) and Path(video.path).exists()  # someone else's click
    assert registry.decide("telegram:42", a.id, True).startswith("Deleted") and not Path(video.path).exists()
    assert "already handled" in registry.decide("telegram:42", a.id, True)
    with session_scope() as s:
        assert s.get(Approval, a.id).status == "approved"


def test_users_cannot_see_each_other(video):
    assert service.list_videos("telegram:43") == []
    with pytest.raises(service.UserError):
        service.resolve_ref("telegram:43", "latest")


def test_daily_and_job_budgets_stop_calls(fakes):
    with session_scope() as s:
        s.add(ApiUsage(owner="x", job_id="j1", purpose="t", model="m", input_tokens=1, output_tokens=1, cache_write_tokens=0, cache_read_tokens=0, cost_usd=3.5))
    with pytest.raises(BudgetExceeded, match="job"):
        LLM("x", "j1").structured("t", "s", "c", Ranking)
    get_settings().daily_budget_usd = 1
    with pytest.raises(BudgetExceeded, match="Today"):
        LLM("x").structured("t", "s", "c", Ranking)
    assert not fakes.claude_requests


def test_structured_output_retry_refusal_and_cost(fakes):
    get_settings().claude_model = "claude-opus-5-6"
    good = [{"type": "text", "text": '{"ranking": []}'}]
    fakes.raw = [{"content": [], "stop": "schema_enforcement_failed"}, {"content": good}]
    assert LLM("o", "job1").structured("t", "s", "c", Ranking).ranking == []
    fakes.raw = [{"content": [], "stop": "refusal"}]
    with pytest.raises(LLMError, match="declined"):
        LLM("o").structured("t", "s", "c", Ranking)
    with session_scope() as s:
        rows = s.query(ApiUsage).all()
    assert len(rows) == 3 and rows[0].cost_usd == pytest.approx(1000 * 4e-6 + 200 * 20e-6)
    assert fakes.claude_requests[0]["fallbacks"] == "default"


async def test_incomplete_tool_calls_are_never_run(fakes):
    fakes.raw = [{"content": [{"type": "tool_use", "id": "t1", "name": "remember", "input": {"kind": "note", "key": "a", "value": "b"}}], "stop": "max_tokens"}]
    await Engine("telegram").message(42, 42, "hi")
    with session_scope() as s:
        assert s.query(ToolCall).count() == 0


def test_signed_links(video):
    url = service.clip_link("a" * 12)
    clip, exp, sig = url.split("/d/")[1].split("/")
    assert service.verify_link(clip, exp, sig)
    assert not service.verify_link("b" * 12, exp, sig)
    assert not service.verify_link(clip, str(int(exp) + 1), sig)
    old = str(int(time.time()) - 5)
    assert not service.verify_link(clip, old, service._sign(clip, int(old)))


def test_logs_are_scrubbed():
    fake = "sk-ant-" + "x" * 20
    out = redact(f"POST https://api.telegram.org/bot123456789:{'A' * 35}/getMe {fake} postgresql://u:hunter2@h/db test-key-not-real")
    assert "AAAA" not in out and "xxxx" not in out and "hunter2" not in out and "test-key" not in out


def test_discord_authorisation():
    from bots.discord_bot import allowed

    assert allowed(77, None) and allowed(77, 9)
    assert not allowed(77, 10) and not allowed(42, 9) and not allowed(42, None)


def test_commands_work_without_claude(video, fakes):
    o = "telegram:42"
    for name in ("start", "help", "status", "upload", "jobs", "clips", "settings", "memory", "usage", "cancel", "retry"):
        assert command(o, name, "")
    assert "karaoke" in command(o, "settings", "captions karaoke")
    assert command(o, "memory", "rule intros never open on a question") == "Saved."
    assert "never open" in command(o, "memory", "") and command(o, "memory", "forget intros") == "Forgotten."
    assert not fakes.claude_requests
