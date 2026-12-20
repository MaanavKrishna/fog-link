"""/api/v2 routes: whole-trip assessment, station board, search, alternatives and the receiver share."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
from functools import lru_cache
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response

from foglink.adapters.aws_media import (
    MAX_AUDIO_BYTES,
    MAX_UPLOAD_BYTES,
    MEDIA_LIMITS,
    TEXTRACT_SOURCE,
    TRANSCRIBE_SOURCE,
    Media,
    MediaError,
)
from foglink.adapters.http import Budget, BudgetExhausted
from foglink.adapters.railradar_v2 import RailRadarData
from foglink.api import requests as req
from foglink.api.requests import BadRequest
from foglink.data import DataSet, dataset_from_env
from foglink.engine.contract import Lang, Leg, LegStatus, to_json
from foglink.engine.lookup import lookup_flight
from foglink.engine.timeutil import IST, parse_iso
from foglink.service import NotFound, Services
from foglink.v2 import chat as chat_mod
from foglink.v2 import fogprob, search, textread, track
from foglink.v2 import service as v2
from foglink.v2.assess import Deps
from foglink.v2.model import VoiceJob
from foglink.v2.nightwatch import NightWatch, WatchError, WatchNotFound, vapid_public_key
from foglink.v2.parse import parse_text
from foglink.watch.crypto import normalise_address

LangQuery = Annotated[Lang, Query()]


def rail_for(services: Services) -> RailRadarData:
    """One RailRadarData per Services, sharing its HTTP client, store and key."""
    cached = getattr(services, "_rail_v2", None)
    if cached is None:
        trains = services.trains
        cached = RailRadarData(trains._client, services.store, trains._key)
        object.__setattr__(services, "_rail_v2", cached)
    return cached


def data_index(data: DataSet) -> search.StationIndex:
    """One index per DataSet (kept on it), shared by the keyless path and the services path."""
    found = data.__dict__.get("_search_index")
    if found is None:
        found = search.StationIndex(data.stations, data.station_aliases)
        data.__dict__["_search_index"] = found
    return found


def station_index(services: Services) -> search.StationIndex:
    """Built once per station list from stations.json and the code aliases; station search never calls RailRadar."""
    return data_index(services.data)


def model_for(services: Services) -> fogprob.FogModel | None:
    """The shipped fog model, read once per Services (None when data/out/fog_model.json is absent)."""
    if not hasattr(services, "_fog_model"):
        object.__setattr__(services, "_fog_model", fogprob.FogModel.load(services.data.fog_model))
    found: fogprob.FogModel | None = services._fog_model  # type: ignore[attr-defined]
    return found


API_SECONDS = 12.0  # stop starting outside reads after this; with one call up to 11 s the answer stays under 25 s


def deps_for(services: Services, client: str | None, seconds: float | None = None) -> Deps:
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
        fog_model=lambda: model_for(services),
        deadline=time.monotonic() + seconds if seconds is not None else None,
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


class MediaLimit(Exception):
    """A daily or monthly cap on a paid media service is reached."""


def media_from_env() -> Media:
    from foglink.data import BACKEND_DIR

    bucket = os.environ.get("FOGLINK_MEDIA_BUCKET") or None
    return Media(bucket=bucket, local_dir=None if bucket else BACKEND_DIR / ".local")


async def _bytes(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_UPLOAD_BYTES):
        raise MediaError("file must be at most 4 MB")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_UPLOAD_BYTES:
            raise MediaError("file must be at most 4 MB")
        chunks.append(chunk)
    return b"".join(chunks)


def _default_nightwatch() -> NightWatch:
    from foglink.v2.nightwatch import from_env

    return from_env()


def register_v2(
    app: FastAPI,
    services: Callable[[], Services],
    media_factory: Callable[[], Media] = media_from_env,
    nightwatch_factory: Callable[[], NightWatch] = _default_nightwatch,
    reader_factory: Callable[[], textread.Reader | None] = textread.reader_from_env,
    chat_factory: Callable[[], list[chat_mod.ChatModel]] = chat_mod.chat_models_from_env,
    vapid_key: Callable[[], str | None] = vapid_public_key,
) -> None:
    media = lru_cache(maxsize=1)(media_factory)

    def search_index() -> search.StationIndex:
        # Station search needs only the data, not the keys from SSM: a cold container answers without them.
        cache = getattr(services, "cache_info", None)
        if cache is not None and cache().currsize == 0:
            return data_index(dataset_from_env())
        return station_index(services())

    def spend(service: str, request: Request) -> None:
        monthly, daily, per_client = MEDIA_LIMITS[service]
        try:
            Budget(services().store, f"media-{service}", monthly, daily, per_client).spend(1, _client(request))
        except BudgetExhausted as e:
            raise MediaLimit(str(e)) from e

    @app.exception_handler(MediaLimit)
    async def media_limit(_: Request, e: MediaLimit) -> JSONResponse:
        return JSONResponse(
            {"error": "media-limit", "detail": "daily limit reached; try again tomorrow"}, status_code=429
        )

    nightwatch = lru_cache(maxsize=1)(nightwatch_factory)
    text_reader = lru_cache(maxsize=1)(reader_factory)
    chat_models = lru_cache(maxsize=1)(chat_factory)

    @app.exception_handler(WatchError)
    async def watch_error(_: Request, e: WatchError) -> JSONResponse:
        status = 429 if "limit" in str(e) else 400
        return JSONResponse({"error": "watch", "detail": str(e)[:200]}, status_code=status)

    @app.exception_handler(WatchNotFound)
    async def watch_missing(_: Request, e: WatchNotFound) -> JSONResponse:
        return JSONResponse({"error": "not-found", "detail": "watch not found"}, status_code=404)

    @app.get("/api/v2/model")
    def model_card(lang: LangQuery = "en") -> JSONResponse:
        s = services()
        found = fogprob.card(model_for(s), s.store, s.clock(), lang)
        if found is None:
            raise NotFound("no fog model is shipped; fog odds come from climatology")
        return JSONResponse(to_json(found))

    @app.get("/api/v2/track-record/fog")
    def fog_track_record(
        airport: Annotated[str | None, Query(max_length=4)] = None, lang: LangQuery = "en"
    ) -> JSONResponse:
        icao = airport.strip().upper() if airport else None
        found = fogprob.fog_track_record(services().data.track_record_fog, icao, lang)
        if found is None:
            raise NotFound("no fog track record for that airport" if icao else "no fog track record is shipped")
        return JSONResponse(found)

    @app.get("/api/v2/track-record")
    def track_record(lang: LangQuery = "en") -> JSONResponse:
        s = services()
        # Reading every logged estimate is many store reads: the summary is kept for 5 minutes.
        cached = s.store.get("track-summary", lang)
        if cached is None:
            cached = to_json(track.summary(s.store, s.clock(), lang))
            s.store.put("track-summary", lang, cached, 300)
        return JSONResponse(cached)

    @app.get("/api/v2/push/key")
    def push_key() -> JSONResponse:
        return JSONResponse({"vapidPublicKey": vapid_key()})

    @app.post("/api/v2/watch", status_code=201)
    async def watch_create(request: Request) -> JSONResponse:
        s = services()
        body = await _body(request)
        if set(body) - {"journey", "push", "email", "thresholdMinutes"}:
            raise BadRequest("Body must be { journey, push?, email?, thresholdMinutes? }")
        journey = v2.journey_from_body(
            {"journey": body.get("journey")}, s.clock().astimezone(IST).date(), s.data.station_aliases
        )
        push = body.get("push")
        if push is not None and not isinstance(push, dict):
            raise BadRequest("push must be an object")
        email = body.get("email")
        if email is not None:
            if not isinstance(email, str):
                raise BadRequest("email must be a string")
            try:
                email = normalise_address(email)
            except ValueError as e:
                raise BadRequest("email: expected an address") from e
        threshold = body.get("thresholdMinutes", 20)
        if not isinstance(threshold, int) or isinstance(threshold, bool):
            raise BadRequest("thresholdMinutes must be a whole number")
        code = v2.create_share(s.store, journey)
        created = nightwatch().create(journey, push, email, threshold, code, _client(request))
        return JSONResponse(to_json(created), status_code=201)

    @app.post("/api/v2/watch/{watch_id}/confirm")
    async def watch_confirm(watch_id: str, request: Request) -> JSONResponse:
        body = await _body(request)
        if set(body) != {"token"} or not isinstance(body["token"], str):
            raise BadRequest("Body must be { token }")
        return JSONResponse(to_json(nightwatch().confirm_email(watch_id, body["token"])))

    @app.get("/api/v2/watch/{watch_id}")
    def watch_view(watch_id: str, request: Request) -> JSONResponse:
        token = request.headers.get("x-watch-token", "")
        return JSONResponse(to_json(nightwatch().view(watch_id, token)))

    @app.delete("/api/v2/watch/{watch_id}", status_code=204)
    def watch_stop(watch_id: str, request: Request) -> Response:
        nightwatch().stop(watch_id, request.headers.get("x-watch-token", ""))
        return Response(status_code=204)

    @app.exception_handler(MediaError)
    async def media_error(_: Request, e: MediaError) -> JSONResponse:
        status = 413 if "4 MB" in str(e) else 503 if "not installed" in str(e) else 400
        return JSONResponse({"error": "media", "detail": str(e)[:200]}, status_code=status)

    def _parsed(text: str, lang: Lang, kind: str, client: str | None = None) -> Any:
        s = services()
        today = s.clock().astimezone(IST).date()
        model = textread.read_with_model(
            text,
            today,
            s.data.stations,
            s.data.airports,
            text_reader(),
            textread.token_budget(s.store),
            client,
            lang,
            s.data.station_aliases,
        )
        result = parse_text(
            text,
            s.clock().astimezone(IST).date(),
            s.data.stations,
            s.data.airports,
            lang,
            kind,  # type: ignore[arg-type]
            s.data.station_aliases,
        )
        timetable = s.data.trains
        flight_source = s.data.source("dgca-schedule")

        def known_flight(number: str, day: str) -> bool:
            found = lookup_flight(s.data.schedule, number, date.fromisoformat(day), flight_source, lang)
            return bool(found.legs)

        result = textread.choose(model, result, lambda n: n in timetable, known_flight, lang)
        result = textread.fill_names(result, s.data.stations, s.data.airports)
        if model is not None and result is model:
            result.input = kind  # type: ignore[assignment]
        result = v2.fit_to_schedule(result, rail_for(s), s.data.stations, lang)
        if kind in ("image", "pdf"):
            result.sources = [TEXTRACT_SOURCE]
        elif kind == "voice":
            result.sources = [TRANSCRIBE_SOURCE]
        return result

    @app.post("/api/v2/chat")
    async def chat(request: Request) -> JSONResponse:
        """Talk about the trip: the model talks and chooses tools; code produces every fact (v2/chat.py)."""
        s = services()
        body = await _body(request)
        if set(body) - {"journey", "tripIndex", "lang", "messages", "prefs", "offer"}:
            raise BadRequest("Body must be { journey, messages, lang?, tripIndex?, prefs?, offer? }")
        offer = body.get("offer")
        if offer is not None and not (
            (isinstance(offer, list) and len(offer) <= 4)
            or (isinstance(offer, dict) and offer.get("kind") == "question")
        ):
            raise BadRequest("offer must be what a previous reply returned")
        lang = body.get("lang", "en")
        if lang not in ("en", "hi"):
            raise BadRequest("lang must be en or hi")
        messages = body.get("messages")
        if not isinstance(messages, list) or not messages or len(messages) > chat_mod.CHAT_MAX_TURNS:
            raise BadRequest(f"messages must be a list of 1 to {chat_mod.CHAT_MAX_TURNS} turns")
        for m in messages:
            if (
                not isinstance(m, dict)
                or m.get("role") not in ("user", "assistant")
                or not isinstance(m.get("text"), str)
            ):
                raise BadRequest("each message is { role: user|assistant, text }")
            if len(m["text"]) > chat_mod.CHAT_MAX_CHARS:
                raise BadRequest(f"each message is at most {chat_mod.CHAT_MAX_CHARS} characters")
        today = s.clock().astimezone(IST).date()
        journey = v2.journey_from_body({"journey": body.get("journey")}, today, s.data.station_aliases)
        journey.lang = lang
        trip_index = body.get("tripIndex")
        from foglink.v2 import trips as trips_mod

        split = trips_mod.split_trips(journey.legs)
        if trip_index is not None and (
            not isinstance(trip_index, int) or isinstance(trip_index, bool) or not 0 <= trip_index < len(split)
        ):
            raise BadRequest("tripIndex must name one of the journey's trips (0-based)")
        # Any leg of the journey is on topic: a question naming a leg of another trip is answered on that trip.
        last = next((str(m["text"]) for m in reversed(messages) if m.get("role") == "user"), "")
        flat = last.upper().replace(" ", "").replace("-", "")
        named = next(
            (x for x in journey.legs if getattr(x, "number", "") and getattr(x, "number", "").replace(" ", "") in flat),
            None,
        )
        if named is None:
            named = chat_mod.leg_for_place(last, journey.legs, s.data)  # "fog at Amritsar on the 17th"
        if named is not None:
            trip_index = next((i for i, trip in enumerate(split) if any(x.id == named.id for x in trip)), trip_index)
        deps = deps_for(s, _client(request), API_SECONDS)
        all_trips = v2.run_assessment(journey, deps).trips if len(split) > 1 else None  # every trip's verdict
        if trip_index is not None and len(split) > 1:
            journey = replace(journey, legs=split[trip_index])
        assessment = v2.run_assessment(journey, deps)
        answer = chat_mod.chat(
            journey,
            assessment,
            deps,
            lang,
            messages,
            chat_models(),
            chat_mod.chat_budget(s.store),
            _client(request),
            offer,
            all_trips,
        )
        return JSONResponse(to_json(answer))

    @app.post("/api/v2/parse")
    async def parse(request: Request) -> JSONResponse:
        body = await _body(request)
        if set(body) - {"text", "lang"} or not isinstance(body.get("text"), str):
            raise BadRequest("Body must be { text, lang? }")
        lang = body.get("lang", "en")
        if lang not in ("en", "hi"):
            raise BadRequest("lang must be en or hi")
        text = str(body["text"])
        if len(text) > 5000:
            raise BadRequest("text must be at most 5000 characters")
        return JSONResponse(to_json(_parsed(text, lang, "text", _client(request))))

    @app.post("/api/v2/parse/upload")
    async def parse_upload(request: Request, lang: LangQuery = "en") -> JSONResponse:
        body = await _bytes(request)
        spend("textract", request)
        text, kind = media().read_document(body, request.headers.get("content-type", ""))
        del body  # the file is not kept
        return JSONResponse(to_json(_parsed(text, lang, kind, _client(request))))

    @app.post("/api/v2/parse/voice", status_code=202)
    async def parse_voice(request: Request) -> JSONResponse:
        body = await _bytes(request)
        if len(body) > MAX_AUDIO_BYTES:
            raise MediaError("audio must be a short clip: at most 512 KB (about 30 seconds)")
        spend("transcribe", request)
        job = media().start_voice(body, request.headers.get("content-type", ""))
        return JSONResponse(to_json(VoiceJob(job, "pending")), status_code=202)

    @app.get("/api/v2/parse/voice/{job}")
    def parse_voice_result(job: str, request: Request, lang: Annotated[Lang | None, Query()] = None) -> JSONResponse:
        status, text, language = media().voice_result(job)
        if status == "pending":
            return JSONResponse(to_json(VoiceJob(job, "pending")))
        if status == "failed" or text is None:
            return JSONResponse(to_json(VoiceJob(job, "failed", error="could not transcribe the clip")))
        # The asked language decides the notes; without ?lang, the language Transcribe identified.
        heard: Lang = "hi" if (language or "").startswith("hi") else "en"
        return JSONResponse(
            to_json(VoiceJob(job, "done", result=_parsed(text, lang or heard, "voice", _client(request))))
        )

    @app.get("/api/v2/speak/{key}")
    def speak(key: str, request: Request, lang: LangQuery = "en") -> Response:
        if not key.isalnum() or len(key) > 64:
            raise NotFound("not found")
        texts = services().store.get("speak-text", key)
        if texts is None:
            raise NotFound("summary not found; assess the trip again")
        audio = media().speak(str(texts[lang]), lang, on_miss=lambda: spend("polly", request))
        return Response(audio, media_type="audio/mpeg", headers={"cache-control": "private, max-age=3600"})

    @app.post("/api/v2/assess")
    async def assess(request: Request) -> JSONResponse:
        s = services()
        journey = v2.journey_from_body(await _body(request), s.clock().astimezone(IST).date(), s.data.station_aliases)
        return JSONResponse(to_json(v2.run_assessment(journey, deps_for(s, _client(request), API_SECONDS))))

    @app.get("/api/v2/stations/{code}/board")
    def board(code: str, request: Request, hours: int = 4, lang: LangQuery = "en") -> JSONResponse:
        s = services()
        return JSONResponse(
            to_json(v2.station_board(rail_for(s), code, hours, lang, _client(request), s.data.stations))
        )

    @app.get("/api/v2/search/stations")
    def search_stations(
        request: Request, q: Annotated[str, Query(max_length=60)], lang: LangQuery = "en"
    ) -> JSONResponse:
        return JSONResponse(to_json(search_index().search(q, lang)))

    @app.get("/api/v2/search/trains")
    def search_trains(request: Request, q: Annotated[str, Query(max_length=60)]) -> JSONResponse:
        s = services()
        return JSONResponse(to_json(search.search_trains(rail_for(s), s.store, q, _client(request))))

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
        journey = v2.journey_from_body(await _body(request), s.clock().astimezone(IST).date(), s.data.station_aliases)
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
        a = v2.run_assessment(journey, deps_for(s, _client(request), API_SECONDS))
        return JSONResponse(to_json(v2.receiver_view(code, a, travel, lang)))
