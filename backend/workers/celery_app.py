from __future__ import annotations

from celery import Celery
from celery.signals import task_prerun, task_postrun, task_failure

from config.settings import settings


broker = "memory://" if settings.celery_always_eager else settings.redis_url
backend = "cache+memory://" if settings.celery_always_eager else settings.redis_url
celery_app = Celery("agentic_sm_manager", broker=broker, backend=backend)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    task_track_started=True,
    task_soft_time_limit=600,
    task_time_limit=660,
    broker_transport_options={"visibility_timeout": 1800},
    result_expires=86400,
    worker_prefetch_multiplier=1,
)

if settings.celery_always_eager:
    # No Redis required. Celery tasks run inline, and delay/apply_async execute immediately.
    celery_app.conf.update(task_always_eager=True, task_eager_propagates=True)

# Explicit module imports also work when the worker is launched with only -A.
# autodiscover_tasks expects package names and can miss a module named tasks.
celery_app.conf.imports = ("backend.workers.tasks", "backend.workers.jobs")

# Route tasks to named queues so you can run dedicated workers.
celery_app.conf.task_routes = {
    "jobs.*": {"queue": "content"},
    "content_generator_worker.*": {"queue": "content"},
    "post_scheduler_worker.*": {"queue": "scheduler"},
    "comment_monitor_worker.*": {"queue": "comments"},
    "analytics_collector_worker.*": {"queue": "analytics"},
    "agent_engine.*": {"queue": "agent"},
    "engagement.*": {"queue": "engagement"},
    "scheduler.*": {"queue": "content"},
    "comment_intelligence.*": {"queue": "comments"},
    "analytics.*": {"queue": "analytics"},
}

def build_beat_schedule(orchestrator_enabled: bool) -> dict:
    # Publishing has a dedicated cadence so generation cannot delay due posts.
    schedule = {
        "generation-jobs-recover-every-30-seconds": {
            "task": "jobs.recover", "schedule": 30.0,
        },
        "post-scheduler-worker-tick-every-minute": {
            "task": "post_scheduler_worker.tick", "schedule": 60.0,
        },
    }
    if orchestrator_enabled:
        schedule["orchestrator-tick-every-2-min"] = {
            "task": "orchestrator.tick", "schedule": 120.0,
        }
    else:
        schedule.update({
            "scheduler-tick-every-5-min": {"task": "scheduler.tick", "schedule": 300.0},
            "comment-monitor-worker-tick-every-2-min": {"task": "comment_monitor_worker.tick", "schedule": 120.0},
            "engagement-tick-every-5-min": {"task": "engagement.tick", "schedule": 300.0},
            "analytics-collector-worker-tick-every-15-min": {"task": "analytics_collector_worker.tick", "schedule": 900.0},
            "agent-engine-tick-all-every-6-hours": {"task": "agent_engine.tick_all", "schedule": 21600.0},
        })
    return schedule


celery_app.conf.beat_schedule = build_beat_schedule(settings.orchestrator_enabled)


@task_prerun.connect
def _task_started(sender=None, task_id=None, **kwargs):
    from backend.dev.heartbeat import mark_start
    mark_start(str(sender.name), meta={"task_id": task_id})


@task_postrun.connect
def _task_finished(sender=None, task_id=None, state=None, retval=None, **kwargs):
    from backend.dev.heartbeat import mark_finish
    result_failed = isinstance(retval, dict) and retval.get("ok") is False
    ok = state == "SUCCESS" and not result_failed
    mark_finish(str(sender.name), ok=ok, error=(str(retval.get("error", "Task returned a failure")) if result_failed else (type(retval).__name__ if state != "SUCCESS" else None)), meta={"task_id": task_id, "state": state})


@task_failure.connect
def _task_failed(sender=None, task_id=None, exception=None, **kwargs):
    from backend.dev.heartbeat import mark_finish
    mark_finish(str(sender.name), ok=False, error=type(exception).__name__, meta={"task_id": task_id})
