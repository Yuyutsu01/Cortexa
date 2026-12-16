"""Hand newly queued tasks to an executor.

In ``inline`` mode (local development) tasks run in the API process right after the
request that queued them; in ``worker`` mode the dedicated worker picks them up and
Redis is used only to wake it early.
"""

import logging

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.runtime.runner import TaskRunner, wake_workers

logger = logging.getLogger(__name__)


async def dispatch_pending_tasks() -> None:
    """Run (inline) or announce (worker) pending tasks. Safe to call from BackgroundTasks."""
    settings = get_settings()
    mode = settings.TASK_EXECUTION_MODE.lower()
    if mode == "manual":  # tests and scripts drive a TaskRunner themselves
        return
    if mode == "inline":
        try:
            # Drain includes child tasks spawned along the way (e.g. orchestrator stages).
            await TaskRunner(get_session_factory(), worker_id="inline").drain(max_tasks=50)
        except Exception:
            logger.exception("Inline task execution failed")
        return
    await wake_workers()
