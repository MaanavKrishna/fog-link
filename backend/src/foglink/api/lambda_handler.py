"""AWS Lambda entry point behind API Gateway. Ready for deployment; unused when running locally.

A scheduled event {"foglink-warm": true} (every 5 minutes, infra) keeps a container warm: it builds the services
(keys from SSM, static data), loads the station list, the fog model and the parser's place index, and answers. It
makes no RailRadar or AeroDataBox call and touches no budget.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any

from mangum import Mangum

from foglink.api.app import create_app

app = create_app()
_http = Mangum(app, lifespan="off")


def warm() -> dict[str, Any]:
    from foglink.api.v2 import model_for, station_index
    from foglink.v2.parse import parse_text

    started = time.perf_counter()
    services = app.state.services()
    data = services.data
    _ = (data.stations, data.airports, data.climatology, data.rules, data.fog_blend_weights)
    model_for(services)
    station_index(services)
    parse_text("12230 MB to LKO", date(2026, 12, 19), data.stations, data.airports)  # builds the place index
    return {"warm": True, "stations": len(data.stations), "seconds": round(time.perf_counter() - started, 3)}


def handler(event: Any, context: Any) -> Any:
    if isinstance(event, dict) and event.get("foglink-warm"):
        return warm()
    return _http(event, context)
