"""Connection verdict between two consecutive legs: Safe, Tight or Risky, with the arithmetic shown.

buffer = scheduled departure of the next leg - expected arrival of this leg
spare  = buffer - transfer minutes needed
Risky when spare < 0, Tight when 0 <= spare < TIGHT_MARGIN_MINUTES, Safe otherwise.

Transfer allowances are defaults chosen for this app, not official minimums. The request can override them.
"""

from __future__ import annotations

from foglink.engine.contract import Connection, Lang, Leg, LegStatus, Mode, Verdict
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
) -> Connection:
    lines: list[str] = []
    if needed_override is not None:
        needed, why = needed_override, t(lang, "conn.why_override")
    else:
        needed, what = default_transfer(a, b)
        why = t(lang, "conn.why_default", what=t(lang, what))

    def result(verdict: Verdict, buffer: int | None) -> Connection:
        return Connection(a.id, b.id, verdict, buffer, needed, lines)

    for leg, status in ((a, a_status), (b, b_status)):
        broken = ("cancelled", "diverted") if leg is a else ("cancelled",)
        if status is not None and status.state in broken:
            state = t(lang, f"state.{status.state}")
            lines.append(t(lang, "conn.broken", leg=leg_label(leg, lang), state=state))
            return result("risky", None)

    if a_status is not None and a_status.freshness == "live" and a_status.expectedArr:
        arrival = parse_iso(a_status.expectedArr)
        if a_status.delayMinutes:
            basis = t(lang, "conn.basis_live_late", minutes=a_status.delayMinutes)
        else:
            basis = t(lang, "conn.basis_live")
    else:
        arrival = parse_iso(a.scheduledArr)
        basis = t(lang, "conn.basis_scheduled")
    departure = parse_iso(b.scheduledDep)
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
