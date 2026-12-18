"""Where a slow request's time goes. Stages are recorded per request (and once per container for start-up work:
keys from SSM, the station list); a request slower than SLOW_SECONDS logs them at INFO as one JSON line."""

from __future__ import annotations

import contextvars
import time
from collections.abc import Iterator
from contextlib import contextmanager

SLOW_SECONDS = 3.0
_stages: contextvars.ContextVar[list[tuple[str, float]] | None] = contextvars.ContextVar("foglink_stages", default=None)
_startup: list[tuple[str, float]] = []  # container start-up work, reported with the first request that follows
IMPORTED_AT = time.perf_counter()


def begin() -> list[tuple[str, float]]:
    stages: list[tuple[str, float]] = []
    if _startup:
        stages.extend(_startup)
        _startup.clear()
    _stages.set(stages)
    return stages


def add(stage: str, seconds: float) -> None:
    stages = _stages.get()
    if stages is None:
        _startup.append((stage, seconds))
    else:
        stages.append((stage, seconds))


@contextmanager
def stage(name: str) -> Iterator[None]:
    started = time.perf_counter()
    try:
        yield
    finally:
        add(name, time.perf_counter() - started)
