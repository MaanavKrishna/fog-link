"""FastAPI app: every endpoint in contracts/types.ts under /api.

Responses are contract dataclasses serialised with `to_json`, so the JSON is the contract with no mapping layer.
Request bodies are decoded with the same contract types. Every failure is an `ApiError` body.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from foglink.adapters.http import SourceUnavailable
from foglink.engine.contract import Lang, Leg, TripAssessment, to_json
from foglink.engine.decode import DecodeError, from_json
from foglink.engine.timeutil import parse_iso
from foglink.service import NotFound, Services, services_from_env

MAX_LEGS = 6
LangQuery = Annotated[Literal["en", "hi"], Query()]
MAX_TICKET_CHARS = 5000
DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"


class BadRequest(ValueError):
    """The request is malformed. The message is safe to show."""


def _error(status: int, error: str, detail: str | None = None) -> JSONResponse:
    body: dict[str, Any] = {"error": error}
    if detail:
        body["detail"] = detail
    return JSONResponse(body, status_code=status)


def _ok(value: Any) -> JSONResponse:
    return JSONResponse(to_json(value))


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError as e:
        raise BadRequest("Body must be JSON") from e
    if not isinstance(body, dict):
        raise BadRequest("Body must be a JSON object")
    return body


def _lang(body: dict[str, Any]) -> Lang:
    lang = body.get("lang", "en")
    if lang == "en":
        return "en"
    if lang == "hi":
        return "hi"
    raise BadRequest("lang must be 'en' or 'hi'")


def _check_times(i: int, leg: Leg) -> None:
    """Both times must be ISO 8601 and in order. /ticket/parse sends "" for a time it could not read."""
    times = []
    for field in ("scheduledDep", "scheduledArr"):
        value = getattr(leg, field)
        try:
            times.append(parse_iso(value))
        except ValueError as e:
            raise BadRequest(f"$.legs[{i}].{field}: {value!r} is not an ISO 8601 time") from e
    if times[1] <= times[0]:
        raise BadRequest(f"$.legs[{i}]: scheduledArr must be after scheduledDep")


def create_app(services_factory: Callable[[], Services] = services_from_env) -> FastAPI:
    app = FastAPI(title="Fog Link API", version="1.1", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.environ.get("FOGLINK_CORS_ORIGINS", DEFAULT_ORIGINS).split(","),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    services = lru_cache(maxsize=1)(services_factory)

    @app.exception_handler(NotFound)
    async def not_found(_: Request, e: NotFound) -> JSONResponse:
        return _error(404, "not-found", str(e))

    @app.exception_handler(BadRequest)
    @app.exception_handler(DecodeError)
    async def bad_request(_: Request, e: Exception) -> JSONResponse:
        return _error(400, "bad-request", str(e))

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", []))
        return _error(400, "bad-request", f"{where}: {first.get('msg', 'invalid')}")

    @app.exception_handler(SourceUnavailable)
    async def upstream(_: Request, e: SourceUnavailable) -> JSONResponse:
        return _error(502, "source-unavailable", str(e))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return _error(e.status_code, "not-found" if e.status_code == 404 else "http-error", str(e.detail))

    @app.exception_handler(Exception)
    async def unexpected(_: Request, e: Exception) -> JSONResponse:
        return _error(500, "internal-error", type(e).__name__)

    @app.get("/api/health")
    def health() -> JSONResponse:
        return _ok(services().health())

    @app.get("/api/airports")
    def airports() -> JSONResponse:
        return _ok(list(services().data.airports.values()))

    @app.get("/api/fog")
    def fog(airports: Annotated[str, Query(description="Comma-separated IATA or ICAO codes")]) -> JSONResponse:
        codes = [c.strip() for c in airports.split(",") if c.strip()]
        if not codes or len(codes) > 10:
            raise BadRequest("Give between 1 and 10 airport codes")
        s = services()
        return _ok(s.fog([s.airport(c) for c in codes]))

    @app.get("/api/climatology/{icao}")
    def climatology(icao: str) -> JSONResponse:
        return _ok(services().climatology(icao))

    @app.get("/api/plan")
    def plan(
        from_: Annotated[str, Query(alias="from")],
        to: Annotated[str, Query()],
        day: Annotated[date, Query(alias="date")],
        lang: LangQuery = "en",
    ) -> JSONResponse:
        return _ok(services().plan(from_, to, day, lang))

    @app.get("/api/examples")
    def examples(lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().examples(lang))

    @app.post("/api/trip/assess")
    async def assess(request: Request) -> JSONResponse:
        body = await _json_body(request)
        legs = from_json(list[Leg], body.get("legs"), "$.legs")
        if not 1 <= len(legs) <= MAX_LEGS:
            raise BadRequest(f"Give between 1 and {MAX_LEGS} legs")
        if len({leg.id for leg in legs}) != len(legs):
            raise BadRequest("Leg ids must be unique")
        for i, leg in enumerate(legs):
            _check_times(i, leg)
        transfer = body.get("transferMinutes")
        if transfer is not None and (
            not isinstance(transfer, int) or isinstance(transfer, bool) or not 0 <= transfer <= 1440
        ):
            raise BadRequest("transferMinutes must be a whole number from 0 to 1440")
        return _ok(services().assess(legs, transfer, _lang(body)))

    @app.post("/api/ticket/parse")
    async def ticket_parse(request: Request) -> JSONResponse:
        body = await _json_body(request)
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise BadRequest("text must be a non-empty string")
        if len(text) > MAX_TICKET_CHARS:
            raise BadRequest(f"text must be at most {MAX_TICKET_CHARS} characters")
        return _ok(services().parse_ticket(text, _lang(body)))

    @app.post("/api/explain")
    async def explain(request: Request) -> JSONResponse:
        body = await _json_body(request)
        assessment = from_json(TripAssessment, body.get("assessment"), "$.assessment")
        return _ok(services().explain(assessment, _lang(body)))

    @app.get("/api/pulse")
    def pulse(airport: Annotated[str, Query()], lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().pulse(airport, lang))

    @app.get("/api/rules")
    def rules(lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().rules(lang))

    @app.get("/api/sources")
    def sources() -> JSONResponse:
        return _ok(services().sources())

    return app
