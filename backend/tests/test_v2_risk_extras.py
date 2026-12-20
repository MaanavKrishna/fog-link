"""Flight statements (fog at both ends, CAT III, fog days, airline fog-season record, rules), later trains for a
high-risk leg, and the one risk sentence in the spoken summary."""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from foglink.api.v2 import deps_for
from foglink.data import DataSet
from foglink.engine.timeutil import IST
from foglink.service import Services
from foglink.v2.assess import assess
from foglink.v2.flightfacts import flight_facts
from foglink.v2.model import Alternatives, FlightLegInput, Journey, TimeRange, TrainAlternative, TrainLegInput

sys.path.insert(0, str(Path(__file__).parent))
import test_v2_itinerary as itin

DATA_OUT = Path(__file__).resolve().parents[2] / "data" / "out"


@pytest.fixture(scope="module")
def real() -> DataSet:
    if not (DATA_OUT / "airports.json").exists():
        pytest.skip("data/out not present")
    return DataSet(DATA_OUT, Path(__file__).parent / "data")


def test_flight_facts_amritsar_to_delhi(real: DataSet) -> None:
    leg = FlightLegInput("l5", "6E 584", "ATQ", "DEL", "2027-01-17")
    facts = flight_facts(leg, real, [], "en")
    texts = [f.text for f in facts]
    assert (
        "Delhi has a runway certified for low-visibility (CAT III) landings; whether your flight can use it depends "
        "on the aircraft and crew, which we cannot see." in texts
    )
    assert any(t.startswith("Fog below 550 m on 94 of 189 winter days at Delhi (10 Dec to 10 Feb") for t in texts)
    assert any("6E flights at Delhi were on time 65.4% in the fog months 2026-01 to 2026-02" in t for t in texts)
    rules = [f for f in facts if f.kind == "if-it-happens"]
    assert [f.ruleId for f in rules] == [
        "flight-delay-6h",
        "flight-cancel-refund",
    ]  # no meals or hotel: not owed in fog
    assert not any("Meals" in f.text or "meal" in f.text for f in facts)
    assert all(f.label for f in facts) and all(f.source is not None for f in facts if f.kind != "if-it-happens")


def test_flight_facts_agra_has_no_cat3_claim_beyond_the_source(real: DataSet) -> None:
    leg = FlightLegInput("l2", "6E 941", "BLR", "AGR", "2027-01-09")
    landing = [f for f in flight_facts(leg, real, [], "hi") if f.kind == "landing"]
    assert len(landing) == 1 and landing[0].airport == "AGR" and "CAT III" in landing[0].text
    en = [f.text for f in flight_facts(leg, real, [], "en") if f.kind == "landing"]
    assert en == [
        "No runway at Agra is on the official low-visibility (CAT III) list; in thick fog arrivals wait or divert."
    ]


def test_spoken_summary_says_the_top_risk_as_a_count(make_services: Callable[..., Services]) -> None:
    a = itin._risk_run(make_services)
    # The move's check line replaces the bare risk sentence: what to do about the 11905 cancellation risk.
    assert "Before you set out, check that 11905" in a.spoken.en
    assert "निकलने से पहले देख लें कि 11905" in a.spoken.hi
    assert a.spoken.en.count("Before you set out") == 1


def test_high_cancellation_offers_three_later_trains(
    make_services: Callable[..., Services], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Any, ...]] = []

    def fake(
        rail: Any,
        origin: str,
        dest: str,
        day: Any,
        after: datetime,
        need: Any,
        leg_id: Any,
        client: Any,
        use_live: bool = True,
        reasons: Any = None,
    ) -> Alternatives:
        calls.append((origin, dest, after, use_live))
        tr = TimeRange(
            "2027-01-09T21:00:00+05:30", "2027-01-09T21:00:00+05:30", "2027-01-09T21:10:00+05:30", "schedule"
        )
        return Alternatives(
            leg_id,
            [
                TrainAlternative(n, origin, dest, tr, tr, None, None, leg_id or "", "schedule", None)
                for n in ("11905", "12013", "14681", "12904", "12497")
            ],
            [],
            [],
        )

    import foglink.v2.service as service

    monkeypatch.setattr(service, "alternatives", fake)
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST), train_key="test-key")
    services.data.stations  # noqa: B018 - load before the journey
    legs = [leg for leg in itin.parse(itin.ITINERARY).legs if isinstance(leg, TrainLegInput) and leg.number == "11905"]
    assert isinstance(legs[0], TrainLegInput) and legs[0].scheduledDep == "2027-01-09T19:10:00+05:30"
    a = assess(Journey(list(legs), 30, "en"), deps_for(services, None))
    assert a.risks and a.risks[0].kind == "cancellation" and a.risks[0].level == "high"
    assert a.alternatives is not None
    assert [t.number for t in a.alternatives.trains] == ["12013", "14681", "12904"]  # not 11905 itself, at most 3
    assert calls and calls[0][:2] == ("AGC", "CDG")


def test_arrival_airport_fog_hour_is_found() -> None:
    from types import SimpleNamespace

    from foglink.engine.contract import FogPoint
    from foglink.engine.timeutil import parse_iso
    from foglink.v2.assess import _airport_fog_kind

    af = SimpleNamespace(
        timeline=[
            FogPoint("2027-01-09T13:00:00+05:30", 300, "fog", "forecast"),
            FogPoint("2027-01-09T14:00:00+05:30", 4000, "clear", "forecast"),
        ]
    )
    assert _airport_fog_kind(af, parse_iso("2027-01-09T13:45:00+05:30")) == "forecast"  # type: ignore[arg-type]
    assert _airport_fog_kind(af, parse_iso("2027-01-09T14:10:00+05:30")) is None  # type: ignore[arg-type]
    assert _airport_fog_kind(None, parse_iso("2027-01-09T13:45:00+05:30")) is None


def _fp(p: float, method: str = "climatology") -> Any:
    from foglink.engine.contract import SourceRef
    from foglink.v2.model import FogProbability

    src = SourceRef("iem", "x", "https://example.org", "history")
    return FogProbability("2027-01-09T07:00:00+05:30", p, method, "history", None, None, "", "", src)  # type: ignore[arg-type]


def test_flight_band_levels() -> None:
    from foglink.v2.risks import flight_band

    high = flight_band(
        "f", "6E 941 (Bengaluru to Agra)", [("Bengaluru", True, None, None), ("Agra", False, "forecast", None)], "en"
    )
    assert high.level == "high" and high.label == "estimate" and "no runway there is on the official" in high.text
    assert high.text.endswith("Check with your airline before leaving.")
    medium = flight_band("f", "x", [("Delhi", True, "observed", None), ("Agra", False, None, None)], "en")
    assert medium.level == "medium" and "has a CAT III runway" in medium.text
    usual = flight_band("f", "x", [("Delhi", True, None, _fp(0.31)), ("Agra", False, None, _fp(0.1))], "en")
    assert usual.level == "medium" and usual.count is not None and usual.count.n == 3
    low = flight_band("f", "x", [("Chennai", False, None, _fp(0.02))], "hi")
    assert low.level == "low" and "एयरलाइन से पूछें" in low.text


def test_fog_items_drop_low_and_say_one_morning() -> None:
    from foglink.v2.risks import _fog_text, fog_risk

    assert fog_risk("l", False, _fp(0.02), "Chennai", "en") is None  # no "about 0 mornings in 10"
    assert fog_risk("l", False, _fp(0.15), "Kanpur", "en") is None  # low is not listed either
    assert _fog_text(_fp(0.12), "Kanpur", "en")[0].startswith("Fog below 550 m on about 1 morning in 10 at Kanpur")
    assert fog_risk("l", False, _fp(0.25), "Kanpur", "en") is not None


def test_low_trip_folds_and_has_one_summary_line(make_services: Callable[..., Services]) -> None:
    a = itin._risk_run(make_services)
    later = a.trips[1]
    assert later.risks and all(r.fold for r in later.risks)
    assert later.riskSummary == "12013: on time on 80 of 82 recorded runs; nothing unusual."
    assert a.risks and a.risks[0].fold is None and a.riskSummary is None


def test_flight_absorb_says_there_is_no_run_history(make_services: Callable[..., Services]) -> None:
    a = itin._risk_run(make_services)
    flight_change = next(h for h in a.handovers if h.toLegId == "l2")
    assert flight_change.absorbText is not None and flight_change.absorbText.endswith(
        "We have no run history for flights."
    )


def test_train_label_is_number_then_name() -> None:
    from types import SimpleNamespace

    from foglink.v2.assess import _label

    leg = TrainLegInput("l3", "11905", "AGC", "CDG", "2027-01-09")
    work = SimpleNamespace(name="Hoshiarpur Express")
    label = _label(leg, "en", lambda c, lg, m=None: c, {"l3": work})  # type: ignore[dict-item]
    assert label == "11905 Hoshiarpur Express (AGC to CDG)"


def test_far_date_uses_the_timetable_and_says_so(
    make_services: Callable[..., Services], monkeypatch: pytest.MonkeyPatch
) -> None:
    import foglink.v2.service as service

    seen: list[bool] = []

    def fake(
        rail: Any,
        origin: str,
        dest: str,
        day: Any,
        after: datetime,
        need: Any,
        leg_id: Any,
        client: Any,
        use_live: bool = True,
        reasons: Any = None,
    ) -> Alternatives:
        seen.append(use_live)
        at = "2027-01-09T22:30:00+05:30"
        tr = TimeRange(at, at, at, "schedule")
        return Alternatives(
            leg_id, [TrainAlternative("12497", origin, dest, tr, tr, None, None, "l3", "schedule", None)], [], []
        )

    monkeypatch.setattr(service, "alternatives", fake)
    services = make_services(now=datetime(2026, 12, 20, 13, 0, tzinfo=IST), train_key="test-key")
    legs = [leg for leg in itin.parse(itin.ITINERARY).legs if isinstance(leg, TrainLegInput) and leg.number == "11905"]
    a = assess(Journey(list(legs), 30, "en"), deps_for(services, None))
    assert seen and seen[0] is False  # 9 Jan is three weeks ahead: no live run yet
    assert a.alternatives is not None and a.alternatives.note is not None
    assert a.alternatives.note.startswith("Later trains from the timetable for 9 Jan (no live data that far ahead)")
    check = a.recommendedMove.check
    assert check is not None and check.legId == "l3" and check.ruleId == "train-cancelled"
    assert check.text.startswith("Before you set out, check that 11905")
    assert "if it is cancelled, take 12497 at 22:30" in check.text
    assert "If it is cancelled: Full refund, processed automatically for e-tickets." in check.text


def test_empty_alternatives_are_logged(
    make_services: Callable[..., Services], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import foglink.v2.service as service

    def empty(*args: Any, **kwargs: Any) -> Alternatives:
        if kwargs.get("reasons") is not None or len(args) > 9:
            reasons = kwargs.get("reasons", args[9] if len(args) > 9 else {})
            reasons["not-that-weekday"] = 4
        return Alternatives(None, [], [], [])

    monkeypatch.setattr(service, "alternatives", empty)
    services = make_services(now=datetime(2026, 12, 20, 13, 0, tzinfo=IST), train_key="test-key")
    legs = [leg for leg in itin.parse(itin.ITINERARY).legs if isinstance(leg, TrainLegInput) and leg.number == "11905"]
    with caplog.at_level("WARNING", logger="foglink.v2.assess"):
        a = assess(Journey(list(legs), 30, "en"), deps_for(services, None))
    assert a.alternatives is None
    assert any("risk-alternatives empty" in r.message and "not-that-weekday" in r.message for r in caplog.records)
    check = a.recommendedMove.check
    assert check is not None and "ask for the next train to CDG" in check.text  # stand-in data: no CDG name


def test_zero_fog_fact_never_says_zero(real: DataSet) -> None:
    from foglink.v2.model import RouteFogStop

    leg = FlightLegInput("l1", "6E 6815", "MAA", "BLR", "2027-01-09")
    stop = RouteFogStop.__new__(RouteFogStop)
    object.__setattr__(stop, "legId", "l1")
    object.__setattr__(stop, "code", "MAA")
    object.__setattr__(stop, "fogProbability", _fp(0.01))
    texts = [f.text for f in flight_facts(leg, real, [stop], "en")]
    assert "Fog is rare at Chennai at this hour in past winters." in texts
    assert not any("0 mornings" in t for t in texts)


def test_far_ahead_flight_says_no_forecast_exists() -> None:
    from foglink.v2.risks import flight_band

    far = flight_band("f", "6E 584 (Amritsar to Delhi)", [("Amritsar", True, None, None)], "en", covered=False)
    assert far.level == "low"
    assert far.text.startswith(
        "6E 584 (Amritsar to Delhi): fog is unusual at both ends at these hours at this time of year (past winters); "
        "no forecast exists this far ahead."
    )
    near = flight_band("f", "x", [("Delhi", True, None, None)], "en", covered=True)
    assert "no fog reported or forecast" in near.text


def test_only_direct_train_is_said_as_a_fact(
    make_services: Callable[..., Services], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import foglink.v2.service as service

    def only_itself(
        rail: Any,
        origin: str,
        dest: str,
        day: Any,
        after: datetime,
        need: Any,
        leg_id: Any,
        client: Any,
        use_live: bool = True,
        reasons: Any = None,
    ) -> Alternatives:
        at = "2027-01-09T19:10:00+05:30"
        tr = TimeRange(at, at, at, "schedule")
        same = TrainAlternative("11905", origin, dest, tr, tr, None, None, "l3", "schedule", None)
        return Alternatives(leg_id, [same], [], [])

    monkeypatch.setattr(service, "alternatives", only_itself)
    services = make_services(now=datetime(2026, 12, 20, 13, 0, tzinfo=IST), train_key="test-key")
    legs = [leg for leg in itin.parse(itin.ITINERARY).legs if isinstance(leg, TrainLegInput) and leg.number == "11905"]
    with caplog.at_level("WARNING", logger="foglink.v2.assess"):
        a = assess(Journey(list(legs), 30, "en"), deps_for(services, None))
    assert a.alternatives is not None and a.alternatives.trains == []
    assert a.alternatives.note == (
        "11905 is the only direct train from AGC to CDG. If it is cancelled you will need to change trains on the "
        "way; ask at the station"
    )
    check = a.recommendedMove.check
    assert check is not None and check.text.startswith("Before you set out, check that 11905")
    assert "is the only direct train" in check.text and "Full refund" in check.text
    assert any("same-train-only" in r.message for r in caplog.records)


@pytest.mark.parametrize(
    ("train", "runs_saturday"),
    [
        ({"runDays": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]}, True),
        ({"runDays": ["Mon", "Sat"]}, True),
        ({"runDays": ["MONDAY", "SATURDAY"]}, True),
        ({"runDays": ["mon", "tue"]}, False),
        ({"runningDaysBitmap": 127}, True),
        ({"runningDaysBitmap": 55}, True),  # mon, tue, wed, fri, sat
        ({"runningDaysBitmap": 23}, False),  # mon, tue, wed, fri
        ({}, True),
    ],
)
def test_running_days_any_spelling(train: dict[str, Any], runs_saturday: bool) -> None:
    from foglink.v2.service import _runs_on

    assert _runs_on(train, 5) is runs_saturday  # 9 Jan 2027 is a Saturday


def test_receiver_sees_the_risk_to_the_arrival(make_services: Callable[..., Services]) -> None:
    from foglink.v2.service import receiver_view

    a = itin._risk_run(make_services)  # trip 1 ends with 11905, cancelled on 3 of 14 recorded runs
    view = receiver_view("abc123", a, None, "en")
    assert view.risk is not None and view.risk.level == "high"
    assert "cancelled on 3 of its last 14 recorded runs" in view.risk.text

    services = make_services(now=datetime(2027, 1, 14, 20, 0, tzinfo=IST), train_key="test-key")
    legs = [leg for leg in itin.parse(itin.ITINERARY).legs if isinstance(leg, TrainLegInput) and leg.number == "12013"]
    low = assess(Journey(list(legs), 30, "hi"), deps_for(services, None))
    assert receiver_view("abc123", low, None, "hi").risk is None  # all low: nothing for the receiver


def test_trip_one_verdict_and_answers(make_services: Callable[..., Services]) -> None:
    from foglink.v2 import verdict as verdict_mod
    from foglink.v2.assess import namer

    a = itin._risk_run(make_services)
    v = a.verdict
    assert v is not None and v.level == "high"
    assert [x.key for x in v.answers] == ["will-it-run", "how-late", "changes", "leave", "fog"]
    run = v.answers[0]
    assert run.answer == "11905 was cancelled on 3 of its last 14 recorded runs" and run.level == "high"
    assert v.answers[1].answer == "11905: usually about 25 min late at CDG; worst recorded 256 min"
    assert v.answers[2].answer.startswith("Bengaluru is tight: 15 min to spare.")
    assert v.answers[3].answer == "Leave home by 6:25 am"
    # In tests 11905 cannot be read (no recorded schedule), so the cannot-assess text is the headline; the risk
    # headline itself, as it reads live:
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST), train_key="test-key")
    names = namer(deps_for(services, None), {})
    by_id = {leg.id: leg for leg in a.journey.legs}
    level, line = verdict_mod.headline(a.risks or [], by_id, a.handovers, names, "en")
    assert (level, line) == (
        "high",
        "One serious risk on this trip: 11905 was cancelled on 3 of its last 14 recorded runs.",
    )
    hi = verdict_mod.headline(a.risks or [], by_id, a.handovers, names, "hi")[1]
    assert hi == "इस यात्रा में एक गंभीर जोखिम: 11905 पिछली 14 दर्ज यात्राओं में से 3 में रद्द हुई।"
    assert a.trips is not None and a.trips[0].verdict == v


def test_later_trip_verdict_answers_from_history(make_services: Callable[..., Services]) -> None:
    a = itin._risk_run(make_services)
    v = a.trips[1].verdict
    assert v is not None and v.level == "low"
    assert v.headline == "This trip looks steady: nothing unusual in the recorded runs or the fog record."
    assert [x.key for x in v.answers] == ["will-it-run", "how-late", "leave"]
    assert v.answers[2].answer == "We give a leave time from Thu 14 Jan, when live train data opens"


def test_12230_verdict_and_spoken_order(services_12230: Any) -> None:
    a = services_12230
    v = a.verdict
    assert v.level == "medium"
    assert v.headline == "This trip should work, with 1 thing to watch: 12230 was late on 29 of 72 recorded runs."
    keys = [x.key for x in v.answers]
    assert keys == ["will-it-run", "how-late", "arrive", "leave"]
    assert v.answers[1].answer == "12230: running 47 min late now (live)" and v.answers[1].label == "live"
    # Latest widened by 44 min (0.25 x (204 - 30)) from 7:55: this train's recorded runs at LKO have a long tail.
    assert v.answers[2].answer == "Lucknow Charbagh between 7:27 am and 8:39 am, Sat 19 Dec"
    arrive = next(e for e in a.legs if e.kind == "train").arrive
    assert arrive is not None and arrive.latest == "2026-12-19T08:39:00+05:30"
    widen = [i for i in a.legs[0].inputs if i.kind == "history-spread"]
    assert widen and widen[0].text == (
        "Range widened by 44 min because this train's recorded runs vary widely here (worst 204 min)"
    )
    en = a.spoken.en
    assert en.startswith(v.headline)
    assert en.index("reach Lucknow Charbagh") < en.index("Leave home by") < en.index("These are estimates")
    before_caveat = en.split("These are estimates")[0]
    assert len(before_caveat.split()) <= 45


@pytest.fixture
def services_12230(make_services: Callable[..., Services]) -> Any:
    import test_v2_engine as eng

    services = make_services(now=eng.NOW, train_key="test-key")
    return assess(eng.journey(eng.MB_LKO), deps_for(services, None))


def test_track_record_one_run_is_one_check() -> None:
    from foglink.store.local import SqliteStore
    from foglink.v2 import track

    store = SqliteStore(":memory:")
    sched = "2026-12-19T06:40:00+05:30"
    said = [
        ("2026-12-19T00:14:00+05:30", "06:40", "07:29", "07:44"),
        ("2026-12-19T00:50:00+05:30", "06:40", "07:20", "07:35"),
        ("2026-12-19T01:30:00+05:30", "06:40", "07:29", "07:44"),
        ("2026-12-19T05:40:00+05:30", "06:40", "07:06", "07:29"),
        ("2026-12-19T06:30:00+05:30", "06:40", "07:40", "07:55"),
    ]
    for at, e, li, la in said:
        rng = TimeRange(
            f"2026-12-19T{e}:00+05:30", f"2026-12-19T{li}:00+05:30", f"2026-12-19T{la}:00+05:30", "estimate"
        )
        track.log_estimate(store, "12230", "LKO", sched, rng, datetime.fromisoformat(at))
    track.settle(store, "12230", "LKO", sched, datetime.fromisoformat("2026-12-19T08:15:00+05:30"))
    rec = track.summary(store, datetime.fromisoformat("2026-12-19T12:00:00+05:30"))
    assert (rec.total, rec.settled, rec.within, rec.misses) == (1, 1, 0, 1)
    (entry,) = rec.recent
    # The last estimate given at least 30 min before 06:40 (05:40), not the five repeats.
    assert entry.saidAt == "2026-12-19T05:40:00+05:30" and entry.estimatesGiven == 5
    assert entry.outcome == "late"
    assert entry.outsideMinutes == 46  # 08:15 against a latest of 07:29
    assert entry.lateVsScheduleMinutes == 95  # 08:15 against the timetable's 06:40
    assert entry.errorMinutes == 69  # 08:15 against our likely 07:06
    assert rec.medianOutsideMinutes == 46


def test_track_record_uses_the_first_estimate_when_none_was_early() -> None:
    from foglink.store.local import SqliteStore
    from foglink.v2 import track

    store = SqliteStore(":memory:")
    sched = "2026-12-19T06:40:00+05:30"
    for at, la in (("2026-12-19T06:20:00+05:30", "07:00"), ("2026-12-19T06:55:00+05:30", "07:20")):
        rng = TimeRange(sched, "2026-12-19T06:50:00+05:30", f"2026-12-19T{la}:00+05:30", "estimate")
        track.log_estimate(store, "12230", "LKO", sched, rng, datetime.fromisoformat(at))
    rec = track.summary(store, datetime.fromisoformat("2026-12-19T12:00:00+05:30"))
    assert rec.total == 1 and rec.recent[0].saidAt == "2026-12-19T06:20:00+05:30"


def test_history_widen_share_cap_and_minimum_runs() -> None:
    from foglink.v2.model import HistoryStop
    from foglink.v2.risks import history_widen

    assert history_widen(HistoryStop("CDG", "arrival", 43, 90, 25, 256, "")) == 58  # 0.25 x 231
    assert history_widen(HistoryStop("X", "arrival", 10, 90, 10, 600, "")) == 60  # capped
    assert history_widen(HistoryStop("X", "arrival", 5, 9, 10, 300, "")) == 0  # fewer than 10 runs
    assert history_widen(HistoryStop("ASR", "arrival", 80, 82, -15, 71, "")) == 18  # early on average: gap from 0
    assert history_widen(None) == 0


def test_track_record_marks_old_unsettled_runs_unchecked() -> None:
    from foglink.store.local import SqliteStore
    from foglink.v2 import track

    store = SqliteStore(":memory:")
    sched = "2026-12-19T07:00:00+05:30"
    rng = TimeRange(sched, "2026-12-19T07:29:00+05:30", "2026-12-19T08:13:00+05:30", "estimate")
    track.log_estimate(store, "12230", "LKO", sched, rng, datetime.fromisoformat("2026-12-19T00:57:00+05:30"))
    soon = track.summary(store, datetime.fromisoformat("2026-12-19T20:00:00+05:30"))
    assert soon.recent[0].outcome == "pending"
    later = track.summary(store, datetime.fromisoformat("2026-12-20T08:00:00+05:30"))
    assert later.recent[0].outcome == "unchecked" and later.settled == 0 and later.misses == 0
    assert "widened using each train's recorded runs" in later.note
