"""Tests for the booking message parser.

Every message below is an illustrative format written for these tests, not a copy of a real ticket.
PNRs, booking references and seat numbers are obviously fake; no real names or phone numbers appear.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from foglink.adapters.ticket import MissingFields, TicketParse, parse_ticket, parse_ticket_with_model
from foglink.engine.contract import to_json

TODAY = date(2026, 12, 17)

IRCTC_SMS = (
    "PNR:0000000001,TRN:12004,DOJ:19-12-26,CC,LKO-NDLS,DP:06:10,Boarding at LKO only,C3 45,Fare:1255,"
    "SC Fee:17.7+PG CHGS."
)

IRCTC_ETICKET = """PNR No: 0000000002
Train No./Name: 12230/LUCKNOW MAIL
Date of Journey: 19-Dec-2026
From: LUCKNOW NR (LKO)   To: NEW DELHI (NDLS)
Class: AC 3 Tier (3A)
Departure* 22:00 19-Dec-2026   Arrival* 06:55 20-Dec-2026
"""

INDIGO_EMAIL = """Your booking is confirmed. Booking reference: TEST01
Booked on 10 Dec 2026
6E 2135 | Sat, 20 Dec 2026 | Delhi (DEL) to Bengaluru (BLR) | 10:30 - 13:20 | Economy
"""

TRAIN_THEN_FLIGHT = """Flight: QP-1101 DEL to BOM, 20 Dec 2026, Departure 14:05, Arrival 16:20
Train: TRN 12004 From: LKO To: NDLS DOJ 20-12-2026 Dep:06:10
"""


def legs_summary(result: TicketParse) -> list[tuple[str, str, str, str, str, str, str]]:
    return [
        (leg.id, leg.mode, leg.number, leg.from_, leg.to, leg.scheduledDep, leg.scheduledArr) for leg in result.legs
    ]


# ---------------------------------------------------------------- trains


def test_irctc_sms_reads_train_and_lists_missing_arrival() -> None:
    result = parse_ticket(IRCTC_SMS, TODAY)
    assert legs_summary(result) == [("leg-1", "train", "12004", "LKO", "NDLS", "2026-12-19T06:10:00+05:30", "")]
    assert result.legs[0].classOrFare == "CC"
    assert result.missing == [MissingFields("leg-1", ["scheduledArr"])]
    assert result.confidence == "low"


def test_irctc_eticket_reads_names_class_and_both_times() -> None:
    result = parse_ticket(IRCTC_ETICKET, TODAY)
    leg = result.legs[0]
    assert (leg.number, leg.name, leg.from_, leg.to, leg.classOrFare) == ("12230", "LUCKNOW MAIL", "LKO", "NDLS", "3A")
    assert leg.scheduledDep == "2026-12-19T22:00:00+05:30"
    assert leg.scheduledArr == "2026-12-20T06:55:00+05:30"
    assert result.missing == []
    assert result.confidence == "high"


def test_train_arrival_without_date_is_inferred_but_flagged() -> None:
    result = parse_ticket("Train No 12004 From: LKO To: NDLS DOJ 19-12-26 Dep 22:40 Arr 07:15", TODAY)
    assert result.legs[0].scheduledArr == "2026-12-20T07:15:00+05:30"
    assert result.confidence == "low"
    assert any("arrival date is not stated" in note for note in result.notes)


# ---------------------------------------------------------------- flights


def test_indigo_email_ignores_booking_date_and_reads_time_range() -> None:
    result = parse_ticket(INDIGO_EMAIL, TODAY)
    assert legs_summary(result) == [
        ("leg-1", "flight", "6E 2135", "DEL", "BLR", "2026-12-20T10:30:00+05:30", "2026-12-20T13:20:00+05:30")
    ]
    assert result.legs[0].name == "IndiGo"
    assert result.legs[0].classOrFare == "Economy"
    assert result.confidence == "high"


@pytest.mark.parametrize(
    ("text", "number", "name"),
    [
        ("AI2993 DEL-BLR 21 Dec 2026 Dep 07:15 Arr 10:05", "AI 2993", "Air India"),
        ("IX 1234 DEL-BLR 21 Dec 2026 Dep 07:15 Arr 10:05", "IX 1234", "Air India Express"),
        ("SG-8169 DEL-BLR 21 Dec 2026 Dep 07:15 Arr 10:05", "SG 8169", "SpiceJet"),
        ("QP 1101 DEL to BLR Dec 21, 2026 Departure 7:15 AM Arrival 10:05 AM", "QP 1101", "Akasa Air"),
    ],
)
def test_airline_number_formats(text: str, number: str, name: str) -> None:
    result = parse_ticket(text, TODAY)
    assert legs_summary(result) == [
        ("leg-1", "flight", number, "DEL", "BLR", "2026-12-21T07:15:00+05:30", "2026-12-21T10:05:00+05:30")
    ]
    assert result.legs[0].name == name
    assert result.confidence == "high"


def test_codes_beside_times_and_overnight_flight_arrival() -> None:
    result = parse_ticket("6E 6001 on 21 Dec 2026: DEL 23:30 → GOI 01:55", TODAY)
    assert legs_summary(result) == [
        ("leg-1", "flight", "6E 6001", "DEL", "GOI", "2026-12-21T23:30:00+05:30", "2026-12-22T01:55:00+05:30")
    ]
    assert result.confidence == "high"  # a flight landing after midnight is a safe reading


def test_arrival_with_its_own_date_wins() -> None:
    result = parse_ticket("AI 2993 DEL-BLR Departure 07:15 21 Dec 2026 Arrival 10:05 21 Dec 2026", TODAY)
    assert result.legs[0].scheduledArr == "2026-12-21T10:05:00+05:30"
    assert result.notes == []


# ---------------------------------------------------------------- several legs, dates, garbage


def test_multi_leg_message_is_returned_in_time_order() -> None:
    result = parse_ticket(TRAIN_THEN_FLIGHT, TODAY)
    assert [(leg.id, leg.number) for leg in result.legs] == [("leg-1", "12004"), ("leg-2", "QP 1101")]
    assert result.legs[0].scheduledDep == "2026-12-20T06:10:00+05:30"
    assert result.legs[1].scheduledDep == "2026-12-20T14:05:00+05:30"
    assert result.missing == [MissingFields("leg-1", ["scheduledArr"])]


def test_two_flights_on_one_line_split_cleanly() -> None:
    text = "6E 2135 DEL-BLR 21 Dec 2026 06:10-09:00; 6E 512 BLR-COK 21 Dec 2026 11:00-12:05"
    result = parse_ticket(text, TODAY)
    assert [(leg.number, leg.from_, leg.to, leg.scheduledDep[11:16]) for leg in result.legs] == [
        ("6E 2135", "DEL", "BLR", "06:10"),
        ("6E 512", "BLR", "COK", "11:00"),
    ]


def test_repeated_number_is_one_leg() -> None:
    result = parse_ticket("Flight 6E 2135 confirmed.\n6E 2135 DEL-BLR 21 Dec 2026 10:30 - 13:20", TODAY)
    assert len(result.legs) == 1


def test_year_rolls_over_for_a_date_without_year() -> None:
    result = parse_ticket("TRN:12004 LKO-NDLS 02-Jan DP:06:10", date(2026, 12, 30))
    assert result.legs[0].scheduledDep == "2027-01-02T06:10:00+05:30"


def test_date_without_year_later_this_year_stays_this_year() -> None:
    result = parse_ticket("TRN:12004 LKO-NDLS 31 Dec DP:06:10", date(2026, 12, 30))
    assert result.legs[0].scheduledDep == "2026-12-31T06:10:00+05:30"


def test_unlabelled_single_time_is_not_used() -> None:
    result = parse_ticket("TRN:12004 LKO-NDLS 19-12-26 22:40", TODAY)
    assert result.legs[0].scheduledDep == ""
    assert result.missing == [MissingFields("leg-1", ["scheduledDep", "scheduledArr"])]
    assert result.confidence == "low"


def test_two_unlabelled_dates_are_ambiguous() -> None:
    result = parse_ticket("TRN:12004 LKO-NDLS 19-12-26 or 20-12-26 DP:06:10", TODAY)
    assert result.legs[0].scheduledDep == ""
    assert any("Several dates" in note for note in result.notes)


def test_impossible_date_is_reported() -> None:
    result = parse_ticket("TRN:12004 LKO-NDLS DOJ:31-02-27 DP:06:10", TODAY)
    assert result.legs[0].scheduledDep == ""
    assert any("31-02-27" in note for note in result.notes)


@pytest.mark.parametrize("text", ["", "hello, see you at 10:30 tomorrow", "PNR 0000000003 confirmed", "Call 12345"])
def test_garbage_returns_no_legs_and_a_note(text: str) -> None:
    result = parse_ticket(text, TODAY)
    assert result.legs == []
    assert result.confidence == "low"
    assert result.notes == ["No train or flight number found in the message."]


def test_result_serialises_with_contract_keys() -> None:
    payload = to_json(parse_ticket(IRCTC_SMS, TODAY))
    assert payload["legs"][0]["from"] == "LKO"
    assert payload["missing"] == [{"legId": "leg-1", "fields": ["scheduledArr"]}]
    json.dumps(payload)


# ---------------------------------------------------------------- text model gap filling


class FakeModel:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls = 0

    def complete(self, system: str, prompt: str) -> str:
        self.calls += 1
        return self.answer


class BrokenModel:
    def complete(self, system: str, prompt: str) -> str:
        raise RuntimeError("no connection")


SMS_WITH_ARRIVAL_HINT = IRCTC_SMS + " Reaches NDLS 12:40."


def model_answer(**fields: str | None) -> str:
    return "Here you go:\n```json\n" + json.dumps({"legs": [{"number": "12004", **fields}]}) + "\n```"


def test_without_model_the_deterministic_result_is_returned() -> None:
    assert parse_ticket_with_model(IRCTC_SMS, TODAY, None) == parse_ticket(IRCTC_SMS, TODAY)


def test_model_is_not_asked_when_confidence_is_high() -> None:
    model = FakeModel(model_answer(scheduledArr="2026-12-20T06:55+05:30"))
    result = parse_ticket_with_model(IRCTC_ETICKET, TODAY, model)
    assert model.calls == 0
    assert result == parse_ticket(IRCTC_ETICKET, TODAY)


def test_model_fills_only_the_missing_field() -> None:
    answer = model_answer(**{"from": "XYZ", "to": "BCT", "scheduledArr": "2026-12-19T12:40+05:30"})
    result = parse_ticket_with_model(SMS_WITH_ARRIVAL_HINT, TODAY, FakeModel(answer))
    leg = result.legs[0]
    assert (leg.from_, leg.to) == ("LKO", "NDLS")  # present fields are never overwritten
    assert leg.scheduledArr == "2026-12-19T12:40:00+05:30"
    assert result.missing == []
    assert result.confidence == "low"
    assert result.notes[-1] == "Filled by a text model: 12004 scheduledArr; check them."


@pytest.mark.parametrize(
    "answer",
    [
        "not json at all",
        '{"legs": "nope"}',
        model_answer(scheduledArr="12:40"),  # not an ISO time
        model_answer(scheduledArr="2026-12-19T12:40+00:00"),  # not IST
        model_answer(scheduledArr="2026-12-19T13:45+05:30"),  # clock time not in the message
        model_answer(scheduledArr="2026-12-25T12:40+05:30"),  # date not in the message nor near departure
        model_answer(scheduledArr="2026-12-19T05:00+05:30"),  # before departure (and not in the message)
        json.dumps({"legs": [{"number": "99999", "scheduledArr": "2026-12-19T12:40+05:30"}]}),  # unknown leg
    ],
)
def test_bad_model_answers_are_rejected(answer: str) -> None:
    result = parse_ticket_with_model(SMS_WITH_ARRIVAL_HINT, TODAY, FakeModel(answer))
    assert result.legs[0].scheduledArr == ""
    assert result.missing == [MissingFields("leg-1", ["scheduledArr"])]
    assert result.confidence == "low"
    assert "text model" in result.notes[-1]
    assert not result.notes[-1].startswith("Filled")


def test_model_station_code_must_be_valid_and_in_the_message() -> None:
    text = "TRN:12004 DOJ:19-12-26 DP:06:10 Boarding LKO, destination NDLS"
    bad = parse_ticket_with_model(text, TODAY, FakeModel(model_answer(**{"from": "lko", "to": "DLI"})))
    assert (bad.legs[0].from_, bad.legs[0].to) == ("", "")
    good = parse_ticket_with_model(text, TODAY, FakeModel(model_answer(**{"from": "LKO", "to": "NDLS"})))
    assert (good.legs[0].from_, good.legs[0].to) == ("LKO", "NDLS")
    assert good.notes[-1] == "Filled by a text model: 12004 from, 12004 to; check them."


def test_failing_model_falls_back_to_the_deterministic_result() -> None:
    result = parse_ticket_with_model(IRCTC_SMS, TODAY, BrokenModel())
    assert result.legs == parse_ticket(IRCTC_SMS, TODAY).legs
    assert result.confidence == "low"


def test_model_cannot_add_legs_to_garbage() -> None:
    model = FakeModel(model_answer(scheduledDep="2026-12-19T06:10+05:30"))
    result = parse_ticket_with_model("nothing useful here", TODAY, model)
    assert result.legs == []
    assert model.calls == 0


def test_redact_keeps_journey_facts_and_drops_personal_ones() -> None:
    from foglink.adapters.ticket import redact

    text = (
        "Train No./Name: 12230/LUCKNOW MAIL\nPassenger Name: Test Person\nMr. Test Person, B1 34\n"
        "PNR: 0000000009 Call +91 98765 43210, test@example.com\nDOJ 19-12-2026 22:40 LKO-NDLS"
    )
    out = redact(text)
    assert "12230" in out and "19-12-2026 22:40" in out and "LKO-NDLS" in out
    assert "Test Person" not in out and "0000000009" not in out and "98765" not in out and "@" not in out
