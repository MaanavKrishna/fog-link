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
    "examples": "/api/examples",
    "lookup_flight": "/api/lookup?mode=flight&number=6E%20826&date=2026-12-21",
    "lookup_train": "/api/lookup?mode=train&number=12230&date=2026-12-21",
    "examples_hi": "/api/examples?lang=hi",
    "rules_hi": "/api/rules?lang=hi",
    "plan_hi": "/api/plan?from=DEL&to=BLR&date=2026-12-21&lang=hi",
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
        trip = json.loads((FIXTURES / "trip_assess.request.json").read_text(encoding="utf-8"))
        save("trip_assess_hi", client.post("/api/trip/assess", json={**trip, "lang": "hi"}))
        late = {**trip, "assumeDelayMinutes": {trip["legs"][0]["id"]: 120}}
        save("trip_assess_whatif", client.post("/api/trip/assess", json=late))
        for lang in ("en", "hi"):
            save(f"explain_{lang}", client.post("/api/explain", json={"trip": trip, "lang": lang}))


def save(name: str, response: httpx.Response) -> None:
    text = json.dumps(response.json(), indent=1, ensure_ascii=False) + "\n"
    (FIXTURES / f"{name}.json").write_text(text, encoding="utf-8")
    print(f"{response.status_code} {name}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8787")
