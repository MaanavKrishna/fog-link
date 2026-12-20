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
