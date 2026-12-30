"""Rotating file + stderr logs, with credentials scrubbed from every record."""
from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler

from config.settings import get_settings

_PATTERNS = [
    re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,}"),  # telegram bot token (appears in API URLs)
    re.compile(r"sk-ant-[A-Za-z0-9_-]+"),
    re.compile(r"(?<=://)([^:/@\s]*):[^@/\s]+(?=@)"),  # user:password@ in URLs
]


def redact(text: str) -> str:
    s = get_settings()
    for secret in (s.anthropic_api_key, s.telegram_bot_token, s.discord_bot_token, s.link_signing_key, s.elevenlabs_api_key, s.openai_api_key, s.fal_key, s.kling_api_key, s.pexels_api_key):
        if secret and len(secret.get_secret_value()) >= 8:
            text = text.replace(secret.get_secret_value(), "[redacted]")
    for p in _PATTERNS:
        text = p.sub("[redacted]", text)
    return text


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(service: str) -> None:
    s = get_settings()
    s.logs_dir.mkdir(parents=True, exist_ok=True)
    fmt = _RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(s.log_level.upper())
    handlers = [
        logging.StreamHandler(sys.stderr),
        RotatingFileHandler(s.logs_dir / f"{service}.log", maxBytes=20_000_000, backupCount=5),
    ]
    errors = RotatingFileHandler(s.logs_dir / "errors.log", maxBytes=20_000_000, backupCount=5)
    errors.setLevel(logging.ERROR)
    for h in (*handlers, errors):
        h.setFormatter(fmt)
        root.addHandler(h)
    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "telegram.ext.Updater"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
