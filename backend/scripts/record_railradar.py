"""Record real RailRadar responses into tests/recorded for offline tests. Each path is one call of the monthly
quota (500): run only by hand, with RAILRADAR_API_KEY in the environment. The key is never printed or saved.

    uv run --env-file ../.env python scripts/record_railradar.py "/v1/trains/12230/delay" ...
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1] / "tests" / "recorded" / "api.railradar.in"
ALLOWED_PREFIXES = ("/v1/trains/", "/v1/stations/", "/v1/lookup/search/")


def main(paths: list[str]) -> None:
    key = os.environ.get("RAILRADAR_API_KEY")
    if not key:
        sys.exit("RAILRADAR_API_KEY is not set")
    with httpx.Client(
        base_url="https://api.railradar.in", headers={"User-Agent": "foglink-student-project"}, timeout=20
    ) as client:
        for target in paths:
            parts = urlsplit(target)
            if not parts.path.startswith(ALLOWED_PREFIXES) or "ntes" in parts.path or "pnr" in parts.path:
                sys.exit(f"refused path {parts.path}")
            response = client.get(target, headers={"X-Api-Key": key})
            # Saved by path: RecordedTransport ignores the query.
            out = ROOT / (parts.path.removeprefix("/") + ".json")
            out.parent.mkdir(parents=True, exist_ok=True)
            body = response.json()
            out.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n")
            size = len(response.content)
            print(response.status_code, target, "->", out.relative_to(ROOT.parent.parent), size, "bytes")


if __name__ == "__main__":
    main(sys.argv[1:])
