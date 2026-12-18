"""Wires data files, adapters and the pure engine together. The API layer calls only this."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

from foglink import timing
from foglink.adapters.adsbfi import MIN_BASELINE_DAYS, AdsbFi
from foglink.adapters.aerodatabox import AeroDataBox
from foglink.adapters.aviationweather import AviationWeather, RawWeather
from foglink.adapters.explain import Explanation, explain
from foglink.adapters.http import Budget, SourceUnavailable, make_client
from foglink.adapters.llm import TextModel, text_model_from_env
from foglink.adapters.railradar import DAILY_LIMIT as RR_DAILY
from foglink.adapters.railradar import MONTHLY_LIMIT as RR_MONTHLY
from foglink.adapters.railradar import RailRadar
from foglink.adapters.railradar_v2 import PER_CLIENT_DAILY_V2 as RR_PER_CLIENT
from foglink.adapters.ticket import TicketParse, parse_ticket_with_model
from foglink.data import DataSet, dataset_from_env
from foglink.engine.alternatives import Need, flight_alternatives, train_alternatives
from foglink.engine.assess import TripInputs, assess_trip, end_fog, resolve_place
from foglink.engine.contract import (
    Airport,
    AirportFog,
    FogClimatology,
    FogExposure,
    Lang,
    Leg,
    LegStatus,
    LookupResult,
    Mode,
    PlanOption,
    Pulse,
    Rule,
    ScheduledFlight,
    SourceRef,
    TrainOption,
    TripAssessment,
)
from foglink.engine.examples import ExampleTrip, build_examples
from foglink.engine.exposure import leg_exposure
from foglink.engine.lookup import lookup_flight, lookup_train
from foglink.engine.planner import plan_flights
from foglink.engine.pulse import build_pulse
from foglink.engine.rules import localise_rule
from foglink.engine.text import t
from foglink.engine.timeutil import IST, parse_iso, to_ist_iso, utc_now
from foglink.engine.weather import (
    Forecast,
    Observation,
    WeatherParseError,
    build_timeline,
    parse_metar,
    parse_taf,
)
from foglink.secrets import load_keys
from foglink.store.base import Store
from foglink.store.factory import store_from_env
from foglink.watch.wiring import watch_available

DEFAULT_PULSE_AIRPORTS = "DEL"
AWC_SOURCE_ID = "noaa-awc"
MODEL_MONTHLY_CALLS = 2000
MODEL_DAILY_CALLS = 200
MODEL_PER_CLIENT_DAILY = 20
MAX_MODEL_OUTPUT_CHARS = 4000  # model output is plain text, cut to this length before any check
ADSBFI_SOURCE_ID = "adsbfi"
PULSE_WINDOW_MINUTES = 120
PLAN_SOURCE_IDS = ("dgca-schedule", "dgca-traffic")


def pulse_airports() -> list[str]:
    raw = os.environ.get("FOGLINK_PULSE_AIRPORTS", DEFAULT_PULSE_AIRPORTS)
    return [c.strip().upper() for c in raw.split(",") if c.strip()]


@dataclass(frozen=True)
class BudgetedTextModel:
    """A text model behind a daily and monthly call budget; over budget, the call fails and callers use templates."""

    model: TextModel
    budget: Budget

    client: str | None = None

    def complete(self, system: str, prompt: str) -> str:
        self.budget.spend(1, self.client)
        return self.model.complete(system, prompt)[:MAX_MODEL_OUTPUT_CHARS]


class NotFound(LookupError):
    """A requested airport, station or record does not exist. The message is safe to show."""


@dataclass
class Services:
    data: DataSet
    store: Store
    weather: AviationWeather
    trains: RailRadar
    flights: AeroDataBox
    aircraft: AdsbFi
    text_model: TextModel | None = None
    clock: Callable[[], datetime] = utc_now

    # ---------- reference data ----------

    def airport(self, code: str) -> Airport:
        key = code.upper()
        found = self.data.airports.get(key) or self.data.airport_by_icao(key)
        if found is None:
            raise NotFound(f"Unknown airport {code!r}")
        return found

    def climatology(self, icao: str) -> FogClimatology:
        clim = self.data.climatology.get(icao.upper())
        if clim is None:
            raise NotFound(f"No fog history for {icao!r}; available: {', '.join(sorted(self.data.climatology))}")
        return clim

    def rules(self, lang: Lang = "en") -> list[Rule]:
        return [localise_rule(r, lang) for r in self.data.rules]

    def sources(self) -> list[SourceRef]:
        """Credits for what this deployment can show: entries in sources.json for software or data it does not use
        (the optional text-model SDK, callsign standing data) are left out; the text-model SDK is credited only when
        a text model is configured."""
        unused = set(UNUSED_SOURCE_IDS)
        if self.text_model is not None:
            unused.discard("strands")
        return [s for s in self.data.sources if s.id not in unused]

    def health(self) -> dict[str, Any]:
        return {
            "ok": True,
            "store": self.store.name,
            "liveSources": {
                "aviationweather": True,
                "railradar": self.trains.configured,
                "aerodatabox": self.flights.configured,
                "adsbfi": True,
                "textModel": self.text_model is not None,
            },
            "dataFiles": self.data.origins(),
            "features": {"watch": watch_available()},
            # Totals only, never client ids: how much of each capped source is left (windows in UTC).
            "allowances": {
                "railradar": Budget(self.store, "railradar", RR_MONTHLY, RR_DAILY, RR_PER_CLIENT).usage(),
                "aerodatabox": self.flights.budget.usage(),
            },
        }

    # ---------- fog ----------

    def _awc_source(self, fetched_at: str) -> SourceRef:
        known = self.data.source(AWC_SOURCE_ID)
        label = known.label if known else "Weather observations: NOAA/NWS Aviation Weather Center"
        url = known.url if known else "https://aviationweather.gov"
        return SourceRef(AWC_SOURCE_ID, label, url, "live", asOf=fetched_at)

    def fog(self, airports: Sequence[Airport]) -> list[AirportFog]:
        if not airports:
            return []
        raw = self.weather.fetch([a.icao for a in airports])
        now = self.clock()
        return [self._airport_fog(a, raw, now) for a in airports]

    def _airport_fog(self, airport: Airport, raw: RawWeather, now: datetime) -> AirportFog:
        reference = parse_iso(raw.fetchedAt)
        obs_text, fc_text = raw.observations.get(airport.icao), raw.forecasts.get(airport.icao)
        obs: Observation | None = None
        fc: Forecast | None = None
        try:
            obs = parse_metar(obs_text, reference) if obs_text else None
        except WeatherParseError:
            obs = None
        try:
            fc = parse_taf(fc_text, reference) if fc_text else None
        except WeatherParseError:
            fc = None
        timeline = build_timeline(obs, fc, now)
        # The headline value is the timeline's current hour: a recent report, else the forecast for this hour.
        # With neither, visibilityM is null and band is "clear" only as a placeholder (see contracts/types.ts).
        current = timeline[0] if timeline and parse_iso(timeline[0].time) <= now else None
        source = self._awc_source(raw.fetchedAt)
        return AirportFog(
            airport=airport,
            observedAt=to_ist_iso(obs.time) if obs else None,
            visibilityM=current.visibilityM if current else None,
            band=current.band if current else "clear",
            runwayVisualRange=obs.runwayVisualRange if obs and current and current.freshness == "live" else [],
            rawObservation=obs_text,
            rawForecast=fc_text,
            timeline=timeline,
            source=replace(source, freshness=current.freshness) if current else replace(source, freshness="history"),
        )

    def fog_by_iata(self, iatas: Sequence[str]) -> dict[str, AirportFog]:
        try:
            return {f.airport.iata: f for f in self.fog([self.airport(i) for i in sorted(set(iatas))])}
        except SourceUnavailable:
            return {}  # history still scores the trip; the response then carries no forecast

    # ---------- planner ----------

    def _flight_exposure(
        self, fog: dict[str, AirportFog], lang: Lang
    ) -> Callable[[ScheduledFlight, datetime, datetime], FogExposure]:
        airports, stations, clim = self.data.airports, self.data.stations, self.data.climatology

        def exposure(f: ScheduledFlight, dep: datetime, arr: datetime) -> FogExposure:
            o = resolve_place(f.origin, airports, stations, lang)
            d = resolve_place(f.destination, airports, stations, lang)
            return leg_exposure("flight", dep, arr, end_fog(o, dep, fog, clim), end_fog(d, arr, fog, clim), lang)

        return exposure

    def plan(self, origin: str, destination: str, day: date, lang: Lang = "en") -> list[PlanOption]:
        o, d = self.airport(origin), self.airport(destination)
        fog = self.fog_by_iata([o.iata, d.iata])
        exposure = self._flight_exposure(fog, lang)
        return plan_flights(self.data.schedule, o.iata, d.iata, day, exposure, self.data.on_time, lang)

    def lookup(
        self, mode: Mode, number: str, day: date, board: str | None, alight: str | None, lang: Lang = "en"
    ) -> LookupResult:
        if mode == "flight":
            return lookup_flight(self.data.schedule, number, day, self.data.source("dgca-schedule"), lang)
        return lookup_train(self.data.trains, number, day, board, alight, lang)

    def examples(self, lang: Lang = "en") -> list[ExampleTrip]:
        """Example trips for tomorrow (IST), so the demo always shows a night-before view."""
        tomorrow = self.clock().astimezone(IST).date() + timedelta(days=1)
        return build_examples(self.data.schedule, tomorrow, lang)

    # ---------- text ----------

    def _model_for(self, client: str | None) -> TextModel | None:
        if isinstance(self.text_model, BudgetedTextModel):
            return replace(self.text_model, client=client)
        return self.text_model

    def parse_ticket(self, text: str, lang: Lang = "en", client: str | None = None) -> TicketParse:
        today = self.clock().astimezone(IST).date()
        return parse_ticket_with_model(text, today, self._model_for(client), lang)

    def explain(
        self, assessment: TripAssessment, lang: Lang, client: str | None = None, trusted: bool = False
    ) -> Explanation:
        """An assessment sent by a client is explained from the template only: its text is the client's, so it is
        never handed to the text model. The model may rephrase only an assessment this server just computed."""
        return explain(assessment, lang, self._model_for(client) if trusted else None)

    # ---------- pulse ----------

    def pulse(self, code: str, lang: Lang = "en") -> Pulse:
        airport = self.airport(code)
        if airport.iata not in pulse_airports():
            # Only tracked airports are polled, so a caller cannot make the app poll adsb.fi for every airport.
            raise NotFound(f"The airport pulse is tracked for {', '.join(pulse_airports())} only")
        now = self.clock()
        try:
            snapshots = self.aircraft.poll(airport, now)
        except SourceUnavailable:
            snapshots = self.aircraft.history(airport)  # show what we have, marked stale by build_pulse
        known = self.data.source(ADSBFI_SOURCE_ID)
        source = SourceRef(
            ADSBFI_SOURCE_ID,
            known.label if known else "Aircraft positions: adsb.fi (https://adsb.fi)",
            known.url if known else "https://adsb.fi",
            "live",
            asOf=to_ist_iso(max(s.at for s in snapshots)) if snapshots else None,
        )
        pulse = build_pulse(airport.iata, snapshots, now, PULSE_WINDOW_MINUTES, source, lang)
        baseline = self.aircraft.baseline(airport, now)
        note = None if baseline else t(lang, "pulse.no_baseline", days=MIN_BASELINE_DAYS)
        return replace(pulse, source=replace(source, freshness=pulse.freshness), baseline=baseline, baselineNote=note)

    # ---------- trip ----------

    def status(self, leg: Leg, now: datetime, lang: Lang = "en", client: str | None = None) -> LegStatus:
        if leg.mode == "train":
            return self.trains.status(leg, now, lang, client)
        origin = self.data.airports.get(leg.from_.upper())
        return self.flights.status(leg, origin.icao if origin else None, now, lang, client)

    def assess(
        self,
        legs: Sequence[Leg],
        transfer_minutes: int | None,
        lang: Lang = "en",
        client: str | None = None,
        assumed_delays: Mapping[str, int] | None = None,
    ) -> TripAssessment:
        now = self.clock()
        places = [
            resolve_place(code, self.data.airports, self.data.stations) for leg in legs for code in (leg.from_, leg.to)
        ]
        fog = self.fog_by_iata([p.airport.iata for p in places if p.airport is not None])
        statuses = {leg.id: self.status(leg, now, lang, client) for leg in legs}
        exposure = self._flight_exposure(fog, lang)

        def flights_for(need: Need) -> list[PlanOption]:
            return flight_alternatives(self.data.schedule, need, exposure, self.data.on_time, lang)

        def trains_for(need: Need) -> list[TrainOption]:
            def train_exposure(leg: Leg) -> FogExposure:
                dep, arr = parse_iso(leg.scheduledDep), parse_iso(leg.scheduledArr)
                o = resolve_place(leg.from_, self.data.airports, self.data.stations, lang)
                d = resolve_place(leg.to, self.data.airports, self.data.stations, lang)
                clim = self.data.climatology
                return leg_exposure("train", dep, arr, end_fog(o, dep, fog, clim), end_fog(d, arr, fog, clim), lang)

            return train_alternatives(self.data.trains, need, train_exposure, lang)

        return assess_trip(
            TripInputs(
                legs=legs,
                statuses=statuses,
                airports=self.data.airports,
                stations=self.data.stations,
                climatology=self.data.climatology,
                fog=fog,
                rules=self.data.rules,
                flight_alternatives_for=flights_for,
                train_alternatives_for=trains_for,
                transfer_minutes=transfer_minutes,
                now=now,
                lang=lang,
                assumed_delays=assumed_delays or {},
                alternative_sources=[s for s in (self.data.source(i) for i in PLAN_SOURCE_IDS) if s is not None],
            )
        )


UNUSED_SOURCE_IDS = ("strands", "vrs-standing-data")


def services_from_env() -> Services:
    store = store_from_env()
    client = make_client()
    with timing.stage("keys"):
        keys = load_keys()
    return Services(
        data=dataset_from_env(),
        store=store,
        weather=AviationWeather(client, store),
        trains=RailRadar(client, store, keys["RAILRADAR_API_KEY"]),
        flights=AeroDataBox(client, store, keys["AERODATABOX_RAPIDAPI_KEY"]),
        aircraft=AdsbFi(client, store),
        text_model=_budgeted(text_model_from_env(), store),
    )


def _budgeted(model: TextModel | None, store: Store) -> TextModel | None:
    if model is None:
        return None
    return BudgetedTextModel(
        model, Budget(store, "text-model", MODEL_MONTHLY_CALLS, MODEL_DAILY_CALLS, MODEL_PER_CLIENT_DAILY)
    )
