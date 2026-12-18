"""Fog probability for an airport and a morning hour (00-11 IST): the shipped model where it passed its per-airport
check (data/out/fog_model.json `modelAirports`), and the 11-winter climatology everywhere else.

The model is issued at 18:00 IST the evening before, from the 168 hours of reports before that time (kept by the
weather job's report history). Before 18:00, or without enough history, the climatology figure is shown with the
reason. The held-out skill quoted with a model figure always carries the data pipeline's selection note: the
airports were chosen after seeing held-out results, so those numbers are optimistic.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

from foglink.adapters.aviationweather import history_status, read_history
from foglink.engine.contract import Lang, SourceRef
from foglink.engine.fogfeatures import NoFeatures, Reports, build_features, vector
from foglink.engine.fogmodel import ModelFormatError, Scorer, read_scorer
from foglink.engine.timeutil import IST, to_ist_iso
from foglink.store.base import Store
from foglink.v2.model import FogBlend, FogHistoryStatus, FogModelAirport, FogModelCard, FogProbability, FogSkill

MODEL_KEY = "18:y550"
ISSUE_HOUR = 18
MORNING_HOURS = range(12)
FEATURE_CACHE_SECONDS = 6 * 3600
MODEL_SOURCE_ID = "foglink-fog-model"


FP_TEXT: dict[str, dict[Lang, str]] = {
    "model-airport": {"en": "model airport", "hi": "मॉडल वाला हवाई अड्डा"},
    "before-issue": {
        "en": "the model is issued at 18:00 IST the evening before",
        "hi": "मॉडल पिछली शाम 18:00 IST पर जारी होता है",
    },
    "short_history": {
        "en": "not enough report history yet (needs 7 days)",
        "hi": "अभी पर्याप्त रिपोर्ट इतिहास नहीं (7 दिन चाहिए)",
    },
    "no_recent_report": {
        "en": "no airport report in the 2 hours before 18:00",
        "hi": "18:00 से पहले के 2 घंटों में हवाई अड्डे की कोई रिपोर्ट नहीं",
    },
    "outside_season": {
        "en": "outside the fog season the model covers (Nov to Feb)",
        "hi": "मॉडल के कोहरे के मौसम (नवंबर से फ़रवरी) से बाहर",
    },
    "no-hour": {"en": "no forecast for this hour", "hi": "इस घंटे के लिए पूर्वानुमान नहीं"},
    "passed": {
        "en": "passed the per-airport check on the held-out winter 2025-26 "
        "(chosen after seeing that result: optimistic)",
        "hi": "2025-26 की अलग रखी सर्दी पर हवाई अड्डे की जाँच में पास (नतीजा देखकर चुना गया: आशावादी)",
    },
    "failed": {
        "en": "did not pass the per-airport check on the held-out winter 2025-26",
        "hi": "2025-26 की अलग रखी सर्दी पर हवाई अड्डे की जाँच में पास नहीं हुआ",
    },
    "no-check": {
        "en": "no per-airport check for this airport",
        "hi": "इस हवाई अड्डे के लिए अलग जाँच नहीं हुई",
    },
    "selection-short": {
        "en": "These airports were chosen after seeing the held-out results, so this skill figure is optimistic.",
        "hi": "ये हवाई अड्डे अलग रखे नतीजे देखकर चुने गए, इसलिए यह कौशल आँकड़ा आशावादी है।",
    },
}


def fp_text(lang: Lang, key: str) -> str:
    found = FP_TEXT.get(key)
    return found[lang] if found else key


def reason_key(raw_reason: str) -> str:
    """The data file's per-airport reason as one of our keys (its wording is English only)."""
    text = raw_reason.lower()
    if "did not pass" in text:
        return "failed"
    if "passed" in text:
        return "passed"
    return "no-check"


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

    def has_history(self, icao: str) -> bool:
        """Whether the 11-winter climatology covers this airport."""
        return icao in ((self.raw.get("climatology") or {}).get("byAirport") or {})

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
    reason = fp_text(lang, reason_key(str(model.status(icao).get("reason", ""))))

    if icao in model.model_airports:
        if now < issue:
            reason = fp_text(lang, "before-issue")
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
                        note=fp_text(lang, "selection-short"),
                    )
                return FogProbability(
                    hour=hour_start,
                    probability=round(p, 4),
                    method="model",
                    label="forecast",
                    issuedAt=to_ist_iso(issue),
                    modelVersion=model.version,
                    reason=fp_text(lang, "model-airport"),
                    text=_text(p, "model", hour, lang),
                    source=model.source(),
                    skill=skill,
                )
            reason = fp_text(lang, why)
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


def _model_value(model: FogModel, store: Store, icao: str, target: date, hour: int) -> tuple[float | None, str]:
    key = f"{icao}:{target.isoformat()}"
    cached = store.get("fogprob2", key)
    if cached is None:
        history = read_history(store, icao)
        try:
            feats = build_features(Reports.from_raw(history.reports), target, ISSUE_HOUR)
        except NoFeatures as e:
            cached = {"error": e.reason if e.reason in FP_TEXT else "short_history"}
        else:
            probs = {}
            for h, f in feats.items():
                x = vector(f, model.raw["baseFeatures"], model.raw["airports"], icao)
                probs[str(h)] = model.scorer.probability(x)
            cached = {"p": probs}
        store.put("fogprob2", key, cached, FEATURE_CACHE_SECONDS)
    if "error" in cached:
        return None, str(cached["error"])
    value = cached["p"].get(str(hour))
    return (float(value), "") if value is not None else (None, "no-hour")


FP_TEXT.update(
    {
        "history-backfilled": {
            "en": "Reports observed up to {until} were backfilled in one fetch from aviationweather.gov when "
            "collection started; later ones were collected live by the hourly weather job. "
            "Same airport reports, same source.",
            "hi": "{until} तक की रिपोर्टें संग्रह शुरू होने पर aviationweather.gov से एक बार में भरी गईं; बाद की रिपोर्टें "
            "हर घंटे के मौसम जॉब ने लाइव जुटाईं। वही हवाई अड्डा रिपोर्टें, वही स्रोत।",
        },
        "history-live": {
            "en": "All reports were collected live by the hourly weather job.",
            "hi": "सभी रिपोर्टें हर घंटे के मौसम जॉब ने लाइव जुटाईं।",
        },
        "history-none": {
            "en": "No reports stored yet: run the backfill job.",
            "hi": "अभी कोई रिपोर्ट जमा नहीं: बैकफ़िल जॉब चलाएँ।",
        },
    }
)
NEEDED_HOURS = 160


def history_statuses(model: FogModel, store: Store, now: datetime, lang: Lang = "en") -> list[FogHistoryStatus]:
    local = now.astimezone(IST)
    issue = local.replace(hour=ISSUE_HOUR, minute=0, second=0, microsecond=0)
    if local >= issue:
        issue += timedelta(days=1)
    out = []
    for icao in sorted(model.model_airports):
        st = history_status(store, icao)
        oldest = datetime.fromtimestamp(st["oldest"], IST) if st["oldest"] else None
        newest = datetime.fromtimestamp(st["newest"], IST) if st["newest"] else None
        ready = oldest is not None and oldest <= issue - timedelta(hours=NEEDED_HOURS)
        until = st["backfilledUntil"]
        note = (
            fp_text(lang, "history-backfilled").format(until=to_ist_iso(datetime.fromtimestamp(until, IST)))
            if until
            else fp_text(lang, "history-live")
            if st["reports"]
            else fp_text(lang, "history-none")
        )
        out.append(
            FogHistoryStatus(
                icao=icao,
                reports=st["reports"],
                backfilled=st["backfilled"],
                live=st["live"],
                oldest=to_ist_iso(oldest) if oldest else None,
                newest=to_ist_iso(newest) if newest else None,
                readyForIssue=to_ist_iso(issue),
                ready=ready,
                note=note,
            )
        )
    return out


def card(
    model: FogModel | None, store: Store | None = None, now: datetime | None = None, lang: Lang = "en"
) -> FogModelCard | None:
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
                reason=fp_text(lang, reason_key(str(st.get("reason", "")))),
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
        history=history_statuses(model, store, now, lang) if store is not None and now is not None else None,
        selectionNoteShort=fp_text(lang, "selection-short"),
    )


LIVE_MAX_AGE_MINUTES = 60  # the live report must be from the last hour (as the weights were derived)
BLEND_MODEL_NOTE = (
    "Weight on a report from 19:00 on against the 18:00 model, by lead time, derived out of fold on training winters."
)
BLEND_CLIM_NOTE = "Weight on the latest report by lead time, derived from training winters 2015-16 to 2024-25."


def blend_weight(weights: dict[str, Any] | None, icao: str, lead_hours: int, base: str = "climatology") -> float | None:
    """w for this airport, lead hour (0-17) and base from data/out/fog_blend_weights.json, or None. A model base
    uses the `modelBase18` group (derived against the 18:00 model); a climatology base the airport groups."""
    if not weights or not 0 <= lead_hours <= 17:
        return None
    groups = weights.get("groups") or {}
    if base == "model":
        group = groups.get("modelBase18") or {}
        if icao not in (group.get("airports") or []):
            return None
        return _lead_weight(group, lead_hours)
    group = groups.get("modelAirports") or {}
    if icao not in (group.get("airports") or []):
        group = groups.get("allCoveredAirports") or {}
        if icao not in (group.get("airports") or []):
            return None
    return _lead_weight(group, lead_hours)


def _lead_weight(group: dict[str, Any], lead_hours: int) -> float | None:
    for row in group.get("byLeadHour") or []:
        if row.get("leadHours") == lead_hours and isinstance(row.get("weightPersistence"), int | float):
            return float(row["weightPersistence"])
    return None


def blend_live(
    fp: FogProbability,
    model: FogModel,
    weights: dict[str, Any] | None,
    icao: str,
    observed_at: datetime | None,
    visibility_m: float | None,
    now: datetime,
    lang: Lang,
) -> FogProbability:
    """Blend the latest report (from the last hour) into a morning-hour figure. Returns `fp` unchanged when there
    is no recent report, no weight for this lead, or no climatology."""
    if (
        observed_at is None
        or visibility_m is None
        or not timedelta(0) <= now - observed_at <= timedelta(minutes=LIVE_MAX_AGE_MINUTES)
    ):
        return fp
    hour_start = datetime.fromisoformat(fp.hour)
    lead = max(0, int((hour_start - now).total_seconds() // 3600))
    live = 1.0 if visibility_m < 550 else 0.0
    if fp.method == "model":
        # Weights against the model were derived for reports from 19:00 on (the model already uses 18:00).
        issued = datetime.fromisoformat(fp.issuedAt) if fp.issuedAt else None
        if issued is None or observed_at < issued + timedelta(hours=1):
            return fp
        w = blend_weight(weights, icao, lead, "model")
        if w is None:
            return fp
        value = (1 - w) * fp.probability + w * live
        note = BLEND_MODEL_NOTE
    else:
        w = blend_weight(weights, icao, lead)
        if w is None:
            return fp
        value = (1 - w) * fp.probability + w * live
        note = BLEND_CLIM_NOTE
    value = round(value, 4)
    info = FogBlend(round(w, 3), lead, to_ist_iso(observed_at), live == 1.0, fp.method, fp.probability, note)
    label = fp.label if fp.method == "model" else "estimate"
    return replace(fp, probability=value, label=label, text=_text(value, fp.method, hour_start.hour, lang), blend=info)


def _finite(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and math.isfinite(value) else None


def loader(get_raw: Callable[[], dict[str, Any] | None]) -> Callable[[], FogModel | None]:
    cache: dict[str, FogModel | None] = {}

    def get() -> FogModel | None:
        if "m" not in cache:
            cache["m"] = FogModel.load(get_raw())
        return cache["m"]

    return get


OUTCOMES: dict[str, dict[Lang, str]] = {
    "fog forecast, fog seen": {"en": "Fog forecast, fog seen", "hi": "कोहरे का पूर्वानुमान, कोहरा दिखा"},
    "fog not forecast, fog seen (miss)": {
        "en": "Fog not forecast, fog seen (miss)",
        "hi": "कोहरे का पूर्वानुमान नहीं, पर कोहरा दिखा (चूक)",
    },
    "fog forecast, not seen (false alarm)": {
        "en": "Fog forecast, not seen (false alarm)",
        "hi": "कोहरे का पूर्वानुमान, पर नहीं दिखा (ग़लत चेतावनी)",
    },
    "clear forecast, clear": {"en": "Clear forecast, clear", "hi": "साफ़ का पूर्वानुमान, साफ़ रहा"},
    "no forecast": {"en": "No forecast", "hi": "कोई पूर्वानुमान नहीं"},
    "not scored: no reports that morning": {
        "en": "Not scored: no reports that morning",
        "hi": "आँका नहीं गया: उस सुबह कोई रिपोर्ट नहीं",
    },
}
TOO_FEW_RE = re.compile(r"(\d+) fog and (\d+) clear mornings scored \(needs at least (\d+) of each\)")
FP_TEXT.update(
    {
        "too-few": {
            "en": "Too few fog mornings to say anything: {fog} fog and {clear} clear mornings scored "
            "(needs at least {need} of each).",
            "hi": "कुछ कहने के लिए बहुत कम कोहरे वाली सुबहें: {fog} कोहरे वाली और {clear} साफ़ सुबहें आँकी गईं "
            "(हर तरह की कम से कम {need} चाहिए)।",
        },
        "too-few-other": {
            "en": "Too few fog mornings to say anything.",
            "hi": "कुछ कहने के लिए बहुत कम कोहरे वाली सुबहें।",
        },
        "skill": {
            "en": "Skill against past-winter odds: {value} (95% range {low} to {high}).",
            "hi": "पिछली सर्दियों की संभावना की तुलना में कौशल: {value} (95% दायरा {low} से {high})।",
        },
        "fog-track-note": {
            "en": "Forecasts issued at 18:00 IST for each next morning, 1 to 18 Dec 2026, compared with the airport "
            "reports that followed, on data the model never saw. Fog means a report below 550 m in that hour.",
            "hi": "1 से 18 दिसंबर 2026 तक हर अगली सुबह के लिए 18:00 IST पर जारी पूर्वानुमान, बाद की हवाई अड्डा "
            "रिपोर्टों से मिलाए गए, ऐसे डेटा पर जो मॉडल ने कभी नहीं देखा। कोहरा यानी उस घंटे 550 मीटर से कम की रिपोर्ट।",
        },
    }
)


def skill_text(skill: Any, lang: Lang) -> str:
    """The skill line in the asked language: numbers, or the sentence that there were too few fog mornings."""
    if isinstance(skill, dict) and isinstance(skill.get("vsClimatology"), int | float):
        ci = skill.get("vsClimatologyCi95") or [None, None]
        low, high = (f"{ci[0]:.2f}", f"{ci[1]:.2f}") if None not in ci else ("?", "?")
        return fp_text(lang, "skill").format(value=f"{skill['vsClimatology']:.2f}", low=low, high=high)
    m = TOO_FEW_RE.search(str(skill))
    if m:
        return fp_text(lang, "too-few").format(fog=m.group(1), clear=m.group(2), need=m.group(3))
    return fp_text(lang, "too-few-other") if lang == "hi" else str(skill)


def fog_track_record(raw: dict[str, Any] | None, airport: str | None, lang: Lang = "en") -> dict[str, Any] | None:
    """data/out/track_record_fog.json shaped for the app: every airport's summary and its mornings without the
    hourly detail; with `airport`, that airport's mornings in full. `skill` is passed through as given: an object
    with numbers, or a sentence saying there were too few fog mornings to score (then show the sentence)."""
    if not raw:
        return None
    by_airport = raw.get("byAirport") or {}
    if airport is not None and airport not in by_airport:
        return None
    airports: dict[str, Any] = {}
    for icao, entry in sorted(by_airport.items()):
        if airport is not None and icao != airport:
            continue
        mornings = entry.get("mornings") or []
        if airport is None:
            mornings = [{k: v for k, v in m.items() if k != "hours"} for m in mornings]
        mornings = [
            {**m, "outcomeText": OUTCOMES.get(str(m.get("outcome")), {}).get(lang, str(m.get("outcome")))}
            for m in mornings
        ]
        summary = dict(entry.get("summary") or {})
        summary["skillText"] = skill_text(summary.get("skill"), lang)
        summary["productMethodReasonText"] = fp_text(lang, reason_key(str(summary.get("productMethodReason", ""))))
        airports[icao] = {"summary": summary, "mornings": mornings}
    return {
        "version": raw.get("version"),
        "what": raw.get("what"),
        "rules": raw.get("rules"),
        "model": raw.get("model"),
        "period": raw.get("period"),
        "freshness": raw.get("freshness", "history"),
        "overall": raw.get("overall"),
        "modelAirports": raw.get("modelAirports") or [],
        "byAirport": airports,
        "source": raw.get("source"),
        "note": fp_text(lang, "fog-track-note"),
        "lang": lang,
    }
