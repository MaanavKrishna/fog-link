"""/api/v2 routes: whole-trip assessment, station board, search, alternatives and the receiver share."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from foglink.adapters.railradar_v2 import RailRadarData
from foglink.api import requests as req
from foglink.api.requests import BadRequest
from foglink.engine.contract import Lang, Leg, LegStatus, to_json
from foglink.engine.timeutil import IST, parse_iso
from foglink.service import Services
from foglink.v2 import service as v2
from foglink.v2.assess import Deps

LangQuery = Annotated[Lang, Query()]


def rail_for(services: Services) -> RailRadarData:
    """One RailRadarData per Services, sharing its HTTP client, store and key."""
    cached = getattr(services, "_rail_v2", None)
    if cached is None:
        trains = services.trains
        cached = RailRadarData(trains._client, services.store, trains._key)
        object.__setattr__(services, "_rail_v2", cached)
    return cached


def deps_for(services: Services, client: str | None) -> Deps:
    def flight_status(leg: Leg, now: datetime, lang: Lang) -> LegStatus:
        return services.status(leg, services.clock(), lang, client)

    return Deps(
        data=services.data,
        store=services.store,
        rail=rail_for(services),
        fog=services.fog,
        flight_status=flight_status,
        clock=services.clock,
        client=client,
    )


def _client(request: Request) -> str | None:
    state = request.scope.get("state") or {}
    client = state.get("client")
    return client if isinstance(client, str) else None


async def _body(request: Request) -> dict[str, object]:
    try:
        body = await request.json()
    except ValueError as e:
        raise BadRequest("Body must be JSON") from e
    if not isinstance(body, dict):
        raise BadRequest("Body must be a JSON object")
    return body


def register_v2(app: FastAPI, services: Callable[[], Services]) -> None:
    @app.post("/api/v2/assess")
    async def assess(request: Request) -> JSONResponse:
        s = services()
        journey = v2.journey_from_body(await _body(request), s.clock().astimezone(IST).date())
        return JSONResponse(to_json(v2.run_assessment(journey, deps_for(s, _client(request)))))

    @app.get("/api/v2/stations/{code}/board")
    def board(code: str, request: Request, hours: int = 4, lang: LangQuery = "en") -> JSONResponse:
        s = services()
        return JSONResponse(to_json(v2.station_board(rail_for(s), code, hours, lang, _client(request))))

    @app.get("/api/v2/search/stations")
    def search_stations(
        request: Request, q: Annotated[str, Query(max_length=60)], lang: LangQuery = "en"
    ) -> JSONResponse:
        return JSONResponse(to_json(v2.search_stations(rail_for(services()), q, lang, _client(request))))

    @app.get("/api/v2/search/trains")
    def search_trains(request: Request, q: Annotated[str, Query(max_length=60)]) -> JSONResponse:
        return JSONResponse(to_json(v2.search_trains(rail_for(services()), q, _client(request))))

    @app.get("/api/v2/alternatives")
    def alternatives(
        request: Request,
        from_: Annotated[str, Query(alias="from", max_length=6)],
        to: Annotated[str, Query(max_length=6)],
        day: Annotated[date, Query(alias="date")],
        after: Annotated[str, Query(max_length=40)],
        needBy: Annotated[str | None, Query(max_length=40)] = None,
        legId: Annotated[str | None, Query(max_length=20)] = None,
    ) -> JSONResponse:
        s = services()
        when = req.plan_date(day, req.today_ist(s.clock()))
        try:
            after_at, need_at = parse_iso(after), parse_iso(needBy) if needBy else None
        except ValueError as e:
            raise BadRequest("after and needBy must be ISO times with offset") from e
        result = v2.alternatives(rail_for(s), from_, to, when, after_at, need_at, legId, _client(request))
        return JSONResponse(to_json(result))

    @app.post("/api/v2/share")
    async def share(request: Request) -> JSONResponse:
        s = services()
        journey = v2.journey_from_body(await _body(request), s.clock().astimezone(IST).date())
        return JSONResponse({"code": v2.create_share(s.store, journey)})

    @app.get("/api/v2/share/{code}")
    def share_view(
        code: str,
        request: Request,
        travel: Annotated[int | None, Query(ge=0, le=600)] = None,
        lang: LangQuery = "en",
    ) -> JSONResponse:
        s = services()
        journey = v2.load_share(s.store, code)
        journey.lang = lang
        a = v2.run_assessment(journey, deps_for(s, _client(request)))
        return JSONResponse(to_json(v2.receiver_view(code, a, travel, lang)))
