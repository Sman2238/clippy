"""Optional Discord adapter: same engine, same database. Run: python -m bots.discord_bot"""
from __future__ import annotations

import asyncio
import logging
import re
import sys
from pathlib import Path

import discord

from agent.brain import Reply
from bots.core import COMMANDS, Courier, DeliveryError, Engine, Transport, sd_notify, split_text
from config.logging_setup import setup_logging
from config.settings import get_settings
from database.models import Clip
from tools.files import VIDEO_EXT, check_disk, new_upload_path
from tools.narration import AUDIO_EXT

log = logging.getLogger(__name__)
QUIET = discord.AllowedMentions.none()  # transcript or model text must never ping anyone


class DiscordTransport(Transport):
    platform = "discord"

    def __init__(self, client: discord.Client):
        self.client = client
        self.max_upload_bytes = get_settings().discord_max_upload_mb * 1_000_000

    async def _channel(self, chat_id: str):
        try:
            return self.client.get_channel(int(chat_id)) or await self.client.fetch_channel(int(chat_id))
        except (discord.NotFound, discord.Forbidden) as e:
            raise DeliveryError(str(e), permanent=True) from e

    async def send_text(self, chat_id: str, text: str) -> str:
        ch, msg = await self._channel(chat_id), None
        for part in split_text(text, 1900):
            msg = await ch.send(part, allowed_mentions=QUIET)
        return str(msg.id)

    async def edit_text(self, chat_id: str, message_id: str, text: str) -> None:
        ch = await self._channel(chat_id)
        await ch.get_partial_message(int(message_id)).edit(content=text[:1900], allowed_mentions=QUIET)

    async def send_video(self, chat_id: str, path: Path, caption: str, clip: Clip) -> None:
        ch = await self._channel(chat_id)
        await ch.send(caption[:1900], file=discord.File(path), allowed_mentions=QUIET)


class ApprovalView(discord.ui.View):
    def __init__(self, bot: ClipBot, approval_id: str):
        super().__init__(timeout=86400)
        self.bot, self.approval_id = bot, approval_id

    async def _decide(self, i: discord.Interaction, ok: bool) -> None:
        if i.user.id not in get_settings().discord_allowed_users:
            await i.response.send_message("You are not allowed to do that.", ephemeral=True)
            return
        await i.response.defer()
        text = await self.bot.engine.decide(i.user.id, self.approval_id, ok)
        await i.edit_original_response(content=f"{i.message.content}\n→ {text}", view=None)

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.danger)
    async def approve(self, i: discord.Interaction, _: discord.ui.Button) -> None:
        await self._decide(i, True)

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.secondary)
    async def deny(self, i: discord.Interaction, _: discord.ui.Button) -> None:
        await self._decide(i, False)


def allowed(user_id: int, guild_id: int | None) -> bool:
    s = get_settings()
    return user_id in s.discord_allowed_users and (guild_id is None or guild_id in s.discord_allowed_guilds)


class ClipBot(discord.Client):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self.engine = Engine("discord")
        self._courier: asyncio.Task | None = None

    async def on_ready(self) -> None:  # fires again after reconnects
        if self._courier is None:
            self._courier = asyncio.create_task(Courier(DiscordTransport(self)).run())
            sd_notify("READY=1")
        log.info("discord bot %s is up", self.user)

    async def on_message(self, m: discord.Message) -> None:
        if m.author.bot:
            return
        addressed = m.guild is None or self.user in m.mentions
        if not addressed:
            return
        if not allowed(m.author.id, m.guild.id if m.guild else None):
            log.warning("rejected discord user %s in guild %s", m.author.id, m.guild.id if m.guild else None)
            return
        text = re.sub(rf"<@!?{self.user.id}>", "", m.content).strip()
        if text[:1] == "!" and text[1:].split(" ")[0] in COMMANDS:  # Discord reserves "/" for its own commands
            text = "/" + text[1:]
        media = [a for a in m.attachments if (a.content_type or "").startswith(("video/", "audio/")) or Path(a.filename).suffix.lower() in VIDEO_EXT | AUDIO_EXT | {".txt"}]
        async with m.channel.typing():
            if media:
                files = []
                for a in media:
                    got = await self._file(a)
                    if isinstance(got, Reply):
                        await self._reply(m, got)
                    else:
                        files.append(got)
                if files:
                    await self._reply(m, await self.engine.received_files(m.author.id, m.channel.id, files, text))
            elif text:
                await self._reply(m, await self.engine.message(m.author.id, m.channel.id, text))

    async def _file(self, a: discord.Attachment) -> tuple[Path, str] | Reply:
        path = None
        ext = Path(a.filename).suffix.lower()
        allowed, default = ({".txt"}, ".txt") if ext == ".txt" else (AUDIO_EXT, ".mp3") if ext in AUDIO_EXT - VIDEO_EXT else (VIDEO_EXT, ".mp4")
        try:
            await asyncio.to_thread(check_disk, a.size)
            path = await asyncio.to_thread(new_upload_path, a.filename, allowed, default)
            await a.save(path)
        except (discord.HTTPException, OSError, RuntimeError) as e:
            if path:
                path.unlink(missing_ok=True)
            return Reply(f"I couldn't receive that file: {e}")
        return path, a.filename

    async def _reply(self, m: discord.Message, r: Reply) -> None:
        for part in split_text(r.text, 1900):
            await m.channel.send(part, allowed_mentions=QUIET)
        for a in r.approvals:
            await m.channel.send(f"{a.summary}?", view=ApprovalView(self, a.id), allowed_mentions=QUIET)


def main() -> None:
    setup_logging("discord")
    s = get_settings()
    if not s.discord_enabled:
        sys.exit("DISCORD_ENABLED is false")
    if not s.discord_bot_token:
        sys.exit("DISCORD_BOT_TOKEN is not set")
    s.ensure_dirs()
    ClipBot().run(s.discord_bot_token.get_secret_value(), log_handler=None)


if __name__ == "__main__":
    main()
