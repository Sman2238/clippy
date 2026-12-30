"""Telegram adapter. Run: python -m bots.telegram_bot"""
from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, Message, Update
from telegram.constants import ChatAction
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError
from telegram.ext import (AIORateLimiter, Application, ApplicationHandlerStop, CallbackQueryHandler, ContextTypes, Defaults, MessageHandler,
                          TypeHandler, filters)

from agent.brain import Reply
from bots.core import COMMANDS, Courier, DeliveryError, Engine, Transport, sd_notify, split_text
from config.logging_setup import setup_logging
from config.settings import get_settings
from database.models import Clip
from tools.files import VIDEO_EXT, check_disk, new_upload_path
from tools.narration import AUDIO_EXT

log = logging.getLogger(__name__)


class TelegramTransport(Transport):
    platform = "telegram"

    def __init__(self, bot):
        self.bot = bot
        self.max_upload_bytes = get_settings().telegram_max_upload_mb * 1_000_000

    async def send_text(self, chat_id: str, text: str) -> str:
        msg = None
        with _translate():
            for part in split_text(text, 4000):
                msg = await self.bot.send_message(int(chat_id), part)
        return str(msg.message_id)

    async def edit_text(self, chat_id: str, message_id: str, text: str) -> None:
        with _translate():
            try:
                await self.bot.edit_message_text(text, chat_id=int(chat_id), message_id=int(message_id))
            except BadRequest as e:
                if "not modified" not in str(e).lower():
                    raise

    async def send_video(self, chat_id: str, path: Path, caption: str, clip: Clip) -> None:
        from tools.ffmpeg import probe

        info = await asyncio.to_thread(probe, path)
        with _translate():
            with path.open("rb") as f:
                await self.bot.send_video(int(chat_id), f, caption=caption[:1024], duration=round(info.duration), width=info.width, height=info.height,
                                          supports_streaming=True, filename=path.name, read_timeout=300, write_timeout=600)


class _translate:
    def __enter__(self):
        return self

    def __exit__(self, _t, e, _tb):
        if isinstance(e, RetryAfter):
            wait = e.retry_after if isinstance(e.retry_after, (int, float)) else e.retry_after.total_seconds()
            raise DeliveryError(str(e), retry_after=wait + 1) from e
        if isinstance(e, Forbidden):
            raise DeliveryError(str(e), permanent=True) from e


def _approval_keyboard(approval_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("Approve", callback_data=f"ok:{approval_id}"),
                                  InlineKeyboardButton("Deny", callback_data=f"no:{approval_id}")]])


async def _reply(msg: Message, reply: Reply) -> None:
    for part in split_text(reply.text, 4000):
        await msg.reply_text(part)
    for a in reply.approvals:
        await msg.reply_text(f"{a.summary}?", reply_markup=_approval_keyboard(a.id))


async def authorize(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs before every other handler. Unknown users get nothing but their own ID."""
    user = update.effective_user
    if user and user.id in get_settings().telegram_allowed_users:
        return
    log.warning("rejected telegram user %s", user.id if user else "unknown")
    if update.message and user and update.message.chat.type == "private" and (update.message.text or "").startswith("/start"):
        await update.message.reply_text(f"This is a private bot. Your Telegram user ID is {user.id}.")
    raise ApplicationHandlerStop


async def _typing(msg: Message) -> None:
    while True:
        try:
            await msg.chat.send_action(ChatAction.TYPING)
        except TelegramError:
            pass
        await asyncio.sleep(4.5)


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    typing = asyncio.create_task(_typing(msg))
    try:
        reply = await ctx.bot_data["engine"].message(update.effective_user.id, msg.chat_id, msg.text)
    finally:
        typing.cancel()
    await _reply(msg, reply)


ALBUM_WAIT = 1.5  # Telegram delivers an album as separate messages; this long without a new one means it is complete


async def on_media(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    msgs = [msg]
    if msg.media_group_id:
        albums = ctx.bot_data.setdefault("albums", {})
        if msg.media_group_id in albums:
            albums[msg.media_group_id].append(msg)
            return
        msgs = albums[msg.media_group_id] = [msg]
        seen = 0
        while len(msgs) > seen:
            seen = len(msgs)
            await asyncio.sleep(ALBUM_WAIT)
        del albums[msg.media_group_id]
        msgs.sort(key=lambda m: m.message_id)
    note = await msg.reply_text("Receiving the video…" if len(msgs) == 1 and not (msg.voice or msg.audio) else "Receiving…")
    files = [f for m in msgs if (f := await _download(m))]
    if files:
        reply = await ctx.bot_data["engine"].received_files(update.effective_user.id, msg.chat_id, files, next((m.caption for m in msgs if m.caption), ""))
        await _reply(msg, reply)
    await note.delete()


async def _download(msg: Message) -> tuple[Path, str] | None:
    s = get_settings()
    media = msg.video or msg.voice or msg.audio or msg.document or msg.video_note or msg.animation
    limit = s.telegram_max_download_mb
    if (media.file_size or 0) > limit * 1_000_000:
        await msg.reply_text(f"Telegram only lets me download files up to {limit} MB, and this one is {media.file_size / 1e6:.0f} MB.\n\n"
                             f"Send a direct https:// link instead, or copy the file to {s.uploads} on the server and tell me its name.")
        return None
    sound = bool(msg.voice or msg.audio or (msg.document and (media.mime_type or "").startswith("audio/")))
    text = bool(msg.document) and media.mime_type == "text/plain"
    ext = ".ogg" if msg.voice else ".mp3" if sound else ".txt" if text else ".mp4"
    name = getattr(media, "file_name", None) or f"{'narration' if sound else 'telegram'}-{msg.date:%Y%m%d-%H%M%S}{ext}"
    allowed = AUDIO_EXT if sound else {".txt"} if text else VIDEO_EXT
    if Path(name).suffix.lower() not in allowed:
        name += ext
    path = None
    try:
        await asyncio.to_thread(check_disk, media.file_size or 0)
        f = await media.get_file(read_timeout=300)
        path = await asyncio.to_thread(new_upload_path, name, allowed, ext)
        await f.download_to_drive(path, read_timeout=600)
    except (TelegramError, OSError, RuntimeError) as e:
        log.exception("telegram download failed")
        if path:
            path.unlink(missing_ok=True)
        await msg.reply_text(f"I couldn't receive that file: {e}")
        return None
    return path, name


async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    verdict, _, approval_id = (q.data or "").partition(":")
    text = await ctx.bot_data["engine"].decide(q.from_user.id, approval_id, verdict == "ok")
    await q.edit_message_text(f"{q.message.text}\n→ {text}")


async def on_error(_: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("telegram handler error", exc_info=ctx.error)


async def _post_init(app: Application) -> None:
    await app.bot.set_my_commands([BotCommand(k, v) for k, v in COMMANDS.items()])
    app.bot_data["courier"] = asyncio.create_task(Courier(TelegramTransport(app.bot)).run())
    sd_notify("READY=1")
    log.info("telegram bot @%s is up", app.bot.username)


async def _post_stop(app: Application) -> None:
    app.bot_data["courier"].cancel()


def build() -> Application:
    s = get_settings()
    b = (Application.builder().token(s.telegram_bot_token.get_secret_value()).concurrent_updates(True).rate_limiter(AIORateLimiter())
         .defaults(Defaults(link_preview_options=LinkPreviewOptions(is_disabled=True))).post_init(_post_init).post_stop(_post_stop))
    if s.telegram_api_base:  # self-hosted Bot API server: files up to 2 GB
        base = s.telegram_api_base.rstrip("/")
        b = b.base_url(f"{base}/bot").base_file_url(f"{base}/file/bot").local_mode(True)
    app = b.build()
    app.bot_data["engine"] = Engine("telegram")
    app.add_handler(TypeHandler(Update, authorize), group=-1)
    app.add_handler(CallbackQueryHandler(on_button, pattern=r"^(ok|no):[0-9a-f]{12}$"))
    m = filters.UpdateType.MESSAGE
    app.add_handler(MessageHandler(m & (filters.VIDEO | filters.VIDEO_NOTE | filters.ANIMATION | filters.Document.VIDEO | filters.VOICE | filters.AUDIO
                                        | filters.Document.AUDIO | filters.Document.TXT), on_media))
    app.add_handler(MessageHandler(m & filters.TEXT, on_text))
    app.add_error_handler(on_error)
    return app


def main() -> None:
    setup_logging("telegram")
    s = get_settings()
    if not s.telegram_bot_token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")
    if not s.telegram_allowed_users:
        log.warning("TELEGRAM_ALLOWED_USERS is empty: nobody can use the bot. Send it /start to learn your ID.")
    s.ensure_dirs()
    build().run_polling(allowed_updates=[Update.MESSAGE, Update.CALLBACK_QUERY], bootstrap_retries=-1)


if __name__ == "__main__":
    main()
