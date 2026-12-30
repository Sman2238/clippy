"""Starts the Celery worker with a concurrency that fits this machine. Run: python -m workers.start"""
from __future__ import annotations

from config.resources import detect
from config.settings import get_settings
from workers.celery_app import QUEUE, app

if __name__ == "__main__":
    get_settings().ensure_dirs()
    app.worker_main(["worker", "--beat", f"--concurrency={detect().worker_concurrency}", "--queues", QUEUE, "--loglevel", get_settings().log_level])
