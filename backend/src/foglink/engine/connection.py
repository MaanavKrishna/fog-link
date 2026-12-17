"""Connection verdict between two consecutive legs: Safe, Tight or Risky, with the arithmetic shown.

buffer = scheduled departure of the next leg - expected arrival of this leg
spare  = buffer - transfer minutes needed
Risky when spare < 0, Tight when 0 <= spare < TIGHT_MARGIN_MINUTES, Safe otherwise.

Transfer allowances are defaults chosen for this app, not official minimums. The request can override them.
"""

from __future__ import annotations

from foglink.engine.contract import Connection, Leg, LegStatus, Mode, Verdict
from foglink.engine.timeutil import ist_hhmm, minutes_between, parse_iso

TIGHT_MARGIN_MINUTES = 45

# (incoming mode, outgoing mode, same station) -> minutes, description
_TRANSFER_DEFAULTS: dict[tuple[Mode, Mode, bool], tuple[int, str]] = {
    ("train", "train", True): (30, "train to train at the same station: walk to the platform"),
    ("train", "train", False): (90, "train to train across stations: cross the city"),
    ("train", "flight", False): (150, "train to flight: reach the airport, check in and clear security"),
    ("flight", "flight", True): (
        120,
        "flight to flight on separate tickets: collect bags and check in again",
    ),
    ("flight", "flight", False): (180, "flight to flight across airports: transfer between airports"),
    ("flight", "train", False): (90, "flight to train: collect bags and reach the station"),
}


def default_transfer(a: Leg, b: Leg) -> tuple[int, str]:
    same = a.to.upper() == b.from_.upper()
    key = (a.mode, b.mode, same)
    if key not in _TRANSFER_DEFAULTS:
        key = (a.mode, b.mode, not same)
    return _TRANSFER_DEFAULTS[key]


def _label(leg: Leg) -> str:
    return f"{'Train' if leg.mode == 'train' else 'Flight'} {leg.number}"


def assess_connection(
    a: Leg, a_status: LegStatus | None, b: Leg, b_status: LegStatus | None, needed_override: int | None = None
) -> Connection:
    lines: list[str] = []
    if needed_override is not None:
        needed, why = needed_override, "the transfer time you set"
    else:
        needed, why = default_transfer(a, b)
        why = f"default allowance for {why}; change it if yours differs"

    def result(verdict: Verdict, buffer: int | None) -> Connection:
        return Connection(a.id, b.id, verdict, buffer, needed, lines)

    if a_status is not None and a_status.state in ("cancelled", "diverted"):
        lines.append(f"{_label(a)} is {a_status.state}, so this connection cannot be made as booked.")
        return result("risky", None)
    if b_status is not None and b_status.state == "cancelled":
        lines.append(f"{_label(b)} is cancelled, so this connection cannot be made as booked.")
        return result("risky", None)

    if a_status is not None and a_status.freshness == "live" and a_status.expectedArr:
        arrival = parse_iso(a_status.expectedArr)
        late = f", {a_status.delayMinutes} min late" if a_status.delayMinutes else ""
        basis = f"live status{late}"
    else:
        arrival = parse_iso(a.scheduledArr)
        basis = "scheduled; no live status"
    departure = parse_iso(b.scheduledDep)
    lines.append(f"{_label(a)} expected at {a.to} {ist_hhmm(arrival)} IST ({basis}).")
    lines.append(f"{_label(b)} departs {b.from_} {ist_hhmm(departure)} IST (scheduled).")

    buffer = minutes_between(arrival, departure)
    lines.append(f"Buffer: {ist_hhmm(departure)} - {ist_hhmm(arrival)} = {buffer} min.")
    lines.append(f"Needed: {needed} min ({why}).")
    spare = buffer - needed
    if spare < 0:
        lines.append(f"{buffer} - {needed} = {spare} min: short by {-spare} min. Risky.")
        return result("risky", buffer)
    if spare < TIGHT_MARGIN_MINUTES:
        lines.append(f"{buffer} - {needed} = {spare} min spare, under the {TIGHT_MARGIN_MINUTES} min margin. Tight.")
        verdict: Verdict = "tight"
    else:
        lines.append(f"{buffer} - {needed} = {spare} min spare. Safe.")
        verdict = "safe"
    lines.append(f"{_label(a)} can run up to {spare} min later than this before the connection breaks.")
    return result(verdict, buffer)
