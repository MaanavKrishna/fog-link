"""Rules engine: which rights apply to which leg, by when, and what to do about them.

Selection is plain code over each rule's `trigger` (see contracts/types.ts). A rule without a trigger is shown
for its mode as "if it happens". Deadlines are computed from the rule's `deadline` spec:
  before: anchor time minus offsetMinutes
  within: anchor time plus offsetMinutes
  none:   no deadline
Anchors use the live expected time when there is one, otherwise the scheduled time, and the action says which.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from foglink.engine.contract import (
    Action,
    Applies,
    Connection,
    Lang,
    Leg,
    LegStatus,
    Link,
    Right,
    Rule,
    RuleTrigger,
    Urgency,
)
from foglink.engine.text import t
from foglink.engine.timeutil import ist_date, ist_hhmm, ist_hour, minutes_between, parse_iso, to_ist_iso

TRAIN_LATE_TRIGGER_MINUTES = 180  # IRCTC: "more than 3 hours late"
# DGCA CAR para 3.4.1: meals at an expected delay of 2 h for block time up to 2.5 h, 3 h for 2.5 to 5 h, 4 h beyond.
MEAL_DELAY_BY_BLOCK_TIME = ((150, 120), (300, 180))
MEAL_DELAY_LONG_BLOCK = 240
FLIGHT_LONG_DELAY_TRIGGER_MINUTES = 360  # DGCA CAR para 3.4.2: "more than 6 hours"
HOTEL_DELAY_MINUTES = 24 * 60  # DGCA CAR para 3.4.3: delay over 24 hours
HOTEL_NIGHT_DELAY_MINUTES = 6 * 60  # ...or over 6 hours for departures between 20:00 and 03:00

NOW_WITHIN = timedelta(hours=3)
SOON_WITHIN = timedelta(hours=24)
URGENCY_RANK: dict[Urgency, int] = {"now": 0, "soon": 1, "later": 2, "info": 3}


@dataclass(frozen=True)
class LegContext:
    leg: Leg
    status: LegStatus | None
    next_leg: Leg | None
    outgoing: Connection | None  # connection from this leg to the next
    incoming: Connection | None = None  # connection from the previous leg into this one


def _live(status: LegStatus | None) -> LegStatus | None:
    """Only a live status counts as evidence that something is happening."""
    return status if status is not None and status.freshness == "live" else None


def departure_delay(ctx: LegContext) -> int:
    """Minutes late leaving the boarding station or airport, which is what the train and flight rules measure."""
    s = _live(ctx.status)
    if s is None:
        return 0
    if s.expectedDep:
        return max(0, minutes_between(parse_iso(ctx.leg.scheduledDep), parse_iso(s.expectedDep)))
    return s.delayMinutes or 0


def meal_threshold(leg: Leg) -> int:
    block = minutes_between(parse_iso(leg.scheduledDep), parse_iso(leg.scheduledArr))
    for max_block, threshold in MEAL_DELAY_BY_BLOCK_TIME:
        if block <= max_block:
            return threshold
    return MEAL_DELAY_LONG_BLOCK


def trigger_state(trigger: RuleTrigger | None, ctx: LegContext) -> Applies | None:
    """'now' when the situation is happening, 'if-it-happens' when it could, None when the rule cannot apply."""
    live = _live(ctx.status)
    state = live.state if live is not None else "unknown"
    delay = departure_delay(ctx)
    match trigger:
        case "train-late-over-3h":
            return "now" if delay > TRAIN_LATE_TRIGGER_MINUTES else "if-it-happens"
        case "train-cancelled" | "flight-cancelled":
            return "now" if state == "cancelled" else "if-it-happens"
        case "train-missed-connection":
            nxt = ctx.next_leg
            if nxt is None or nxt.mode != "train" or not nxt.linkedToPrevious:
                return None  # IRCTC: applies only to linked PNRs
            return "now" if ctx.outgoing is not None and ctx.outgoing.verdict == "risky" else "if-it-happens"
        case "user-cancels":
            return "if-it-happens"
        case "flight-delayed-2h":
            return "now" if delay >= meal_threshold(ctx.leg) else "if-it-happens"
        case "flight-delayed-over-6h":
            return "now" if delay > FLIGHT_LONG_DELAY_TRIGGER_MINUTES else "if-it-happens"
        case "flight-delayed-hotel":
            dep_hour = ist_hour(parse_iso(ctx.leg.scheduledDep))
            night = dep_hour >= 20 or dep_hour < 3
            limit = HOTEL_NIGHT_DELAY_MINUTES if night else HOTEL_DELAY_MINUTES
            return "now" if delay > limit else "if-it-happens"
        case "missed-onward-flight":
            if ctx.incoming is None:
                return None
            return "now" if ctx.incoming.verdict == "risky" else "if-it-happens"
        case None:
            return "if-it-happens"
    return None


@dataclass(frozen=True)
class ComputedDeadline:
    at: datetime | None
    estimated: bool  # True when an "actual" anchor fell back to the scheduled time (no live status)


def compute_deadline(rule: Rule, ctx: LegContext, first: LegContext) -> ComputedDeadline:
    spec = rule.deadline
    if spec.kind == "none" or spec.anchor is None:
        return ComputedDeadline(None, False)
    leg, status, first_status = ctx.leg, _live(ctx.status), _live(first.status)
    estimated = False
    match spec.anchor:
        case "scheduledDeparture":
            anchor = parse_iso(leg.scheduledDep)
        case "scheduledArrival":
            anchor = parse_iso(leg.scheduledArr)
        case "actualDeparture":
            if status is not None and status.expectedDep:
                anchor = parse_iso(status.expectedDep)
            else:
                anchor, estimated = parse_iso(leg.scheduledDep), True
        case "actualArrival":
            if status is not None and status.expectedArr:
                anchor = parse_iso(status.expectedArr)
            else:
                anchor, estimated = parse_iso(leg.scheduledArr), True
        case "firstLegActualArrival":
            if first_status is not None and first_status.expectedArr:
                anchor = parse_iso(first_status.expectedArr)
            else:
                anchor, estimated = parse_iso(first.leg.scheduledArr), True
    offset = timedelta(minutes=spec.offsetMinutes or 0)
    at = anchor - offset if spec.kind == "before" else anchor + offset
    return ComputedDeadline(at, estimated)


def urgency_for(deadline: datetime | None, now: datetime) -> Urgency:
    if deadline is None or deadline <= now:
        return "info"
    left = deadline - now
    if left <= NOW_WITHIN:
        return "now"
    if left <= SOON_WITHIN:
        return "soon"
    return "later"


@dataclass(frozen=True)
class RulesResult:
    rights: list[Right]
    actions: list[Action]


def localise_rule(rule: Rule, lang: Lang) -> Rule:
    """The rule with its traveller-facing text in `lang`, from the data file's own translation."""
    if lang == "en" or rule.hi is None:
        return rule
    h = rule.hi
    return replace(
        rule, situation=h.situation, entitlement=h.entitlement, action=h.action, caveat=h.caveat or rule.caveat
    )


def evaluate_rules(
    contexts: Sequence[LegContext], rules: Sequence[Rule], now: datetime, lang: Lang = "en"
) -> RulesResult:
    rights: list[Right] = []
    actions: list[Action] = []
    if not contexts:
        return RulesResult(rights, actions)
    first = contexts[0]
    for ctx in contexts:
        for rule in rules:
            if rule.mode != ctx.leg.mode:
                continue
            applies = trigger_state(rule.trigger, ctx)
            if applies is None:
                continue
            dl = compute_deadline(rule, ctx, first)
            shown = localise_rule(rule, lang)
            deadline_iso = to_ist_iso(dl.at) if dl.at is not None else None
            rights.append(Right(rule=shown, applies=applies, deadline=deadline_iso, legId=ctx.leg.id))
            if applies == "now":
                actions.append(_action_for(shown, ctx, dl, now, lang))
    return RulesResult(rights, sort_actions(actions))


def _action_for(rule: Rule, ctx: LegContext, dl: ComputedDeadline, now: datetime, lang: Lang) -> Action:
    parts = [rule.entitlement]
    if dl.at is not None:
        key = "act.deadline_passed" if dl.at <= now else "act.deadline"
        parts.append(t(lang, key, time=ist_hhmm(dl.at), date=ist_date(dl.at)))
        if dl.estimated:
            parts.append(t(lang, "act.estimated"))
    if rule.status == "unsettled":
        parts.append(t(lang, "act.unsettled", caveat=rule.caveat or t(lang, "act.unsettled_default")))
    if lang != "en" and rule.hi is None:
        parts.append(t(lang, "rule.english_only"))
    return Action(
        id=f"{rule.id}:{ctx.leg.id}",
        title=rule.action,
        detail=" ".join(parts),
        deadline=to_ist_iso(dl.at) if dl.at is not None else None,
        urgency=urgency_for(dl.at, now),
        ruleId=rule.id,
        link=Link(label=rule.source.label, url=rule.source.url),
    )


def sort_actions(actions: Sequence[Action]) -> list[Action]:
    """Most urgent first; within the same urgency, earliest deadline first, undated last."""

    def key(a: Action) -> tuple[int, int, float]:
        stamp = parse_iso(a.deadline).timestamp() if a.deadline else 0.0
        return (URGENCY_RANK[a.urgency], 0 if a.deadline else 1, stamp)

    return sorted(actions, key=key)
