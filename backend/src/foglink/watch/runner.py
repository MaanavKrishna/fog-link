"""Process every due watch on a laptop, where no EventBridge calls the watcher."""

from __future__ import annotations

import logging
from datetime import datetime

from foglink.watch.schedulers import LocalScheduler
from foglink.watch.service import CheckResult, WatchService

log = logging.getLogger("foglink.watch")


def run_due(service: WatchService, scheduler: LocalScheduler, now: datetime) -> list[CheckResult]:
    """Check each watch due at `now`, earliest first. One failure is logged by type and does not stop the rest;
    that watch stays due and is tried again on the next run."""
    results: list[CheckResult] = []
    for watch_id in scheduler.due(now):
        try:
            results.append(service.check(watch_id))
        except Exception as e:
            log.warning("watch %s: check failed (%s)", watch_id, type(e).__name__)
    return results
