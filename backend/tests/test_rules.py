from dataclasses import replace

import pytest
from conftest import leg

from foglink.data import DataSet
from foglink.engine.contract import Action, Connection, Deadline, Leg, LegStatus, Rule
from foglink.engine.rules import LegContext, compute_deadline, evaluate_rules, sort_actions, trigger_state, urgency_for
from foglink.engine.timeutil import parse_iso

TRAIN = leg("t", "train", "12230", "LKO", "NDLS", "2026-12-17T22:00:00+05:30", "2026-12-18T06:30:00+05:30")
FLIGHT = leg("f", "flight", "6E 826", "DEL", "BLR", "2026-12-18T09:30:00+05:30", "2026-12-18T12:25:00+05:30")


def status(
    leg_id: str, state: str = "delayed", delay: int | None = None, dep: str | None = None, arr: str | None = None
) -> LegStatus:
    return LegStatus(leg_id, "live", state, delay, dep, arr, None)  # type: ignore[arg-type]


def ctx(
    leg: Leg,
    st: LegStatus | None = None,
    next_leg: Leg | None = None,
    outgoing: Connection | None = None,
    incoming: Connection | None = None,
) -> LegContext:
    return LegContext(leg=leg, status=st, next_leg=next_leg, outgoing=outgoing, incoming=incoming)


def rule(dataset: DataSet, rule_id: str) -> Rule:
    return next(r for r in dataset.rules if r.id == rule_id)


def conn(verdict: str) -> Connection:
    return Connection("t", "x", verdict, 0, 30, [])  # type: ignore[arg-type]


# ---------- triggers ----------


@pytest.mark.parametrize(("delay", "expected"), [(None, "if-it-happens"), (180, "if-it-happens"), (181, "now")])
def test_train_late_over_three_hours(delay: int | None, expected: str) -> None:
    assert trigger_state("train-late-over-3h", ctx(TRAIN, status("t", delay=delay))) == expected


def test_missed_connection_needs_linked_tickets() -> None:
    nxt = leg("x", "train", "2", "NDLS", "ASR", "2026-12-18T07:00:00+05:30", "2026-12-18T13:00:00+05:30")
    assert trigger_state("train-missed-connection", ctx(TRAIN, next_leg=nxt, outgoing=conn("risky"))) is None
    linked = replace(nxt, linkedToPrevious=True)
    assert trigger_state("train-missed-connection", ctx(TRAIN, next_leg=linked, outgoing=conn("risky"))) == "now"
    assert (
        trigger_state("train-missed-connection", ctx(TRAIN, next_leg=linked, outgoing=conn("tight"))) == "if-it-happens"
    )


@pytest.mark.parametrize(
    ("dep", "delay", "expected"),
    [
        ("2026-12-18T21:00:00+05:30", 361, "now"),  # night departure: over 6 h
        ("2026-12-18T02:59:00+05:30", 361, "now"),
        ("2026-12-18T03:00:00+05:30", 361, "if-it-happens"),  # day departure needs over 24 h
        ("2026-12-18T09:30:00+05:30", 1441, "now"),
        ("2026-12-18T21:00:00+05:30", 360, "if-it-happens"),
    ],
)
def test_hotel_trigger_follows_para_3_4_3(dep: str, delay: int, expected: str) -> None:
    flight = replace(FLIGHT, scheduledDep=dep)
    assert trigger_state("flight-delayed-hotel", ctx(flight, status("f", delay=delay))) == expected


def test_flight_triggers() -> None:
    # 6E 826 is blocked at 2 h 55 min, so DGCA's meal threshold is 3 h (para 3.4.1).
    assert trigger_state("flight-delayed-2h", ctx(FLIGHT, status("f", delay=180))) == "now"
    assert trigger_state("flight-delayed-2h", ctx(FLIGHT, status("f", delay=179))) == "if-it-happens"
    short = replace(FLIGHT, scheduledArr="2026-12-18T11:00:00+05:30")  # 1 h 30 min block
    assert trigger_state("flight-delayed-2h", ctx(short, status("f", delay=120))) == "now"
    long = replace(FLIGHT, scheduledArr="2026-12-18T15:00:00+05:30")  # 5 h 30 min block
    assert trigger_state("flight-delayed-2h", ctx(long, status("f", delay=239))) == "if-it-happens"
    assert trigger_state("flight-delayed-over-6h", ctx(FLIGHT, status("f", delay=361))) == "now"
    assert trigger_state("flight-cancelled", ctx(FLIGHT, status("f", state="cancelled"))) == "now"
    assert trigger_state("missed-onward-flight", ctx(FLIGHT)) is None
    assert trigger_state("missed-onward-flight", ctx(FLIGHT, incoming=conn("risky"))) == "now"
    assert trigger_state("user-cancels", ctx(TRAIN, status("t", state="cancelled"))) == "if-it-happens"
    assert trigger_state(None, ctx(TRAIN)) == "if-it-happens"


# ---------- deadlines ----------


def test_tdr_deadline_uses_live_departure(dataset: DataSet) -> None:
    r = rule(dataset, "train-late-3h")
    late = status("t", delay=200, dep="2026-12-18T01:20:00+05:30")
    dl = compute_deadline(r, ctx(TRAIN, late), ctx(TRAIN, late))
    assert dl.at == parse_iso("2026-12-18T01:20:00+05:30") and not dl.estimated


def test_deadline_falls_back_to_schedule_and_says_so(dataset: DataSet) -> None:
    r = rule(dataset, "train-late-3h")
    dl = compute_deadline(r, ctx(TRAIN), ctx(TRAIN))
    assert dl.at == parse_iso("2026-12-17T22:00:00+05:30") and dl.estimated


def test_within_deadline_crosses_midnight(dataset: DataSet) -> None:
    r = rule(dataset, "train-missed-connection")  # within 180 min of the first train's actual arrival
    first = ctx(TRAIN, status("t", delay=100, arr="2026-12-17T22:30:00+05:30"))
    dl = compute_deadline(r, first, first)
    assert dl.at == parse_iso("2026-12-18T01:30:00+05:30")


def test_before_deadline_with_offset_in_another_zone(dataset: DataSet) -> None:
    r = rule(dataset, "train-cancel-rac-waitlist")  # 30 min before scheduled departure
    utc_leg = replace(TRAIN, scheduledDep="2026-12-17T18:15:00Z")  # 23:45 IST
    dl = compute_deadline(r, ctx(utc_leg), ctx(utc_leg))
    assert dl.at == parse_iso("2026-12-17T23:15:00+05:30")


def test_no_deadline_rule() -> None:
    r = Rule("x", "flight", "s", "e", "a", Deadline("none"), "settled", "q", None)  # type: ignore[arg-type]
    assert compute_deadline(r, ctx(FLIGHT), ctx(FLIGHT)).at is None


# ---------- evaluation ----------

NOW = parse_iso("2026-12-17T23:00:00+05:30")


def test_late_train_produces_an_unsettled_action_with_caveat(dataset: DataSet) -> None:
    late = status("t", delay=200, dep="2026-12-18T01:20:00+05:30", arr="2026-12-18T09:50:00+05:30")
    result = evaluate_rules([ctx(TRAIN, late)], dataset.rules, NOW)
    action = next(a for a in result.actions if a.ruleId == "train-late-3h")
    assert action.urgency == "now"  # 2 h 20 min left
    assert action.deadline == "2026-12-18T01:20:00+05:30"
    assert "Unsettled:" in action.detail and "confirm on IRCTC" in action.detail
    assert action.link is not None and action.link.url.startswith("https://contents.irctc.co.in")
    right = next(r for r in result.rights if r.rule.id == "train-late-3h")
    assert (right.applies, right.legId) == ("now", "t")


def test_rights_only_for_matching_mode(dataset: DataSet) -> None:
    result = evaluate_rules([ctx(TRAIN)], dataset.rules, NOW)
    assert {r.rule.mode for r in result.rights} == {"train"}
    assert all(r.applies == "if-it-happens" for r in result.rights)
    assert result.actions == []


def test_passed_deadline_is_info_and_says_it_passed(dataset: DataSet) -> None:
    early = replace(TRAIN, scheduledDep="2026-12-17T18:00:00+05:30")
    late = status("t", delay=200, dep="2026-12-17T21:20:00+05:30")  # left 200 min late, before NOW
    result = evaluate_rules([ctx(early, late)], dataset.rules, NOW)
    action = next(a for a in result.actions if a.ruleId == "train-late-3h")
    assert action.urgency == "info"
    assert "passed" in action.detail


def test_missing_status_and_empty_inputs(dataset: DataSet) -> None:
    assert evaluate_rules([], dataset.rules, NOW).rights == []
    assert evaluate_rules([ctx(TRAIN)], [], NOW).rights == []


@pytest.mark.parametrize(
    ("deadline", "urgency"),
    [
        (None, "info"),
        ("2026-12-17T22:59:00+05:30", "info"),
        ("2026-12-18T02:00:00+05:30", "now"),
        ("2026-12-18T02:01:00+05:30", "soon"),
        ("2026-12-18T23:00:00+05:30", "soon"),
        ("2026-12-18T23:01:00+05:30", "later"),
    ],
)
def test_urgency_bands(deadline: str | None, urgency: str) -> None:
    assert urgency_for(parse_iso(deadline) if deadline else None, NOW) == urgency


def test_actions_sort_by_urgency_then_deadline() -> None:
    actions = [
        Action("c", "c", "", None, "info"),
        Action("b", "b", "", "2026-12-18T01:00:00+05:30", "now"),
        Action("a", "a", "", "2026-12-17T19:30:00Z", "now"),  # 01:00 IST, given in UTC: same instant as b
        Action("d", "d", "", "2026-12-18T00:30:00+05:30", "now"),
        Action("e", "e", "", None, "now"),
    ]
    assert [a.id for a in sort_actions(actions)] == ["d", "b", "a", "e", "c"]


def test_trigger_uses_boarding_delay_not_arrival_delay() -> None:
    # Left on time, running 200 min late at the far end: the 3-hour refund rule is about the boarding station.
    on_time_start = status("t", delay=200, dep="2026-12-17T22:00:00+05:30", arr="2026-12-18T09:50:00+05:30")
    assert trigger_state("train-late-over-3h", ctx(TRAIN, on_time_start)) == "if-it-happens"


def test_schedule_status_is_not_evidence() -> None:
    sched = LegStatus("t", "schedule", "cancelled", 500, "2026-12-18T07:00:00+05:30", None, None)
    assert trigger_state("train-cancelled", ctx(TRAIN, sched)) == "if-it-happens"
    assert trigger_state("train-late-over-3h", ctx(TRAIN, sched)) == "if-it-happens"


def test_deadline_from_schedule_status_is_marked_estimated(dataset: DataSet) -> None:
    sched = LegStatus("t", "schedule", "unknown", None, TRAIN.scheduledDep, TRAIN.scheduledArr, None)
    dl = compute_deadline(rule(dataset, "train-late-3h"), ctx(TRAIN, sched), ctx(TRAIN, sched))
    assert dl.estimated
