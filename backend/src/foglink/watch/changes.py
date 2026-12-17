"""What changed in a trip between two checks. Plain code decides; the text comes from the assessment itself.

A snapshot keeps the headline verdict, the action ids already warned about, and per leg the fog band last seen at
departure and at arrival. An alert is due when (a) the verdict differs, (b) an action enters its warning window
and was not warned about before, or (c) the band at a leg's departure or arrival becomes fog or dense when it was
neither at the last check.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from foglink.engine.contract import Action, FogBand, Leg, TripAssessment, Verdict
from foglink.engine.timeutil import parse_iso

WARN_SOON_WITHIN = timedelta(hours=12)
FOGGY: frozenset[str] = frozenset({"fog", "dense"})
End = Literal["dep", "arr"]


@dataclass(frozen=True)
class FogChange:
    leg: Leg
    end: End
    band: FogBand


@dataclass(frozen=True)
class Changes:
    verdict: tuple[Verdict, Verdict] | None  # (before, now)
    headline: str
    actions: list[Action]
    fog: list[FogChange]

    @property
    def count(self) -> int:
        return (self.verdict is not None) + len(self.actions) + len(self.fog)


def in_warning_window(action: Action, now: datetime) -> bool:
    """`now` urgency (deadline within 3 h), or `soon` with the deadline within 12 h. A passed deadline is not."""
    if action.deadline is None:
        return False
    left = parse_iso(action.deadline) - now
    if left <= timedelta(0):
        return False
    return action.urgency == "now" or (action.urgency == "soon" and left <= WARN_SOON_WITHIN)


def _bands(assessment: TripAssessment) -> dict[str, dict[str, FogBand | None]]:
    return {
        e.legId: {"dep": e.exposure.forecastBandAtDep, "arr": e.exposure.forecastBandAtArr}
        for e in assessment.exposures
    }


def snapshot(assessment: TripAssessment, now: datetime, warned: set[str] | None = None) -> dict[str, Any]:
    """The state to compare the next check with. Holds no text, only a verdict word, ids and band words."""
    ids = set(warned or set()) | {a.id for a in assessment.actions if in_warning_window(a, now)}
    return {"verdict": assessment.headline.verdict, "warned": sorted(ids), "fog": _bands(assessment)}


def detect(previous: dict[str, Any], assessment: TripAssessment, now: datetime) -> tuple[Changes, dict[str, Any]]:
    """The changes since `previous`, and the snapshot to keep if they are delivered."""
    before: Verdict = previous["verdict"]
    after = assessment.headline.verdict
    warned = set(previous.get("warned", []))
    new_actions = [a for a in assessment.actions if a.id not in warned and in_warning_window(a, now)]
    old_fog: dict[str, dict[str, str | None]] = previous.get("fog", {})
    legs = {leg.id: leg for leg in assessment.legs}
    fog: list[FogChange] = []
    for leg_id, ends in _bands(assessment).items():
        for end in ("dep", "arr"):
            band = ends[end]
            was = old_fog.get(leg_id, {}).get(end)
            if band is not None and band in FOGGY and was not in FOGGY and leg_id in legs:
                fog.append(FogChange(legs[leg_id], end, band))
    changes = Changes(
        verdict=(before, after) if before != after else None,
        headline=assessment.headline.text,
        actions=new_actions,
        fog=fog,
    )
    return changes, snapshot(assessment, now, warned)
