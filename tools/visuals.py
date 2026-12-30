"""Pictures for autonomous videos: animated scenes (tools/scenes.py), generated clips, the user's own footage library, and licensed stock. Nothing else is ever fetched."""
from __future__ import annotations

import logging
import math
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
GENERATION_TIMEOUT = 1800
# Kling: list price in USD per second without sound, (720p, 1080p), from kling.ai/document-api/pricing, December 2026; longest clip in seconds
KLING = {"kling-3.0": (0.084, 0.112, 15), "kling-3.0-turbo": (0.112, 0.14, 15), "kling-4.0": (0.157, 0.235, 30), "kling-4.0-flash": (0.094, None, 20)}
KLING_SHOTS, KLING_PROMPT = 6, 2500
LEAST = 8  # seconds of generated pictures below which a video is not worth starting
CAMERA = {"setup": "wide establishing shot, slow drift", "build": "medium shot, slow push-in", "reveal": "fast push-in to a close-up", "twist": "sudden dramatic close-up, low angle",
          "punchline": "close-up on the reaction", "calm": "wide shot, slow pull-back"}
Check = Callable[[], bool] | None
PEXELS_TERMS = "Pexels License: free to use, also commercially (pexels.com/license)"


class VisualError(MediaError):
    """A source that cannot deliver; the next one is tried."""


def problems() -> dict[str, str]:
    """Why a source cannot be used right now. Sources that work are missing here."""
    from tools import scenes

    s, out = get_settings(), {}
    if why := scenes.problem():
        out["scenes"] = why
    if s.kling_api_key:
        if not kling_price():
            out["generated"] = f"{s.kling_model} has no {s.kling_resolution} (KLING_RESOLUTION)"
        elif s.visual_budget_usd < LEAST * kling_price():
            out["generated"] = f"the budget for generated pictures is ${s.visual_budget_usd:g} per video (VISUAL_BUDGET_USD); Kling costs ${kling_price():g} per second"
    elif not s.fal_key:
        out["generated"] = "AI video generation is not set up (KLING_API_KEY or FAL_KEY)"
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


def kling_price() -> float | None:
    s = get_settings()
    return KLING[s.kling_model][s.kling_resolution == "1080p"]


def storyboard(shots: list[tuple[str, str, float]], look: str) -> list[dict]:
    """One shot per sentence, as long as the sentence, packed into as few Kling clips as possible and within the budget.
    shots: [(what to show, beat, seconds)]. -> [{prompt, seconds, cost, spots: [(sentence, from, to)]}]"""
    s = get_settings()
    price, longest = kling_price(), KLING[s.kling_model][2]
    for share in (1, 0.85, 0.7, 0.6, 0.5, 0.4, 0.3):  # a small budget gives shorter shots, not missing scenes; the editor fills up by reusing them
        lengths = [min(longest, max(1 if share < 1 else 2, math.ceil(sec * share - 0.25))) for _, _, sec in shots]
        packs: list[list[int]] = [[]]
        for k, sec in enumerate(lengths):
            if len(packs[-1]) == KLING_SHOTS or sum(lengths[j] for j in packs[-1]) + sec > longest:
                packs.append([])
            packs[-1].append(k)
        for p in packs:
            lengths[p[-1]] += max(0, 3 - sum(lengths[j] for j in p))  # three seconds is the shortest clip
        if sum(lengths) * price <= s.visual_budget_usd + 1e-9:
            break
    else:
        raise VisualError(f"VISUAL_BUDGET_USD=${s.visual_budget_usd:g} is too small: this story needs at least ${sum(lengths) * price:.2f} at Kling")
    out = []
    for p in packs:
        room = min(512, KLING_PROMPT // len(p) - 20)
        parts, spots, t = [], [], 0
        for n, k in enumerate(p, 1):
            show, beat, _ = shots[k]
            tail = f". {CAMERA[beat]}. {look}. No text, no logos"
            words = (show.strip(" .")[: max(60, room - len(tail))] + tail)[:room].replace(";", ",")
            parts.append(f"shot {n}, {lengths[k]}, {words};" if s.kling_model.startswith("kling-3") else f"Shot {n} ({lengths[k]}s): {words}.")
            spots.append((k, t, t + lengths[k]))
            t += lengths[k]
        out.append({"prompt": " ".join(parts), "seconds": t, "cost": t * price, "spots": spots})
    return out


def _kling(method: str, path: str, **kw):
    """-> the data of the answer. Waits while Kling is still busy with our other clips."""
    s = get_settings()
    end = time.monotonic() + GENERATION_TIMEOUT
    while True:
        try:
            r = httpx.request(method, s.kling_base_url + path, headers={"Authorization": f"Bearer {s.kling_api_key.get_secret_value()}"}, timeout=60, **kw)
        except httpx.HTTPError as e:
            raise RuntimeError(f"Kling could not be reached: {type(e).__name__}") from e
        try:
            body = r.json()
        except ValueError:
            body = {}
        code = body.get("code")
        if r.status_code == 200 and code == 0:
            return body["data"]
        if code in (1302, 1303) and time.monotonic() < end:
            time.sleep(POLL * 2)
            continue
        if r.status_code >= 500:
            raise RuntimeError(f"Kling answered {r.status_code}")
        why = {1101: "the account has no balance left", 1102: "the resource pack is used up or expired", 1103: "the key may not use this model",
               1301: "the content policy blocked this scene"}.get(code) or ("the API key was rejected" if r.status_code == 401 else str(body.get("message") or r.status_code)[:200])
        raise VisualError(f"Kling refused: {why}.")


def _kling_submit(prompt: str, seconds: int, ref: str) -> dict:
    s = get_settings()
    try:  # ordered just before a crash? Then it is paid for already.
        known = [t for t in _kling("GET", "/tasks", params={"external_task_ids": ref}) or [] if t.get("external_id") == ref]
    except VisualError:
        known = []
    if known:
        task = known[0]
    else:
        settings = {"resolution": s.kling_resolution, "aspect_ratio": "9:16", "duration": seconds}
        if s.kling_model == "kling-3.0":
            settings |= {"audio": "off", "multi_shot": True}
        task = _kling("POST", f"/text-to-video/{s.kling_model}", json={"prompt": prompt, "settings": settings, "options": {"external_task_id": ref, "watermark_info": {"enabled": False}}})
    return {"provider": "kling", "id": task["id"], "prompt": prompt, "model": s.kling_model}


def _kling_collect(order: dict, cancelled: Check) -> str:
    end = time.monotonic() + GENERATION_TIMEOUT
    while True:
        task = next((t for t in _kling("GET", "/tasks", params={"task_ids": order["id"]}) or [] if t["id"] == order["id"]), {})
        if task.get("status") == "failed":
            raise VisualError(f"Kling could not make this clip: {str(task.get('message'))[:200]}")
        if task.get("status") == "succeeded":
            url = next((o.get("url") for o in task.get("outputs") or [] if o.get("type") == "video"), None)
            if not url:
                raise VisualError("Kling returned no video.")
            return url
        if cancelled and cancelled():
            raise Cancelled("cancelled")
        if time.monotonic() > end:
            raise VisualError("Kling took too long.")
        time.sleep(POLL)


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


def submit(prompt: str, seconds: int = 0, ref: str = "") -> dict:
    """Order one clip. The answer must be saved before anything else happens: it is already being paid for."""
    s = get_settings()
    if s.kling_api_key:
        return _kling_submit(prompt, seconds, ref)
    r = _call("POST", f"{s.fal_base_url}/{s.video_model}", json={"prompt": prompt, "aspect_ratio": "9:16", "duration": s.video_seconds} | s.video_extra)
    return {"status": r["status_url"], "result": r["response_url"], "prompt": prompt, "model": s.video_model}


def collect(order: dict, cancelled: Check = None) -> str:
    """Wait for an ordered clip. -> its download address"""
    if order.get("provider") == "kling":
        return _kling_collect(order, cancelled)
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
