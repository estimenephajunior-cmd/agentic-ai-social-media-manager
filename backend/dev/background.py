from __future__ import annotations

import asyncio
import sys
import traceback

from config.settings import settings


async def run_orchestrator_loop() -> None:
    """
    No-docker dev helper:
    run orchestrator tick on an interval inside the API process.

    This is not meant for production. Use Celery beat + workers there.
    """
    from backend.workers.tasks import orchestrator_tick
    from backend.jobs import recover_jobs

    interval = max(int(settings.dev_orchestrator_interval_seconds or 120), 10)
    while True:
        try:
            await asyncio.to_thread(recover_jobs)
            # Run the sync Celery-style tick outside the event loop thread.
            # This avoids "Already running asyncio in this thread" errors from anyio.run()
            # inside providers/pipelines.
            await asyncio.to_thread(orchestrator_tick)
        except Exception as e:
            # Keep the loop alive, but don't hide the error.
            print(f"[dev.background] orchestrator_tick failed: {e}", file=sys.stderr)
            traceback.print_exc()
        await asyncio.sleep(interval)
