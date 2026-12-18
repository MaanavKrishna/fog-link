"""Fog probability for an airport and a morning hour (00-11 IST): the shipped model where it passed its per-airport
check (data/out/fog_model.json `modelAirports`), and the 11-winter climatology everywhere else.

The model is issued at 18:00 IST the evening before, from the 168 hours of reports before that time (kept by the
weather job's report history). Before 18:00, or without enough history, the climatology figure is shown with the
reason. The held-out skill quoted with a model figure always carries the data pipeline's selection note: the
airports were chosen after seeing held-out results, so those numbers are optimistic.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from foglink.adapters.aviationweather import read_history
from foglink.engine.contract import Lang, SourceRef
from foglink.engine.fogfeatures import NoFeatures, Reports, build_features, vector
from foglink.engine.fogmodel import ModelFormatError, Scorer, read_scorer
from foglink.engine.timeutil import IST, to_ist_iso
from foglink.store.base import Store
from foglink.v2.model import FogModelAirport, FogModelCard, FogProbability, FogSkill

MODEL_KEY = "18:y550"
ISSUE_HOUR = 18
MORNING_HOURS = range(12)
FEATURE_CACHE_SECONDS = 6 * 3600
MODEL_SOURCE_ID = "foglink-fog-model"


@dataclass
class FogModel:
    raw: dict[str, Any]
    scorer: Scorer

    @classmethod
    def load(cls, raw: dict[str, Any] | None) -> FogModel | None:
        if not raw or MODEL_KEY not in (raw.get("models") or {}):
            return None
        try:
            scorer = read_scorer(raw["models"][MODEL_KEY], len(raw["features"]))
        except (ModelFormatError, KeyError, TypeError):
            return None
        return cls(raw, scorer)

    @property
    def version(self) -> str:
        return str(self.raw.get("version", ""))

    @property
    def model_airports(self) -> set[str]:
        return set(self.raw.get("modelAirports") or [])

    def status(self, icao: str) -> dict[str, Any]:
        found: dict[str, Any] = (self.raw.get("airportStatus") or {}).get(icao) or {}
        return found

    def climatology(self, icao: str, hour: int) -> float | None:
        table = ((self.raw.get("climatology") or {}).get("byAirport") or {}).get(icao) or {}
        for row in table.get("byHour") or []:
            if row.get("hour") == hour and isinstance(row.get("p550"), int | float):
                return float(row["p550"])
        return None

    @property
    def selection_note(self) -> str:
        return str((self.raw.get("gate") or {}).get("selectionNote", ""))

    def source(self) -> SourceRef:
        return SourceRef(
            MODEL_SOURCE_ID,
            f"Fog model {self.version} (our own, trained on Iowa Environmental Mesonet airport reports)",
            "https://mesonet.agron.iastate.edu/request/download.phtml",
            "forecast",
        )

    def climatology_source(self) -> SourceRef:
        winters = sorted(
            {
                w
                for a in ((self.raw.get("climatology") or {}).get("byAirport") or {}).values()
                for w in a.get("winters", [])
            }
        )
        span = f"{winters[0]} to {winters[-1]}" if winters else ""
        return SourceRef(
            "iem-climatology-11w",
            "Fog history: Iowa Environmental Mesonet airport reports, 1 Nov to 28 Feb",
            "https://mesonet.agron.iastate.edu/request/download.phtml",
            "history",
            asOf=f"Winters {span}" if span else None,
        )


def mornings_in_ten(p: float, lang: Lang) -> str:
    n = round(p * 10)
    if p > 0 and n == 0:
        return "fewer than 1 morning in 10" if lang == "en" else "10 में से 1 से कम सुबह"
    return f"about {n} mornings in 10" if lang == "en" else f"10 में से लगभग {n} सुबह"


def _text(p: float, method: str, hour: int, lang: Lang) -> str:
    odds = mornings_in_ten(p, lang)
    when = f"{hour:02d}:00"
    if lang == "hi":
        base = f"{when} बजे के घंटे में 550 मीटर से कम दृश्यता: {odds}"
        return base + (" (मॉडल पूर्वानुमान, गारंटी नहीं)" if method == "model" else " (पिछली सर्दियों का इतिहास)")
    base = f"Visibility below 550 m in the {when} hour: {odds}"
    return base + (" (model forecast, not a guarantee)" if method == "model" else " (past winters' history)")


def probability(
    model: FogModel | None,
    store: Store,
    icao: str,
    when: datetime,
    now: datetime,
    lang: Lang,
) -> FogProbability | None:
    """The fog probability for the IST hour containing `when`, or None outside 00-11 or without any figure."""
    local = when.astimezone(IST)
    hour = local.hour
    if model is None or hour not in MORNING_HOURS:
        return None
    target: date = local.date()
    issue = (
        datetime(target.year, target.month, target.day, tzinfo=IST) - timedelta(days=1) + timedelta(hours=ISSUE_HOUR)
    )
    hour_start = to_ist_iso(datetime(target.year, target.month, target.day, hour, tzinfo=IST))
    reason = model.status(icao).get("reason", "no per-airport check for this airport")

    if icao in model.model_airports:
        if now < issue:
            reason = "the model is issued at 18:00 IST the evening before"
        else:
            p, why = _model_value(model, store, icao, target, hour)
            if p is not None:
                held = model.status(icao).get("heldOut") or {}
                skill = None
                if held:
                    ci = held.get("bssVsClimatologyCi95") or [None, None]
                    skill = FogSkill(
                        bssVsClimatology=float(held.get("bssVsClimatology", 0.0)),
                        ci95=[float(ci[0]), float(ci[1])] if None not in ci else [],
                        testWinter=str(model.raw.get("testWinter", "")),
                        note=model.selection_note,
                    )
                return FogProbability(
                    hour=hour_start,
                    probability=round(p, 4),
                    method="model",
                    label="forecast",
                    issuedAt=to_ist_iso(issue),
                    modelVersion=model.version,
                    reason="model airport",
                    text=_text(p, "model", hour, lang),
                    source=model.source(),
                    skill=skill,
                )
            reason = why
    clim = model.climatology(icao, hour)
    if clim is None:
        return None
    return FogProbability(
        hour=hour_start,
        probability=round(clim, 4),
        method="climatology",
        label="history",
        issuedAt=None,
        modelVersion=None,
        reason=reason,
        text=_text(clim, "climatology", hour, lang),
        source=model.climatology_source(),
    )


_REASONS = {
    "short_history": "not enough report history yet (needs 7 days)",
    "no_recent_report": "no airport report in the 2 hours before 18:00",
    "outside_season": "outside the fog season the model covers (Nov to Feb)",
}


def _model_value(model: FogModel, store: Store, icao: str, target: date, hour: int) -> tuple[float | None, str]:
    key = f"{icao}:{target.isoformat()}"
    cached = store.get("fogprob", key)
    if cached is None:
        history = read_history(store, icao)
        try:
            feats = build_features(Reports.from_raw(history.reports), target, ISSUE_HOUR)
        except NoFeatures as e:
            cached = {"error": _REASONS.get(e.reason, e.reason)}
        else:
            probs = {}
            for h, f in feats.items():
                x = vector(f, model.raw["baseFeatures"], model.raw["airports"], icao)
                probs[str(h)] = model.scorer.probability(x)
            cached = {"p": probs}
        store.put("fogprob", key, cached, FEATURE_CACHE_SECONDS)
    if "error" in cached:
        return None, str(cached["error"])
    value = cached["p"].get(str(hour))
    return (float(value), "") if value is not None else (None, "no forecast for this hour")


def card(model: FogModel | None) -> FogModelCard | None:
    if model is None:
        return None
    raw = model.raw
    overall = (((raw.get("heldOutMetrics") or {}).get(MODEL_KEY) or {}).get("test") or {}).get("overall") or {}
    airports = []
    for icao, st in sorted((raw.get("airportStatus") or {}).items()):
        held = st.get("heldOut") or {}
        airports.append(
            FogModelAirport(
                icao=icao,
                method=st.get("method", "climatology"),
                reason=str(st.get("reason", "")),
                bssVsClimatology=_finite(held.get("bssVsClimatology")),
                ci95=[x for x in (held.get("bssVsClimatologyCi95") or []) if _finite(x) is not None] or None,
                testFogRows=held.get("testFogRows"),
            )
        )
    return FogModelCard(
        version=model.version,
        predicts=str(raw.get("predicts", "")),
        notFor=[str(x) for x in raw.get("notFor") or []],
        issuedAtIST="18:00",
        hoursIST="00-11",
        modelAirports=sorted(model.model_airports),
        trainingWinters=[str(x) for x in raw.get("trainingWinters") or []],
        testWinter=str(raw.get("testWinter", "")),
        heldOut={k: float(v) for k, v in overall.items() if isinstance(v, int | float) and math.isfinite(v)},
        selectionNote=model.selection_note,
        gatePassed=bool((raw.get("gate") or {}).get("configurationPassed")),
        airports=airports,
        sources=[model.source(), model.climatology_source()],
    )


def _finite(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and math.isfinite(value) else None


def loader(get_raw: Callable[[], dict[str, Any] | None]) -> Callable[[], FogModel | None]:
    cache: dict[str, FogModel | None] = {}

    def get() -> FogModel | None:
        if "m" not in cache:
            cache["m"] = FogModel.load(get_raw())
        return cache["m"]

    return get
