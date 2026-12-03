"""Upload retention: periodically delete uploaded documents older than the configured age.

Enabled by ``UPLOAD_RETENTION_HOURS`` (0 = off). It deletes *every* document older than the
cutoff in every tenant except the sample corpus (owned by ``SEED_OWNER_ID``), so it is meant
for public demos, not for a deployment holding real tenants' documents.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import structlog

from app.container import Container
from app.demo import SEED_OWNER_ID
from app.domain.entities import utcnow

log = structlog.get_logger(__name__)


async def purge_expired_uploads(container: Container) -> int:
    hours = container.settings.upload_retention_hours
    if hours <= 0:
        return 0
    cutoff = utcnow() - timedelta(hours=hours)
    return await container.documents.purge_created_before(cutoff, keep_owner_ids=(SEED_OWNER_ID,))


async def retention_loop(container: Container) -> None:
    """Runs until cancelled. A failed sweep is logged and retried on the next tick."""
    interval = container.settings.upload_cleanup_interval_seconds
    while True:
        try:
            await purge_expired_uploads(container)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # keep the loop alive across transient DB errors
            log.warning("retention.sweep_failed", error=str(exc))
        await asyncio.sleep(interval)
