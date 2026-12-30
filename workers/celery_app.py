from __future__ import annotations

from celery import Celery
from celery.signals import setup_logging, worker_process_init, worker_ready

from config.settings import get_settings

QUEUE = "clips"
s = get_settings()
app = Celery("auto-clipper", broker=s.redis_url, include=["workers.tasks"])
app.conf.update(
    task_default_queue=QUEUE,
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    worker_max_tasks_per_child=5,      # give model memory back to the system regularly
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_timeout": 10, "socket_connect_timeout": 10},
    timezone="UTC",
    beat_schedule_filename=str(s.storage_dir / ".celerybeat-schedule"),
    beat_schedule={"recover": {"task": "workers.tasks.recover", "schedule": 60.0, "options": {"expires": 50}}},
)


@setup_logging.connect
def _logging(**_):
    from config.logging_setup import setup_logging as go

    go("worker")


@worker_process_init.connect
def _fresh_connections(**_):
    # connections opened in the parent must not be shared with forked children
    from database.session import get_engine

    get_engine().dispose(close=False)


@worker_ready.connect
def _on_ready(**_):
    from workers.recovery import recover

    recover(startup=True)
