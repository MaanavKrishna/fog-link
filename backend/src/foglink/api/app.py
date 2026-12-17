"""FastAPI app: every endpoint in contracts/types.ts under /api.

Responses are contract dataclasses serialised with `to_json`, so the JSON is the contract with no mapping layer.
Request bodies are decoded strictly with the same contract types and checked by `requests.py`. Every failure is an
`ApiError` body; unexpected errors are logged by type and path only and answered without internals.
"""

from __future__ import annotations

import logging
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
from foglink.api import requests as req
from foglink.api.guard import GuardMiddleware, RateLimiter
from foglink.api.requests import BadRequest
from foglink.engine.contract import to_json
from foglink.engine.decode import DecodeError
from foglink.service import NotFound, Services, services_from_env

DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"
LangQuery = Annotated[Literal["en", "hi"], Query()]
log = logging.getLogger("foglink.api")


def allowed_origins() -> list[str]:
    origins = [o.strip() for o in os.environ.get("FOGLINK_CORS_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()]
    if "*" in origins:
        raise ValueError("FOGLINK_CORS_ORIGINS must list origins; '*' is not allowed")
    return origins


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


def create_app(services_factory: Callable[[], Services] = services_from_env) -> FastAPI:
    docs = os.environ.get("FOGLINK_DOCS", "1") == "1"
    app = FastAPI(
        title="Fog Link API",
        version="1.2",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins(),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        max_age=600,
    )
    services = lru_cache(maxsize=1)(services_factory)
    limiter = lru_cache(maxsize=1)(lambda: RateLimiter(services().store, services().clock))
    rate_limits_on = os.environ.get("FOGLINK_RATE_LIMITS", "1") == "1"
    app.add_middleware(GuardMiddleware, limiter=lambda: limiter() if rate_limits_on else None)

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
        return _error(400, "bad-request", f"{where}: {first.get('msg', 'invalid')}"[:200])

    @app.exception_handler(SourceUnavailable)
    async def upstream(_: Request, e: SourceUnavailable) -> JSONResponse:
        return _error(502, "source-unavailable", str(e))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return _error(e.status_code, "not-found" if e.status_code == 404 else "http-error", str(e.detail)[:200])

    @app.exception_handler(Exception)
    async def unexpected(request: Request, e: Exception) -> JSONResponse:
        log.error("unhandled %s on %s %s", type(e).__name__, request.method, request.url.path)
        return _error(500, "internal-error", "Something went wrong on our side.")

    @app.get("/api/health")
    def health() -> JSONResponse:
        return _ok(services().health())

    @app.get("/api/airports")
    def airports() -> JSONResponse:
        return _ok(list(services().data.airports.values()))

    @app.get("/api/fog")
    def fog(airports: Annotated[str, Query(max_length=60)]) -> JSONResponse:
        s = services()
        return _ok(s.fog([s.airport(c) for c in req.airport_list(airports)]))

    @app.get("/api/climatology/{icao}")
    def climatology(icao: str) -> JSONResponse:
        return _ok(services().climatology(req.icao(icao)))

    @app.get("/api/plan")
    def plan(
        from_: Annotated[str, Query(alias="from", max_length=5)],
        to: Annotated[str, Query(max_length=5)],
        day: Annotated[date, Query(alias="date")],
        lang: LangQuery = "en",
    ) -> JSONResponse:
        s = services()
        when = req.plan_date(day, req.today_ist(s.clock()))
        return _ok(s.plan(req.code(from_, "from"), req.code(to, "to"), when, lang))

    @app.get("/api/examples")
    def examples(lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().examples(lang))

    @app.post("/api/trip/assess")
    async def assess(request: Request) -> JSONResponse:
        s = services()
        legs, transfer, lang = req.assess_request(await _json_body(request), s.clock())
        return _ok(s.assess(legs, transfer, lang))

    @app.post("/api/ticket/parse")
    async def ticket_parse(request: Request) -> JSONResponse:
        text, lang = req.ticket_request(await _json_body(request))
        return _ok(services().parse_ticket(text, lang))

    @app.post("/api/explain")
    async def explain(request: Request) -> JSONResponse:
        assessment, lang = req.explain_request(await _json_body(request))
        return _ok(services().explain(assessment, lang))

    @app.get("/api/pulse")
    def pulse(airport: Annotated[str, Query(max_length=5)], lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().pulse(req.code(airport, "airport"), lang))

    @app.get("/api/rules")
    def rules(lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().rules(lang))

    @app.get("/api/sources")
    def sources() -> JSONResponse:
        return _ok(services().sources())

    return app
