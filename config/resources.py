"""Detect what this machine can do and size the pipeline to match. Run: python -m config.resources"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import psutil

from config.settings import get_settings


@dataclass(frozen=True)
class Resources:
    os: str
    python: str
    cpu_model: str
    cpus: int
    ram_gb: float
    ram_available_gb: float
    disk_free_gb: float
    gpu: str | None
    gpu_vram_gb: float
    cuda_usable: bool
    video_encoder: str
    whisper_model: str
    whisper_device: str
    whisper_compute_type: str
    worker_concurrency: int
    threads_per_job: int


def _run(cmd: list[str], timeout: int = 20) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _os_name() -> str:
    try:
        return platform.freedesktop_os_release().get("PRETTY_NAME", platform.platform())
    except OSError:
        return platform.platform()


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.machine()


def available_cpus() -> int:
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    try:  # respect container / systemd CPU quota
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if quota != "max":
            n = min(n, max(1, int(quota) // int(period)))
    except (OSError, ValueError):
        pass
    return max(1, n)


def _gpu() -> tuple[str | None, float]:
    r = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    if r and r.returncode == 0 and r.stdout.strip():
        name, mem = r.stdout.strip().splitlines()[0].rsplit(",", 1)
        return name.strip(), float(mem) / 1024
    return None, 0.0


def _cuda_usable() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def encoder_works(name: str) -> bool:
    """An encoder being listed by ffmpeg doesn't mean the hardware is there: encode a few frames."""
    cmd = ["ffmpeg", "-hide_banner", "-v", "error"]
    vf = "format=yuv420p"
    if name == "h264_vaapi":
        if not Path("/dev/dri/renderD128").exists():
            return False
        cmd += ["-vaapi_device", "/dev/dri/renderD128"]
        vf = "format=nv12,hwupload"
    cmd += ["-f", "lavfi", "-i", "color=black:s=640x360:d=0.2", "-vf", vf, "-c:v", name, "-f", "null", "-"]
    r = _run(cmd)
    return bool(r and r.returncode == 0)


def pick_whisper(ram_gb: float, cpus: int, vram_gb: float, cuda: bool) -> tuple[str, str, str]:
    if cuda and vram_gb >= 5:
        return "large-v3-turbo", "cuda", "float16"
    if cuda and vram_gb >= 2.5:
        return "small", "cuda", "int8_float16"
    if ram_gb >= 12 and cpus >= 8:
        return "medium", "cpu", "int8"
    if ram_gb >= 5 and cpus >= 4:
        return "small", "cpu", "int8"
    if ram_gb >= 3:
        return "base", "cpu", "int8"
    return "tiny", "cpu", "int8"


@lru_cache
def detect() -> Resources:
    s = get_settings()
    cpus = available_cpus()
    vm = psutil.virtual_memory()
    ram = vm.total / 2**30
    gpu, vram = _gpu()
    cuda = _cuda_usable()
    model, device, ctype = pick_whisper(ram, cpus, vram, cuda)
    if s.whisper_model != "auto":
        model = s.whisper_model
    if s.whisper_compute_type != "auto":
        ctype = s.whisper_compute_type
    encoder = next((e for e in ("h264_nvenc", "h264_qsv", "h264_vaapi") if encoder_works(e)), "libx264")
    # One job already saturates 4-6 cores and needs ~4 GB at peak, so scale slowly.
    conc = s.worker_concurrency or max(1, min(4, cpus // 6, int(ram // 6)))
    path = s.storage_dir if s.storage_dir.exists() else s.storage_dir.parent
    return Resources(
        os=_os_name(), python=sys.version.split()[0], cpu_model=_cpu_model(), cpus=cpus,
        ram_gb=round(ram, 1), ram_available_gb=round(vm.available / 2**30, 1),
        disk_free_gb=round(shutil.disk_usage(path).free / 2**30, 1),
        gpu=gpu, gpu_vram_gb=round(vram, 1), cuda_usable=cuda, video_encoder=encoder,
        whisper_model=model, whisper_device=device, whisper_compute_type=ctype,
        worker_concurrency=conc, threads_per_job=max(1, cpus // conc),
    )


if __name__ == "__main__":
    print(json.dumps(asdict(detect()), indent=2))
