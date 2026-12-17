"""Write real responses from a running server to backend/fixtures/<name>.json for the web app to develop against.

Run with the server up:  uv run python scripts/capture_fixtures.py [base-url]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

GETS = {
    "health": "/api/health",
    "airports": "/api/airports",
    "fog": "/api/fog?airports=DEL,LKO",
    "climatology_VIDP": "/api/climatology/VIDP",
    "rules": "/api/rules",
    "sources": "/api/sources",
    "plan": "/api/plan?from=DEL&to=BLR&date=2026-12-21",
    "pulse": "/api/pulse?airport=DEL",
    "error_not_found": "/api/climatology/XXXX",
}
POSTS = {
    "trip_assess": ("/api/trip/assess", "trip_assess.request.json"),
    "ticket_parse": ("/api/ticket/parse", "ticket_parse.request.json"),
}


def main(base: str) -> None:
    with httpx.Client(base_url=base, timeout=60) as client:
        for name, path in GETS.items():
            save(name, client.get(path))
        for name, (path, request_file) in POSTS.items():
            request = FIXTURES / request_file
            save(name, client.post(path, json=json.loads(request.read_text(encoding="utf-8"))))
        assessment = json.loads((FIXTURES / "trip_assess.json").read_text(encoding="utf-8"))
        for lang in ("en", "hi"):
            save(f"explain_{lang}", client.post("/api/explain", json={"assessment": assessment, "lang": lang}))


def save(name: str, response: httpx.Response) -> None:
    text = json.dumps(response.json(), indent=1, ensure_ascii=False) + "\n"
    (FIXTURES / f"{name}.json").write_text(text, encoding="utf-8")
    print(f"{response.status_code} {name}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8787")
