from workers.celery_app import app


@app.task(name="workers.tasks.run_job")
def run_job(job_id: str) -> None:
    from workers.pipeline import run

    run(job_id)


@app.task(name="workers.tasks.recover")
def recover() -> None:
    from workers.recovery import recover as go

    go()
