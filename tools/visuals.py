"""Pictures for autonomous videos: generated clips, the user's own footage library, and licensed stock. Nothing else is ever fetched."""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from config.settings import get_settings
from tools.download import download
from tools.ffmpeg import Cancelled, MediaError
from tools.files import VIDEO_EXT

log = logging.getLogger(__name__)
POLL = 5.0
GENERATION_TIMEOUT = 900
Check = Callable[[], bool] | None
PEXELS_TERMS = "Pexels License: free to use, also commercially (pexels.com/license)"


class VisualError(MediaError):
    """A source that cannot deliver; the next one is tried."""


def problems() -> dict[str, str]:
    """Why a source cannot be used right now. Sources that work are missing here."""
    s, out = get_settings(), {}
    if not s.fal_key:
        out["generated"] = "AI video generation is not set up (FAL_KEY)"
    elif not s.video_model or not s.video_usd_per_second:
        out["generated"] = "AI video generation needs VIDEO_MODEL and its price VIDEO_USD_PER_SECOND"
    elif s.visual_budget_usd < s.video_seconds * s.video_usd_per_second:
        out["generated"] = f"the budget for generated pictures is ${s.visual_budget_usd:g} per video (VISUAL_BUDGET_USD); one clip costs ${s.video_seconds * s.video_usd_per_second:.2f}"
    if not s.pexels_api_key:
        out["stock"] = "stock footage is not set up (PEXELS_API_KEY, free of charge)"
    return out


# ---------------------------------------------------------------- generated

def affordable(seconds: float) -> int:
    """How many clips a video of this length needs, within the budget. Every clip is cut into several shots."""
    s = get_settings()
    need = max(2, round(seconds * 0.75 / s.video_seconds))
    return min(need, int(s.visual_budget_usd / (s.video_seconds * s.video_usd_per_second) + 1e-6))


def _call(method: str, url: str, **kw) -> dict:
    s = get_settings()
    if not url.startswith(s.fal_base_url + "/"):  # the key goes nowhere else
        raise VisualError("The video generator answered with an unexpected address.")
    try:
        r = httpx.request(method, url, headers={"Authorization": f"Key {s.fal_key.get_secret_value()}"}, timeout=60, **kw)
    except httpx.HTTPError as e:
        raise RuntimeError(f"the video generator could not be reached: {type(e).__name__}") from e
    if r.status_code in (429, 500, 502, 503, 504):
        raise RuntimeError(f"the video generator answered {r.status_code}")
    if r.status_code >= 400:
        why = {401: "the API key was rejected", 403: "the key may not use this model or has no credit", 404: "the model does not exist"}.get(r.status_code, r.text[:200])
        raise VisualError(f"The video generator refused: {why}.")
    return r.json()


def submit(prompt: str) -> dict:
    """Order one clip. The answer must be saved before anything else happens: it is already being paid for."""
    s = get_settings()
    r = _call("POST", f"{s.fal_base_url}/{s.video_model}", json={"prompt": prompt, "aspect_ratio": "9:16", "duration": s.video_seconds} | s.video_extra)
    return {"status": r["status_url"], "result": r["response_url"], "prompt": prompt, "model": s.video_model}


def collect(order: dict, cancelled: Check = None) -> str:
    """Wait for an ordered clip. -> its download address"""
    end = time.monotonic() + GENERATION_TIMEOUT
    while (state := _call("GET", order["status"]))["status"] != "COMPLETED":
        if cancelled and cancelled():
            raise Cancelled("cancelled")
        if time.monotonic() > end:
            raise VisualError("The video generator took too long.")
        time.sleep(POLL)
    if state.get("error"):
        raise VisualError(f"The video generator failed: {str(state['error'])[:200]}")
    url = (_call("GET", order["result"]).get("video") or {}).get("url")
    if not url:
        raise VisualError("The video generator returned no video.")
    return url


def fetch(url: str, name: str, cancelled: Check = None) -> Path:
    """Download into the footage folder."""
    folder = get_settings().footage
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / name
    tmp = download(url, None, cancelled)
    tmp.replace(out)
    return out


# ---------------------------------------------------------------- stock

def stock(query: str, want: int, skip: set[str]) -> list[dict]:
    """Vertical Pexels videos. -> [{id, url, credit, page, seconds}]"""
    s = get_settings()
    try:
        r = httpx.get(f"{s.pexels_base_url}/v1/videos/search", params={"query": query[:80], "orientation": "portrait", "size": "medium", "per_page": 15},
                      headers={"Authorization": s.pexels_api_key.get_secret_value()}, timeout=30)
    except httpx.HTTPError as e:
        raise RuntimeError(f"Pexels could not be reached: {type(e).__name__}") from e
    if r.status_code != 200:
        raise VisualError(f"Pexels answered {r.status_code}" + (": the API key was rejected." if r.status_code in (401, 403) else "."))
    out = []
    for v in r.json().get("videos", []):
        key = f"pexels-{v['id']}"
        files = [f for f in v["video_files"] if f.get("file_type") == "video/mp4" and (f.get("height") or 0) >= 1280 and (f.get("width") or 0) >= 720]
        if key in skip or v["duration"] < 4 or not files:
            continue
        best = min(files, key=lambda f: (f["height"] < 1920, abs(f["height"] - 1920)))
        out.append({"id": key, "url": best["link"], "credit": v["user"]["name"], "page": v["url"], "seconds": v["duration"]})
        if len(out) >= want:
            break
    return out


# ---------------------------------------------------------------- the user's own library

def library_files() -> list[tuple[Path, str]]:
    """Files in storage/library, with the game their folder names."""
    root = get_settings().library
    return [(p, p.relative_to(root).parts[0] if len(p.relative_to(root).parts) > 1 else "") for p in sorted(root.rglob("*")) if p.is_file() and p.suffix.lower() in VIDEO_EXT] if root.is_dir() else []


def game_of(genre: str, topic: str) -> str | None:
    """The game a story must be set in, if it names one."""
    if genre in ("roblox", "minecraft"):
        return genre
    m = re.search(r"\b(roblox|minecraft|fortnite|gta|terraria|among us|valorant|call of duty|pokemon|zelda|mario|elden ring|skyrim|subnautica|rust|csgo|overwatch)\b", topic, re.I)
    return m[1].lower() if m else None


def fits(card: dict | None, name: str, game: str | None) -> float:
    """0 = unusable, 1 = right game. A video that has not been looked at yet is judged by its name and folder."""
    card = card or {}
    if card.get("gameplay") is False:
        return 0.0
    if not game:
        return 0.8 if card.get("gameplay") else 0.5
    known = f"{card.get('game', '')} {card.get('folder', '')} {name}".lower()
    if game in known:
        return 1.0
    return 0.0 if card.get("game") or card.get("folder") else 0.3
