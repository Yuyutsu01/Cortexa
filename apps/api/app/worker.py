"""Cortexa Agent Worker.

Run with ``python -m app.worker``. Executes queued agent tasks until stopped,
re-queues tasks abandoned by crashed workers, and sleeps on a Redis wakeup list
(falling back to polling) when the queue is empty.
"""

import asyncio
import contextlib
import logging
import signal

from app import agents as _agents  # noqa: F401  (registers built-in agents and tools)
from app.core.config import get_settings
from app.core.database import close_database_connection, get_session_factory
from app.core.logging import setup_logging
from app.core.redis import close_redis_connection, get_redis_client
from app.runtime.runner import WAKEUP_KEY, TaskRunner

logger = logging.getLogger("cortexa.worker")

RECOVERY_INTERVAL_SECONDS = 60.0


async def _wait_for_work(timeout: float, stop: asyncio.Event) -> None:
    try:
        client = get_redis_client()
        await asyncio.wait_for(
            client.brpop([WAKEUP_KEY], timeout=max(1, int(timeout))),  # type: ignore[arg-type, unused-ignore]
            timeout + 1,
        )
    except Exception:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout)


async def run_worker() -> None:
    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    runner = TaskRunner(get_session_factory())
    stop = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError, RuntimeError):  # Windows
            loop.add_signal_handler(sig, stop.set)

    logger.info(
        "Worker %s started (poll every %.1fs)", runner.worker_id, settings.WORKER_POLL_SECONDS
    )
    last_recovery = 0.0
    try:
        while not stop.is_set():
            now = loop.time()
            if now - last_recovery >= RECOVERY_INTERVAL_SECONDS:
                recovered = await runner.recover_stale()
                if recovered:
                    logger.warning("Re-queued %d stale task(s)", recovered)
                last_recovery = now
            executed = await runner.drain(max_tasks=25)
            if executed == 0:
                await _wait_for_work(settings.WORKER_POLL_SECONDS, stop)
    finally:
        logger.info("Worker %s stopping", runner.worker_id)
        await close_database_connection()
        await close_redis_connection()


def main() -> None:
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run_worker())


if __name__ == "__main__":
    main()
