"""Optional: serves finished clips through signed, expiring links. Binds to 127.0.0.1; put a TLS reverse proxy in front."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from aiohttp import web

from agent.service import verify_link
from config.logging_setup import setup_logging
from config.settings import get_settings
from database.models import Clip
from database.session import session_scope


def _path(clip_id: str) -> Path | None:
    with session_scope() as s:
        c = s.get(Clip, clip_id)
        raw = c.path if c else None
    p = Path(raw).resolve() if raw else None
    return p if p and get_settings().completed.resolve() in p.parents and p.is_file() else None


async def serve(req: web.Request) -> web.StreamResponse:
    clip_id = req.match_info["clip"]
    path = await asyncio.to_thread(_path, clip_id) if verify_link(clip_id, req.match_info["exp"], req.match_info["sig"]) else None
    if path is None:
        raise web.HTTPNotFound(text="This link is invalid or has expired.")
    name = path.name.encode("ascii", "ignore").decode().replace('"', "") or "clip.mp4"
    return web.FileResponse(path, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store",
                                           "X-Content-Type-Options": "nosniff"})


def build() -> web.Application:
    app = web.Application()
    app.router.add_get("/d/{clip:[0-9a-f]{12}}/{exp:[0-9]{1,12}}/{sig:[0-9a-f]{64}}", serve)
    return app


def main() -> None:
    setup_logging("links")
    s = get_settings()
    if not (s.public_base_url and s.link_signing_key):
        sys.exit("PUBLIC_BASE_URL and LINK_SIGNING_KEY must both be set")
    web.run_app(build(), host=s.link_bind_host, port=s.link_bind_port, access_log=None)


if __name__ == "__main__":
    main()
