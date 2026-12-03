"""Ingestion worker: claims jobs from Postgres (FOR UPDATE SKIP LOCKED) and processes them.

Run N replicas for throughput; SKIP LOCKED guarantees a job is claimed by one worker at a time,
and the lease (locked_until) lets another worker recover a job whose worker crashed.

    python -m app.workers.ingestion_worker
"""

from __future__ import annotations

import asyncio
import contextlib
import signal

import structlog

from app.container import Container, build_container
from app.core.config import get_settings
from app.core.logging import configure_logging

log = structlog.get_logger(__name__)


async def poll_queue(container: Container, stop: asyncio.Event) -> None:
    """Process runnable jobs until ``stop`` is set: new uploads, due retries and jobs whose
    lease expired. Used by the worker process and, in inline mode, inside the API."""
    interval = container.settings.worker_poll_interval_seconds
    while not stop.is_set():
        try:
            outcome = await container.ingestion.process_next()
        except Exception:
            log.exception("worker.loop_error")
            outcome = None
        if outcome is None:  # queue empty (or transient DB error): back off
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=interval)


async def run(stop: asyncio.Event) -> None:
    settings = get_settings()
    container = build_container(settings)
    log.info("worker.started", embedding_model=container.embedder.model)
    try:
        await poll_queue(container, stop)
    finally:
        await container.aclose()
        log.info("worker.stopped")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    stop = asyncio.Event()

    async def _main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:  # Windows event loop
                signal.signal(sig, lambda *_: stop.set())
        await run(stop)

    asyncio.run(_main())


if __name__ == "__main__":
    main()
