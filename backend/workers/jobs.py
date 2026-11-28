"""Workers for durable generation requests; intentionally no automatic retries."""
from backend.workers.celery_app import celery_app


@celery_app.task(name="jobs.execute", acks_late=True, reject_on_worker_lost=True, soft_time_limit=600, time_limit=660)
def execute_job(job_id: str) -> dict:
    from backend.jobs import run_job
    return run_job(job_id)


@celery_app.task(name="jobs.recover")
def recover() -> dict:
    from backend.jobs import recover_jobs
    return recover_jobs()
