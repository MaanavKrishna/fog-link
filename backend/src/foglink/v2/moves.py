"""The recommended move, chosen by a small ordered rule table. The first rule that applies is the recommendation;
every other rule that applies follows in table order. Plain code; each rule names the facts it needs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from foglink.engine.contract import Lang
from foglink.engine.timeutil import ist_hhmm, to_ist_iso
from foglink.v2.estimate import LATE_OVER_REFUND_MINUTES
from foglink.v2.model import Handover, Move, MoveKind, ReasonCode, TimeRange
from foglink.v2.text import t

WAIT_AT_HOME_FROM_MINUTES = 30  # first train likely this late or more at the boarding stop: wait at home
TELL_RECEIVER_FROM_MINUTES = 30  # final arrival likely this much after schedule: tell the receiver


@dataclass
class Facts:
    """What the rule table reads. Filled by v2.assess."""

    lang: Lang
    now: datetime
    first_train_id: str | None = None
    first_train_number: str | None = None
    first_train_state: str | None = None
    first_train_departed: bool = False
    first_train_delay_at_board: int | None = None  # likely minutes late at the boarding stop
    first_train_earliest_departure: datetime | None = None
    leave_home_latest: datetime | None = None
    leave_home_earliest: datetime | None = None
    cancelled_train: tuple[str, str] | None = None  # (leg id, number)
    cancelled_is_diversion: bool = False  # diverted away from the traveller's station, treated as a cancellation
    flight_trouble: tuple[str, str] | None = None  # (leg id, number): cancelled or likely over 6 h late
    handovers: list[Handover] = field(default_factory=list)
    # The first handover likely to be missed: (from leg, to leg, likely spare, needed, {lang: (from label, to label)})
    missed_handover: tuple[str, str, int, int, dict[str, tuple[str, str]]] | None = None
    final_arrival: TimeRange | None = None
    final_arrival_late_minutes: int | None = None
    refund_rule_id: str | None = None
    cancel_rule_id: str | None = None
    flight_rule_id: str | None = None


Rule = Callable[[Facts], Move | None]


def _move(kind: MoveKind, reason: ReasonCode, text: str, **extra: object) -> Move:
    return Move(kind=kind, rank=0, reasonCode=reason, text=text, **extra)  # type: ignore[arg-type]


def r_cancelled(f: Facts) -> Move | None:
    if f.cancelled_train is None:
        return None
    leg_id, number = f.cancelled_train
    return _move(
        "cancel-and-refund",
        "cancelled",
        t(
            f.lang,
            "move.cancel-and-refund.diverted" if f.cancelled_is_diversion else "move.cancel-and-refund.cancelled",
            number=number,
        ),
        legId=leg_id,
        ruleId=f.cancel_rule_id,
    )


def r_refund_open(f: Facts) -> Move | None:
    """IRCTC refund rules clause 6: 3+ hours late at the boarding station, not travelled, claimed before the train
    actually leaves. Recommended only when the trip is in trouble anyway (a handover would be missed)."""
    if f.first_train_departed or f.first_train_delay_at_board is None:
        return None
    if f.first_train_delay_at_board < LATE_OVER_REFUND_MINUTES or f.first_train_earliest_departure is None:
        return None
    deadline = f.first_train_earliest_departure
    if deadline <= f.now:
        return None
    return _move(
        "cancel-and-refund",
        "refund-open-until-departure",
        t(f.lang, "move.cancel-and-refund", number=f.first_train_number, deadline=ist_hhmm(deadline)),
        legId=f.first_train_id,
        deadline=to_ist_iso(deadline),
        ruleId=f.refund_rule_id,
    )


def r_flight(f: Facts) -> Move | None:
    if f.flight_trouble is None:
        return None
    leg_id, number = f.flight_trouble
    return _move(
        "rebook-or-refund-flight",
        "flight-delay-over-6h",
        t(f.lang, "move.rebook-or-refund-flight", number=number),
        legId=leg_id,
        ruleId=f.flight_rule_id,
    )


def r_handover(f: Facts) -> Move | None:
    """A change likely to be missed comes before any leave-home advice: leaving as planned would not fix it."""
    if f.missed_handover is None:
        return None
    _, to_leg, likely, needed, labels = f.missed_handover
    a, b = labels[f.lang]
    return _move(
        "fix-handover",
        "handover-miss",
        t(f.lang, "move.fix-handover", a=a, b=b, likely=likely, needed=needed),
        legId=to_leg,
    )


def r_leave(f: Facts) -> Move | None:
    """One instruction about leaving home, from where `now` falls against the leave window [earliest, latest]:
    before it, stay home (until `earliest`, leaving by `latest`); inside it, leave by `latest`; after it, leave now.
    `earliest` is the leave time for the printed departure; `latest` the last safe one for the estimated departure."""
    if f.first_train_departed or f.leave_home_latest is None:
        return None
    latest = f.leave_home_latest
    earliest = f.leave_home_earliest or latest
    late = (f.first_train_delay_at_board or 0) >= WAIT_AT_HOME_FROM_MINUTES
    if f.now >= latest:
        return _move(
            "leave-now",
            "leave-time-passed",
            t(f.lang, "move.leave-now", latest=ist_hhmm(latest)),
            legId=f.first_train_id,
            deadline=to_ist_iso(latest),
        )
    if f.now >= earliest:
        key = "move.leave-by.late" if late else "move.leave-by"
        return _move(
            "leave-by",
            "running-late" if late else "on-time-so-far",
            t(f.lang, key, latest=ist_hhmm(latest)),
            legId=f.first_train_id,
            deadline=to_ist_iso(latest),
        )
    if not late:
        return None  # on time and the window has not opened: "leave as planned" below says it
    return _move(
        "wait-at-home",
        "running-late",
        t(f.lang, "move.wait-at-home", until=ist_hhmm(earliest), latest=ist_hhmm(latest)),
        legId=f.first_train_id,
        until=to_ist_iso(earliest),
        deadline=to_ist_iso(latest),
    )


def r_receiver(f: Facts) -> Move | None:
    if f.final_arrival is None or (f.final_arrival_late_minutes or 0) < TELL_RECEIVER_FROM_MINUTES:
        return None
    a = f.final_arrival
    return _move(
        "tell-receiver",
        "receiver-should-wait",
        t(f.lang, "move.tell-receiver", likely=a.likely[11:16], earliest=a.earliest[11:16], latest=a.latest[11:16]),
    )


# Order is priority: a cancelled train first, then a refund that is about to close while the trip fails, then a
# flight in trouble, when to leave home, and telling the receiver. (Taking another train is offered through
# GET /api/v2/alternatives; no rule here recommends one until the assessment checks alternatives itself.)
TABLE: list[tuple[str, Rule]] = [
    ("cancelled", r_cancelled),
    ("refund-open", r_refund_open),
    ("flight", r_flight),
    ("handover", r_handover),
    ("leave", r_leave),
    ("receiver", r_receiver),
]


def choose(f: Facts) -> tuple[Move, list[Move]]:
    applying = [m for _, rule in TABLE if (m := rule(f)) is not None]
    # A refund is only the headline when the trip fails (a missed handover or a cancelled leg); otherwise waiting
    # at home is the better first move and the refund is listed after it.
    trip_fails = any(h.verdict == "miss" for h in f.handovers)
    if (
        applying
        and applying[0].kind == "cancel-and-refund"
        and applying[0].reasonCode != "cancelled"
        and not trip_fails
    ):
        applying.append(applying.pop(0))
    if not applying or all(m.kind == "tell-receiver" for m in applying[:1]):
        text = (
            t(f.lang, "move.leave-as-planned.by", latest=ist_hhmm(f.leave_home_latest))
            if f.leave_home_latest is not None and not f.first_train_departed
            else t(f.lang, "move.leave-as-planned")
        )
        applying.insert(0, _move("leave-as-planned", "on-time-so-far", text))
    for i, m in enumerate(applying, start=1):
        m.rank = i
    return applying[0], applying[1:]
