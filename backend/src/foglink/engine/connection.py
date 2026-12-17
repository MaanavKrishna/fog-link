"""Connection verdict between two consecutive legs: Safe, Tight or Risky, with the arithmetic shown.

buffer = scheduled departure of the next leg - expected arrival of this leg
spare  = buffer - transfer minutes needed
Risky when spare < 0, Tight when 0 <= spare < TIGHT_MARGIN_MINUTES, Safe otherwise.

Transfer allowances are defaults chosen for this app, not official minimums. The request can override them.
"""

from __future__ import annotations

from datetime import timedelta

from foglink.engine.contract import Connection, DelayThresholds, Lang, Leg, LegStatus, Mode, Verdict
from foglink.engine.text import t
from foglink.engine.timeutil import ist_hhmm, minutes_between, parse_iso

TIGHT_MARGIN_MINUTES = 45

# (incoming mode, outgoing mode, same station) -> minutes, description key in engine/text.py
TRANSFER_DEFAULTS: dict[tuple[Mode, Mode, bool], tuple[int, str]] = {
    ("train", "train", True): (30, "tr.train_train_same"),
    ("train", "train", False): (90, "tr.train_train_other"),
    ("train", "flight", False): (150, "tr.train_flight"),
    ("flight", "flight", True): (120, "tr.flight_flight_same"),
    ("flight", "flight", False): (180, "tr.flight_flight_other"),
    ("flight", "train", False): (90, "tr.flight_train"),
}


def delay_thresholds(scheduled_spare: int) -> DelayThresholds:
    """Minutes late against the scheduled arrival at which the verdict turns Tight and Risky.

    With s minutes to spare on schedule, a delay d leaves s - d: Tight once s - d < margin (d >= s - margin + 1),
    Risky once s - d < 0 (d >= s + 1). Zero means the verdict is already that bad on schedule.
    """
    return DelayThresholds(
        tightAtMinutes=max(0, scheduled_spare - TIGHT_MARGIN_MINUTES + 1),
        riskyAtMinutes=max(0, scheduled_spare + 1),
    )


def default_transfer(a: Leg, b: Leg) -> tuple[int, str]:
    """(minutes, description key) for the change from leg a to leg b."""
    same = a.to.upper() == b.from_.upper()
    key = (a.mode, b.mode, same)
    if key not in TRANSFER_DEFAULTS:
        key = (a.mode, b.mode, not same)
    return TRANSFER_DEFAULTS[key]


def leg_label(leg: Leg, lang: Lang = "en") -> str:
    return t(lang, f"mode.{leg.mode}", number=leg.number)


def assess_connection(
    a: Leg,
    a_status: LegStatus | None,
    b: Leg,
    b_status: LegStatus | None,
    needed_override: int | None = None,
    lang: Lang = "en",
    assumed_delay: int | None = None,
) -> Connection:
    """`assumed_delay` (what-if) replaces any live time: leg a arrives that many minutes after its schedule."""
    lines: list[str] = []
    if needed_override is not None:
        needed, why = needed_override, t(lang, "conn.why_override")
    else:
        needed, what = default_transfer(a, b)
        why = t(lang, "conn.why_default", what=t(lang, what))

    departure = parse_iso(b.scheduledDep)
    thresholds = delay_thresholds(minutes_between(parse_iso(a.scheduledArr), departure) - needed)

    def result(verdict: Verdict, buffer: int | None) -> Connection:
        # A broken leg (buffer None) has no delay at which things change, so no thresholds.
        return Connection(a.id, b.id, verdict, buffer, needed, lines, thresholds if buffer is not None else None)

    for leg, status in ((a, a_status), (b, b_status)):
        broken = ("cancelled", "diverted") if leg is a else ("cancelled",)
        if status is not None and status.state in broken:
            state = t(lang, f"state.{status.state}")
            lines.append(t(lang, "conn.broken", leg=leg_label(leg, lang), state=state))
            return result("risky", None)

    if assumed_delay is not None:
        arrival = parse_iso(a.scheduledArr) + timedelta(minutes=assumed_delay)
        basis = t(lang, "conn.basis_assumed", minutes=assumed_delay)
    elif a_status is not None and a_status.freshness == "live" and a_status.expectedArr:
        arrival = parse_iso(a_status.expectedArr)
        if a_status.delayMinutes:
            basis = t(lang, "conn.basis_live_late", minutes=a_status.delayMinutes)
        else:
            basis = t(lang, "conn.basis_live")
    else:
        arrival = parse_iso(a.scheduledArr)
        basis = t(lang, "conn.basis_scheduled")
    lines.append(t(lang, "conn.expected", leg=leg_label(a, lang), place=a.to, time=ist_hhmm(arrival), basis=basis))
    lines.append(t(lang, "conn.departs", leg=leg_label(b, lang), place=b.from_, time=ist_hhmm(departure)))

    buffer = minutes_between(arrival, departure)
    lines.append(t(lang, "conn.buffer", dep=ist_hhmm(departure), arr=ist_hhmm(arrival), buffer=buffer))
    lines.append(t(lang, "conn.needed", needed=needed, why=why))
    spare = buffer - needed
    if spare < 0:
        lines.append(t(lang, "conn.risky", buffer=buffer, needed=needed, spare=spare, short=-spare))
        return result("risky", buffer)
    if spare < TIGHT_MARGIN_MINUTES:
        lines.append(t(lang, "conn.tight", buffer=buffer, needed=needed, spare=spare, margin=TIGHT_MARGIN_MINUTES))
        verdict: Verdict = "tight"
    else:
        lines.append(t(lang, "conn.safe", buffer=buffer, needed=needed, spare=spare))
        verdict = "safe"
    lines.append(t(lang, "conn.slack", leg=leg_label(a, lang), spare=spare))
    return result(verdict, buffer)
