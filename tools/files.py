"""Filesystem sandbox: every user- or model-supplied path goes through here."""
from __future__ import annotations

import hashlib
import re
import shutil
import unicodedata
from pathlib import Path

from config.settings import get_settings
from tools.ffmpeg import MediaError, MediaInfo, probe

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".ts", ".mts", ".mpg", ".mpeg", ".flv", ".wmv", ".3gp"}


class AccessDenied(RuntimeError):
    pass


def safe_name(name: str, default: str = "video") -> str:
    name = unicodedata.normalize("NFKC", name).replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^\w.\- ()]", "_", name).strip(" .")
    stem, dot, ext = name.rpartition(".")
    return (f"{stem[:100]}.{ext[:8]}" if dot and stem else name[:100]) or default


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def resolve_media(ref: str) -> Path:
    """Find a server file by name or path. Symlinks are resolved before the containment check."""
    roots = [r.resolve() for r in get_settings().media_roots]
    p = Path(ref)
    options = [p] if p.is_absolute() else [r / p for r in roots]
    for o in options:
        real = o.resolve()
        if any(_inside(real, r) for r in roots) and real.is_file():
            return real
    if p.is_absolute() and not any(_inside(p.resolve(), r) for r in roots):
        raise AccessDenied("That path is outside the folders I'm allowed to read.")
    raise FileNotFoundError(f"No such video file: {ref}")


def resolve_asset(kind: str, name: str) -> Path:
    root = (get_settings().assets_dir / kind).resolve()
    real = (root / name).resolve()
    if not _inside(real, root) or not real.is_file():
        raise FileNotFoundError(f"No file named {name!r} in assets/{kind}")
    return real


def list_assets(kind: str) -> list[str]:
    root = get_settings().assets_dir / kind
    return sorted(p.name for p in root.iterdir() if p.is_file() and not p.name.startswith(".")) if root.is_dir() else []


def list_media(limit: int = 50) -> list[dict]:
    seen: dict[Path, dict] = {}
    for root in get_settings().media_roots:
        if root.is_dir():
            for p in root.rglob("*"):
                if p.suffix.lower() in VIDEO_EXT and p.is_file() and not p.name.startswith("."):
                    st = p.stat()
                    seen[p.resolve()] = {"path": str(p.relative_to(root)), "mb": round(st.st_size / 1e6, 1), "mtime": st.st_mtime}
    return sorted(seen.values(), key=lambda d: -d["mtime"])[:limit]


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_disk(extra_bytes: int = 0) -> None:
    s = get_settings()
    free = shutil.disk_usage(s.storage_dir).free - extra_bytes
    if free < s.min_free_disk_gb * 2**30:
        raise MediaError(f"Not enough disk space on the server: {free / 2**30:.1f} GB would remain, {s.min_free_disk_gb:g} GB must stay free.")


def validate_video(path: Path) -> MediaInfo:
    s = get_settings()
    size = path.stat().st_size
    if size > s.max_video_mb * 1_000_000:
        raise MediaError(f"The file is {size / 1e6:.0f} MB; the limit is {s.max_video_mb} MB.")
    info = probe(path)
    if info.duration > s.max_video_minutes * 60:
        raise MediaError(f"The video is {info.duration / 60:.0f} minutes; the limit is {s.max_video_minutes}.")
    return info


def new_upload_path(name: str, allowed: set[str] = VIDEO_EXT, default: str = ".mp4") -> Path:
    """A path in uploads/ that does not exist yet: originals are never overwritten."""
    up = get_settings().uploads
    up.mkdir(parents=True, exist_ok=True)
    base = Path(safe_name(name))
    if base.suffix.lower() not in allowed:
        base = base.with_name(base.name + default)
    out, n = up / base, 1
    while out.exists():
        out, n = up / f"{base.stem}-{n}{base.suffix}", n + 1
    return out
