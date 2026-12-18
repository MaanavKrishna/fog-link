"""FastAPI app: every endpoint in contracts/types.ts under /api.

Responses are contract dataclasses serialised with `to_json`, so the JSON is the contract with no mapping layer.
Request bodies are decoded strictly with the same contract types and checked by `requests.py`. Every failure is an
`ApiError` body; unexpected errors are logged by type and path only and answered without internals.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from foglink import timing
from foglink.adapters.http import SourceUnavailable
from foglink.api import requests as req
from foglink.api.guard import GuardMiddleware, RateLimiter
from foglink.api.requests import BadRequest
from foglink.api.v2 import register_v2
from foglink.engine.contract import to_json
from foglink.engine.decode import DecodeError
from foglink.service import NotFound, Services, services_from_env
from foglink.watch.service import WatchNotFound, WatchRefused, WatchService
from foglink.watch.wiring import default_service as default_watch_service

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


def _client(request: Request) -> str | None:
    """The pseudonymous client id the guard put on the request, for per-client daily allowances."""
    state = request.scope.get("state") or {}
    client = state.get("client")
    return client if isinstance(client, str) else None


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError as e:
        raise BadRequest("Body must be JSON") from e
    if not isinstance(body, dict):
        raise BadRequest("Body must be a JSON object")
    return body


REFUSAL_STATUS = {"bad-lang": 400, "bad-trip": 400, "bad-address": 400, "trip-over": 400}


def create_app(
    services_factory: Callable[[], Services] = services_from_env,
    watch_factory: Callable[[], WatchService] = default_watch_service,
    v2_options: dict[str, Any] | None = None,
) -> FastAPI:
    docs = os.environ.get("FOGLINK_DOCS", "1") == "1"
    app = FastAPI(
        title="Fog Link API",
        version="1.2",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    services = lru_cache(maxsize=1)(services_factory)
    app.state.services = services  # the keep-warm handler builds the same services the routes use
    limiter = lru_cache(maxsize=1)(lambda: RateLimiter(services().store, services().clock))
    rate_limits_on = os.environ.get("FOGLINK_RATE_LIMITS", "1") == "1"
    app.add_middleware(
        GuardMiddleware,
        limiter=lambda: limiter() if rate_limits_on else None,
        preview_secret=os.environ.get("FOGLINK_PREVIEW_SECRET") or None,
    )
    # Added last, so it is outermost: even a 413 or 429 from the guard carries CORS headers the browser can read.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins(),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "X-Watch-Token"],
        max_age=600,
    )

    @app.middleware("http")
    async def slow_requests(request: Request, call_next: Any) -> Any:
        stages = timing.begin()
        started = time.perf_counter()
        response = await call_next(request)
        took = time.perf_counter() - started
        if took > timing.SLOW_SECONDS:
            log.info(
                json.dumps(
                    {
                        "slow": request.url.path,
                        "seconds": round(took, 2),
                        "sinceStart": round(started - timing.IMPORTED_AT, 1),
                        "stages": [[name, round(sec, 3)] for name, sec in stages],
                    }
                )
            )
        return response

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

    @app.exception_handler(WatchNotFound)
    async def watch_not_found(_: Request, e: WatchNotFound) -> JSONResponse:
        return _error(404, "not-found", "watch not found")

    @app.exception_handler(WatchRefused)
    async def watch_refused(_: Request, e: WatchRefused) -> JSONResponse:
        code = str(e)
        status = REFUSAL_STATUS.get(code, 429)  # every other refusal is a cap
        return _error(status, "bad-request" if status == 400 else "watch-limit", code)

    @app.exception_handler(SourceUnavailable)
    async def upstream(_: Request, e: SourceUnavailable) -> JSONResponse:
        return _error(502, "source-unavailable", str(e))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return _error(e.status_code, "not-found" if e.status_code == 404 else "http-error", str(e.detail)[:200])

    @app.exception_handler(Exception)
    async def unexpected(_: Request, e: Exception) -> JSONResponse:
        # GuardMiddleware logs it once, by type and path only, and stops the traceback reaching the server log.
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

    @app.get("/api/lookup")
    def lookup(
        mode: Annotated[Literal["train", "flight"], Query()],
        number: Annotated[str, Query(max_length=20)],
        day: Annotated[date, Query(alias="date")],
        from_: Annotated[str | None, Query(alias="from", max_length=5)] = None,
        to: Annotated[str | None, Query(max_length=5)] = None,
        lang: LangQuery = "en",
    ) -> JSONResponse:
        s = services()
        when = req.plan_date(day, req.today_ist(s.clock()))
        board = req.code(from_, "from") if from_ else None
        alight = req.code(to, "to") if to else None
        return _ok(s.lookup(mode, req.number(number), when, board, alight, lang))

    @app.get("/api/examples")
    def examples(lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().examples(lang))

    @app.post("/api/trip/assess")
    async def assess(request: Request) -> JSONResponse:
        s = services()
        body = await _json_body(request)
        legs, transfer, lang = req.assess_request(body, s.clock())
        assumed = req.assumed_delays(body.get("assumeDelayMinutes"), legs)
        return _ok(s.assess(legs, transfer, lang, _client(request), assumed))

    @app.post("/api/ticket/parse")
    async def ticket_parse(request: Request) -> JSONResponse:
        text, lang = req.ticket_request(await _json_body(request))
        return _ok(services().parse_ticket(text, lang, _client(request)))

    @app.post("/api/explain")
    async def explain(request: Request) -> JSONResponse:
        s = services()
        assessment, trip, lang = req.explain_request(await _json_body(request), s.clock())
        if trip is not None:
            computed = s.assess(trip[0], trip[1], lang, _client(request))
            return _ok(s.explain(computed, lang, _client(request), trusted=True))
        assert assessment is not None
        return _ok(s.explain(assessment, lang, _client(request), trusted=False))

    @app.get("/api/pulse")
    def pulse(airport: Annotated[str, Query(max_length=5)], lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().pulse(req.code(airport, "airport"), lang))

    @app.get("/api/rules")
    def rules(lang: LangQuery = "en") -> JSONResponse:
        return _ok(services().rules(lang))

    @app.post("/api/watch", status_code=202)
    async def watch_create(request: Request) -> JSONResponse:
        legs, transfer, lang, email = req.watch_request(await _json_body(request), services().clock())
        created = watch_factory().create(legs, transfer, lang, email, _client(request))
        return JSONResponse(to_json(created), status_code=202)

    @app.post("/api/watch/{watch_id}/confirm")
    async def watch_confirm(watch_id: str, request: Request) -> JSONResponse:
        body = await _json_body(request)
        req._only(body, {"token"})
        return _ok(watch_factory().confirm(req.watch_id(watch_id), req.watch_token(body.get("token"))))

    @app.get("/api/watch/{watch_id}")
    def watch_view(watch_id: str, request: Request) -> JSONResponse:
        token = req.watch_token(request.headers.get("x-watch-token"))
        return _ok(watch_factory().view(req.watch_id(watch_id), token))

    @app.delete("/api/watch/{watch_id}", status_code=204)
    def watch_stop(watch_id: str, request: Request) -> Response:
        token = req.watch_token(request.headers.get("x-watch-token"))
        watch_factory().stop(req.watch_id(watch_id), token)
        return Response(status_code=204)

    @app.get("/api/sources")
    def sources() -> JSONResponse:
        return _ok(services().sources())

    register_v2(app, services, **(v2_options or {}))
    return app
