"""`python -m foglink.watch run-due`: process every due watch once, with the local scheduler."""

from __future__ import annotations

import logging
import sys

from foglink.engine.timeutil import utc_now
from foglink.watch.runner import run_due
from foglink.watch.schedulers import LocalScheduler
from foglink.watch.wiring import default_service


def main(argv: list[str]) -> int:
    if argv != ["run-due"]:
        print("usage: python -m foglink.watch run-due", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    service = default_service()
    if not isinstance(service.scheduler, LocalScheduler):
        print("run-due needs FOGLINK_WATCH_SCHEDULER=local", file=sys.stderr)
        return 2
    results = run_due(service, service.scheduler, utc_now())
    for result in results:
        print(f"{result.watchId} {result.outcome} next={result.nextCheckAt or '-'}")
    print(f"{len(results)} watch(es) checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
