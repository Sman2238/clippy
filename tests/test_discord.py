"""Discord adapter with stand-in message objects (no connection to Discord)."""
from contextlib import asynccontextmanager
from types import SimpleNamespace as NS

import pytest

from bots.discord_bot import ClipBot, DiscordTransport


@pytest.fixture
def bot(monkeypatch):
    me = NS(id=1)
    monkeypatch.setattr(ClipBot, "user", property(lambda self: me))
    return ClipBot()


def message(text, user=77, guild=9, mention=True, attachments=()):
    sent = []

    @asynccontextmanager
    async def typing():
        yield

    async def send(content=None, **kw):
        sent.append((content, kw))
        return NS(id=5)
    m = NS(author=NS(id=user, bot=False), guild=NS(id=guild) if guild else None, mentions=[NS(id=1)] if mention else [], content=text,
           attachments=list(attachments), channel=NS(id=3, typing=typing, send=send))
    return m, sent


async def test_text_goes_to_the_same_agent(bot, fakes, monkeypatch):
    fakes.chat_script = [[{"type": "tool_use", "name": "remember", "input": {"kind": "preference", "key": "captions", "value": "box"}}],
                         [{"type": "text", "text": "Saved."}]]
    m, sent = message("<@1> always use box captions")
    m.mentions = [bot.user]
    await bot.on_message(m)
    assert [s[0] for s in sent] == ["Saved."] and sent[0][1]["allowed_mentions"].everyone is False
    m, sent = message("!settings", guild=None, mention=False)
    await bot.on_message(m)
    assert "captions = box" in sent[0][0]


async def test_strangers_other_servers_and_chatter_are_ignored(bot, fakes):
    for kw in (dict(user=5), dict(guild=10), dict(mention=False)):
        m, sent = message("make clips", **kw)
        if kw.get("mention", True):
            m.mentions = [bot.user]
        await bot.on_message(m)
        assert not sent
    assert not fakes.claude_requests


async def test_attachment_is_registered(bot, podcast):
    import shutil

    from agent import service

    async def save(path):
        shutil.copy(podcast[0], path)
    m, sent = message("", guild=None, attachments=[NS(filename="talk.mp4", content_type="video/mp4", size=1000, save=save)])
    await bot.on_message(m)
    assert "Got “talk.mp4”" in sent[0][0] and service.list_videos("discord:77")[0].name == "talk.mp4"


async def test_delivery(bot, tmp_path, monkeypatch):
    m, sent = message("")
    monkeypatch.setattr(bot, "get_channel", lambda _: m.channel)
    t = DiscordTransport(bot)
    f = tmp_path / "c.mp4"
    f.write_bytes(b"x")
    await t.send_video("3", f, "title", None)
    assert await t.send_text("3", "x" * 4000) == "5"
    assert sent[0][1]["file"].filename == "c.mp4" and len(sent) == 4
