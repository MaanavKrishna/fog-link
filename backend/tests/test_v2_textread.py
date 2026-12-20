"""The text-model reader with a fake client: the model only reads; code validates; rules answer on any doubt."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from foglink.store.local import SqliteStore
from foglink.v2.model import AppointmentLegInput, FlightLegInput, TrainLegInput
from foglink.v2.textread import NOTE_DIFFER, choose, read_with_model, reader_from_env, token_budget

sys.path.insert(0, str(Path(__file__).parent))
import test_v2_itinerary as itin
import test_v2_parse as tp

TODAY = date(2026, 12, 20)


class Fake:
    def __init__(self, answer: Any, tokens: int = 400, fail: Exception | None = None) -> None:
        self.answer, self.tokens, self.fail = answer, tokens, fail
        self.prompts: list[str] = []

    def read(self, system: str, prompt: str) -> tuple[str, int]:
        self.prompts.append(system + prompt)
        if self.fail is not None:
            raise self.fail
        return (self.answer if isinstance(self.answer, str) else json.dumps(self.answer)), self.tokens


ITIN_ANSWER = {
    "legs": [
        {
            "mode": "flight",
            "number": "6E 6815",
            "fromCode": "MAA",
            "toCode": "BLR",
            "date": "2027-01-09",
            "depart": "08:55",
            "arrive": "10:05",
            "arriveDayOffset": 0,
        },
        {
            "mode": "flight",
            "number": "6E941",
            "fromName": "Bengaluru",
            "toName": "Agra",
            "date": "2027-01-09",
            "depart": "11:05",
            "arrive": "13:45",
        },
        {
            "mode": "train",
            "number": "11905",
            "fromCode": "AGC",
            "toCode": "CDG",
            "date": "2027-01-09",
            "depart": "19:10",
            "arrive": "03:13",
            "arriveDayOffset": 1,
        },
    ],
    "mustBeAt": None,
    "homeMinutes": None,
}


def read(fake: Fake, text: str = itin.ITINERARY, stations: Any = None, airports: Any = None, budget: Any = None) -> Any:
    return read_with_model(
        text, TODAY, stations or itin.STATIONS, airports or itin.AIRPORTS, fake, budget, "client-1", "en"
    )


def test_good_json_is_validated_and_used() -> None:
    r = read(Fake(ITIN_ANSWER))
    assert r is not None and r.readBy == "text-model"
    assert [(type(leg).__name__, leg.number, leg.from_, leg.to) for leg in r.legs] == [
        ("FlightLegInput", "6E 6815", "MAA", "BLR"),
        ("FlightLegInput", "6E 941", "BLR", "AGR"),  # name resolved by the place lookup; number normalised
        ("TrainLegInput", "11905", "AGC", "CDG"),
    ]
    train = r.legs[2]
    assert isinstance(train, TrainLegInput) and train.scheduledArr == "2027-01-10T03:13:00+05:30"


def test_malformed_json_falls_back() -> None:
    assert read(Fake("Sure! Here are your legs: [oops")) is None


def test_one_invalid_leg_rejects_the_reading() -> None:
    bad = json.loads(json.dumps(ITIN_ANSWER))
    bad["legs"][2]["number"] = "1190"  # not a 5-digit train number
    assert read(Fake(bad)) is None
    bad["legs"][2]["number"] = "11905"
    bad["legs"][2]["date"] = "2027-03-30"  # outside the window
    assert read(Fake(bad)) is None
    bad["legs"][2]["date"] = "2027-01-09"
    bad["legs"][2]["toCode"] = "ZZZ"  # not a station, no name
    assert read(Fake(bad)) is None


def test_timeout_or_error_falls_back() -> None:
    assert read(Fake(ITIN_ANSWER, fail=TimeoutError("read timeout"))) is None


def test_token_cap_reached_means_rules_only() -> None:
    store = SqliteStore(":memory:")
    budget = token_budget(store)
    budget.spend(budget.daily - 100, None)  # the day's allowance nearly used by others
    fake = Fake(ITIN_ANSWER)
    assert read(fake, budget=budget) is None and fake.prompts == []  # no call at all
    fresh = token_budget(SqliteStore(":memory:"))
    assert read(Fake(ITIN_ANSWER, tokens=1234), budget=fresh) is not None
    assert fresh.remaining("client-1") == fresh.per_client_daily - 1234  # type: ignore[operator]


def test_personal_details_never_reach_the_model() -> None:
    fake = Fake({"legs": []})
    read_with_model(tp.INDIGO_EMAIL, date(2026, 12, 19), tp.STATIONS, tp.AIRPORTS, fake, None, None)
    sent = fake.prompts[0]
    for secret in ("Priya", "Sharma", "X7K9QZ", "98765", "priya.sharma@example.com"):
        assert secret not in sent
    fake2 = Fake({"legs": []})
    read_with_model(tp.IRCTC_SMS, date(2026, 12, 19), tp.STATIONS, tp.AIRPORTS, fake2, None, None)
    assert (
        "2345678901" not in fake2.prompts[0] and "RAVI" not in fake2.prompts[0] and "9812345678" not in fake2.prompts[0]
    )


def test_hinglish_sentence_with_an_exam() -> None:
    answer = {
        "legs": [
            {
                "mode": "train",
                "number": "12230",
                "fromName": "Moradabad",
                "toName": "Lucknow",
                "date": "2026-12-21",
                "depart": "",
                "arrive": "",
            }
        ],
        "mustBeAt": {"place": "Exam centre", "time": "10:00", "date": "2026-12-21"},
    }
    r = read_with_model(
        "kal subah 12230 se Moradabad se Lucknow, 10 baje exam hai",
        TODAY,
        tp.STATIONS,
        tp.AIRPORTS,
        Fake(answer),
        None,
        None,
    )
    assert r is not None
    train, exam = r.legs
    assert isinstance(train, TrainLegInput) and (train.from_, train.to, train.date) == ("MB", "LKO", "2026-12-21")
    assert isinstance(exam, AppointmentLegInput) and exam.by == "2026-12-21T10:00:00+05:30"


def test_rules_answer_when_no_model_and_disagreement_is_noted() -> None:
    rules = itin.parse(itin.ITINERARY)
    assert choose(None, rules, lambda n: True, lambda n, d: True).readBy == "rules"
    model = read(Fake(ITIN_ANSWER))
    assert model is not None
    # The model found 3 legs, the rules 6: the numbers differ. Both check equally against the (empty) schedule here,
    # so the model's reading is kept, with a note on each leg the other reading did not have.
    picked = choose(model, itin.parse(itin.ITINERARY), lambda n: False, lambda n, d: False)
    assert picked.readBy == "text-model"
    other = choose(read(Fake(ITIN_ANSWER)), itin.parse(itin.ITINERARY), lambda n: True, lambda n, d: True)
    assert other.readBy == "rules"  # the rules found more numbers that the schedule knows
    assert any(n == NOTE_DIFFER["en"].format(number="12013") for n in other.notes)


def test_reader_is_off_unless_configured() -> None:
    assert reader_from_env({}) is None
    on = reader_from_env({"BEDROCK_MODEL_ID": "apac.amazon.nova-lite-v1:0", "AWS_REGION": "ap-south-1"})
    assert on is not None and on.model_id == "apac.amazon.nova-lite-v1:0"


def test_flight_number_shapes() -> None:
    ans = {"legs": [{"mode": "flight", "number": "6e-584", "fromCode": "ATQ", "toCode": "DEL", "date": "2027-01-17"}]}
    r = read(Fake(ans))
    assert r is not None and isinstance(r.legs[0], FlightLegInput) and r.legs[0].number == "6E 584"


# ---------------------------------------------------------------- real model outputs (Nova Lite, 20 Dec 2026)

A_TEXT = "kal subah 12230 se Moradabad se Lucknow jaana hai, 10 baje exam hai"
B_TEXT = (
    "hey so im flying indigo 6E 584 from amritsar to delhi on the 17th of jan morning 8:50, lands 10:05, then same "
    "day 6E 6115 delhi to chennai at 1pm reaching 3:50pm"
)
# Raw answers seen from apac.amazon.nova-lite-v1:0 with the first prompt and the current one (code fences included).
A_OLD = """```json
{"legs": [{"mode": "train", "number": "12230", "fromCode": "MB", "fromName": "Moradabad", "toCode": "LKO",
"toName": "Lucknow", "date": "2026-12-21", "depart": "12:00", "arrive": "10:00", "arriveDayOffset": -1}],
"mustBeAt": {"place": "", "time": "10:00", "date": "2026-12-21"}, "homeMinutes": null}
```"""
A_NEW = """{"legs": [{"mode": "train", "number": "12230", "fromCode": "MOR", "fromName": "Moradabad", "toCode": "LKO",
"toName": "Lucknow", "date": "2026-12-21", "depart": "10:00", "arrive": "null", "arriveDayOffset": 0}],
"mustBeAt": {"place": "exam", "time": "10:00", "date": "2026-12-21"}, "homeMinutes": null}"""
B_OLD = """```json
{"legs": [{"mode": "flight", "number": "6E 584", "fromCode": "Amritsar", "fromName": "Amritsar", "toCode": "Delhi",
"toName": "Delhi", "date": "2026-01-17", "depart": "08:50", "arrive": "10:05", "arriveDayOffset": 0},
{"mode": "flight", "number": "6E 6115", "fromCode": "Delhi", "fromName": "Delhi", "toCode": "Chennai",
"toName": "Chennai", "date": "2026-01-17", "depart": "13:00", "arrive": "15:50", "arriveDayOffset": 0}],
"mustBeAt": null, "homeMinutes": null}
```"""


def _a(answer: str) -> Any:
    return read_with_model(A_TEXT, TODAY, tp.STATIONS, tp.AIRPORTS, Fake(answer), None, None)


def test_real_a_answers_give_the_train_and_the_exam_never_the_exam_as_departure() -> None:
    for answer in (A_OLD, A_NEW):
        r = _a(answer)
        assert r is not None and r.readBy == "text-model"
        train, exam = r.legs
        assert isinstance(train, TrainLegInput)
        assert (train.number, train.from_, train.to, train.date) == ("12230", "MB", "LKO", "2026-12-21")
        assert train.scheduledDep is None and train.scheduledArr is None  # the timetable fills the times
        assert isinstance(exam, AppointmentLegInput) and exam.what == "exam"
        assert exam.by == "2026-12-21T10:00:00+05:30" and exam.place == "LKO"


def test_real_b_answer_with_last_years_date_and_city_names() -> None:
    r = read_with_model(B_TEXT, TODAY, itin.STATIONS, itin.AIRPORTS, Fake(B_OLD), None, None)
    assert r is not None
    got = [(leg.number, leg.from_, leg.to, leg.date, leg.scheduledDep, leg.scheduledArr) for leg in r.legs]  # type: ignore[union-attr]
    assert got == [
        ("6E 584", "ATQ", "DEL", "2027-01-17", "2027-01-17T08:50:00+05:30", "2027-01-17T10:05:00+05:30"),
        ("6E 6115", "DEL", "MAA", "2027-01-17", "2027-01-17T13:00:00+05:30", "2027-01-17T15:50:00+05:30"),
    ]


def test_invented_times_are_dropped() -> None:
    ans = {
        "legs": [
            {
                "mode": "train",
                "number": "12230",
                "fromName": "Moradabad",
                "toName": "Lucknow",
                "date": "2026-12-21",
                "depart": "00:00",
                "arrive": "06:40",
            }
        ]
    }
    r = read_with_model("12230 Moradabad to Lucknow tomorrow", TODAY, tp.STATIONS, tp.AIRPORTS, Fake(ans), None, None)
    assert r is not None and isinstance(r.legs[0], TrainLegInput)
    assert r.legs[0].scheduledDep is None and r.legs[0].scheduledArr is None


def test_prompt_carries_today_and_tomorrow_in_ist() -> None:
    from foglink.v2.textread import build_prompt

    p = build_prompt("kal subah 12230", TODAY)
    assert "Today is Sunday 2026-12-20 in India (IST). Tomorrow (kal) is Monday 2026-12-21." in p


def test_rules_read_a_and_b_correctly_without_the_model() -> None:
    from foglink.v2.parse import parse_text

    a = parse_text(A_TEXT, TODAY, tp.STATIONS, tp.AIRPORTS)
    train, exam = a.legs
    assert isinstance(train, TrainLegInput) and train.scheduledDep is None  # 10 baje is the exam, not the train
    assert isinstance(exam, AppointmentLegInput) and exam.what == "exam" and exam.by.endswith("T10:00:00+05:30")
    b = parse_text(B_TEXT, TODAY, itin.STATIONS, itin.AIRPORTS)
    assert [(leg.date, leg.scheduledDep) for leg in b.legs] == [  # type: ignore[union-attr]
        ("2027-01-17", "2027-01-17T08:50:00+05:30"),
        ("2027-01-17", "2027-01-17T13:00:00+05:30"),
    ]


HI_TEXT = "परसों 12004 से लखनऊ से नई दिल्ली जाना है, शाम 5 बजे मीटिंग है"
# Raw answer from apac.amazon.nova-lite-v1:0 (20 Dec 2026): it invented 12:00 and copied the meeting as the arrival.
HI_RAW = """```json
{"legs": [{"mode": "train", "number": "12004", "fromCode": "LKO", "fromName": "Lucknow", "toCode": "NDLS",
"toName": "New Delhi", "date": "2026-12-22", "depart": "12:00", "arrive": "17:00", "arriveDayOffset": 1}],
"mustBeAt": {"place": "", "time": "17:00", "date": "2026-12-22"}, "homeMinutes": null}
```"""


def test_hindi_meeting_is_an_appointment_by_17_00_with_names_filled() -> None:
    from foglink.engine.contract import Station
    from foglink.v2.textread import fill_names

    stations = {
        **tp.STATIONS,
        "LKO": Station("LKO", "Lucknow Charbagh", 26.83, 80.92, "LKO", nameHi="लखनऊ चारबाग़"),
        "NDLS": Station("NDLS", "New Delhi", 28.64, 77.22, "DEL", nameHi="नई दिल्ली"),
    }
    r = read_with_model(HI_TEXT, TODAY, stations, tp.AIRPORTS, Fake(HI_RAW), None, None, "hi")
    assert r is not None
    train, meeting = r.legs
    assert isinstance(train, TrainLegInput) and (train.from_, train.to, train.date) == ("LKO", "NDLS", "2026-12-22")
    assert train.scheduledDep is None and train.scheduledArr is None  # 12:00 invented, 17:00 is the meeting
    assert isinstance(meeting, AppointmentLegInput)
    assert meeting.by == "2026-12-22T17:00:00+05:30" and meeting.place == "NDLS" and meeting.what == "event"
    fill_names(r, stations, tp.AIRPORTS)
    assert (train.fromName, train.toName, train.fromNameHi, train.toNameHi) == (
        "Lucknow Charbagh",
        "New Delhi",
        "लखनऊ चारबाग़",
        "नई दिल्ली",
    )
    # The rules read the same sentence the same way: शाम 5 बजे मीटिंग is the meeting, not the train's departure.
    from foglink.v2.parse import parse_text

    rules = parse_text(HI_TEXT, TODAY, stations, tp.AIRPORTS, "hi")
    assert isinstance(rules.legs[0], TrainLegInput) and rules.legs[0].scheduledDep is None
    assert isinstance(rules.legs[1], AppointmentLegInput) and rules.legs[1].by == "2026-12-22T17:00:00+05:30"


def test_model_read_legs_get_names_like_rule_read_legs() -> None:
    from foglink.v2.textread import fill_names

    r = read(Fake(ITIN_ANSWER))
    assert r is not None
    fill_names(r, itin.STATIONS, itin.AIRPORTS)
    flight, _, train = r.legs
    assert isinstance(flight, FlightLegInput) and (flight.fromName, flight.toName) == ("Chennai", "Bengaluru")
    assert isinstance(train, TrainLegInput) and (train.fromName, train.toName) == (
        "Agra Cantonment",
        "Chandigarh Railway Station",
    )
