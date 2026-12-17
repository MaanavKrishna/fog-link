"""Daily caps for watch emails, counted in the shared store before anything is sent. All of them fail closed.

`adapters.http.Budget` keys its days on the wall clock and also needs a monthly allowance; these caps are daily
only and follow the service's injected clock, so they get a small counter of their own built the same way:
the counter is raised first and the send refused when the total passes the limit, so racing instances cannot
overshoot, and a refused attempt still counts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from foglink.store.base import Store

NAMESPACE = "watch-cap"
_TWO_DAYS = 2 * 24 * 3600


@dataclass(frozen=True)
class WatchCaps:
    per_address_alive: int = 3  # watches alive (pending or active) per address
    per_address_confirm_daily: int = 3  # confirmation emails per address per day
    per_watch_alerts_daily: int = 10  # alert emails per watch per day
    per_client_daily: int = 5  # watches created per client per day
    global_confirm_daily: int = 50  # confirmation emails per day, whole service
    global_mail_daily: int = 300  # all emails per day, whole service


class DailyCounter:
    def __init__(self, store: Store, clock: Callable[[], datetime]) -> None:
        self._store, self._clock = store, clock

    def take(self, name: str, limit: int) -> bool:
        """Count one unit under `name` for today (UTC); False when that passes `limit`."""
        day = self._clock().astimezone(UTC).strftime("%Y-%m-%d")
        return self._store.incr(NAMESPACE, f"{name}:{day}", 1, ttl_seconds=_TWO_DAYS) <= limit
