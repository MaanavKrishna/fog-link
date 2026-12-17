"""Entry point of the watcher Lambda: EventBridge Scheduler calls it with {"watchId": ...}."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from foglink.watch import wiring
from foglink.watch.service import WatchService

WATCH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def check_handler(
    event: Any, context: Any, service_factory: Callable[[], WatchService] | None = None
) -> dict[str, Any]:
    watch_id = event.get("watchId") if isinstance(event, dict) else None
    if not isinstance(watch_id, str) or not WATCH_ID_RE.fullmatch(watch_id):
        return {"outcome": "ignored"}
    service = (service_factory or wiring.default_service)()
    result = service.check(watch_id)
    return {"watchId": result.watchId, "outcome": result.outcome}
