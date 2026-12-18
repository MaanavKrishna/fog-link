"""v2 text parser: pasted SMS, email, free text and voice transcripts into trip legs, with personal data removed."""

from __future__ import annotations

import itertools
import json
import re
from datetime import date

import pytest

from foglink.engine.contract import Airport, SourceRef, Station, to_json
from foglink.v2.model import AppointmentLegInput, FlightLegInput, GroundLegInput, ParseResult, TrainLegInput
from foglink.v2.parse import NOTES, parse_text, scrub

TODAY = date(2026, 12, 19)  # a Saturday

STATIONS: dict[str, Station] = {
    s.code: s
    for s in (
        Station("NDLS", "New Delhi", 28.64, 77.22, "DEL"),
        Station("DLI", "Delhi Junction", 28.66, 77.23, "DEL"),
        Station("LKO", "Lucknow Charbagh", 26.83, 80.92, "LKO"),
        Station("CNB", "Kanpur Central", 26.45, 80.35, "KNU"),
        Station("PRYJ", "Prayagraj Junction", 25.45, 81.83, "IXD"),
        Station("BSB", "Varanasi Junction", 25.33, 82.99, "VNS"),
        Station("GKP", "Gorakhpur Junction", 26.76, 83.38, "GOP"),
        Station("MB", "Moradabad Junction", 28.83, 78.77, "PGH"),
    )
}
_SRC = SourceRef("test", "test airport table", "https://example.org", "sample")
AIRPORTS: dict[str, Airport] = {
    a.iata: a
    for a in (
        Airport("DEL", "VIDP", "Delhi airport", "Delhi", 28.56, 77.1, True, "", _SRC),
        Airport("LKO", "VILK", "Lucknow airport", "Lucknow", 26.76, 80.88, True, "", _SRC),
        Airport("BOM", "VABB", "Mumbai airport", "Mumbai", 19.09, 72.87, False, "", _SRC),
        Airport("VNS", "VEBN", "Varanasi airport", "Varanasi", 25.45, 82.86, False, "", _SRC),
    )
}

IRCTC_SMS = (
    "PNR:2345678901,TRN:12230,DOJ:19-12-26,3A,NDLS-LKO,DP:22:00,Boarding at NDLS,"
    "Passenger: RAVI KUMAR,Fare:1450,SC:17.7+PG CHGS. Mob 9812345678"
)
INDIGO_EMAIL = """Your IndiGo booking is confirmed
Dear Ms. Priya Sharma,
Booking Reference (PNR): X7K9QZ
Passenger: Priya Sharma
Flight: 6E 2135
Date: Sat, 19 Dec 2026
From: Delhi (DEL) Terminal 1
To: Lucknow (LKO)
Departure: 06:10  Arrival: 07:15
Contact: +91 98765 43210, priya.sharma@example.com
Booked on 15 Dec 2026"""
HINGLISH_VOICE = "kal raat 10 baje Lucknow Mail se Dilli se Lucknow jaana hai, subah 9 baje tak office pahunchna hai"


def parse(text: str, **kwargs: object) -> ParseResult:
    return parse_text(text, TODAY, STATIONS, AIRPORTS, **kwargs)  # type: ignore[arg-type]


def dumped(result: ParseResult) -> str:
    return json.dumps(to_json(result), ensure_ascii=False)


def field(result: ParseResult, leg_id: str, name: str) -> tuple[str, str] | None:
    hit = next((f for f in result.fields if f.legId == leg_id and f.field == name), None)
    return (hit.value, hit.confidence) if hit else None


def discarded(result: ParseResult) -> dict[str, int]:
    return {d.kind: d.count for d in result.discarded}


# ---------------------------------------------------------------- booking messages


def test_irctc_sms_reads_train_leg() -> None:
    r = parse(IRCTC_SMS)
    assert len(r.legs) == 1
    leg = r.legs[0]
    assert isinstance(leg, TrainLegInput)
    assert (leg.id, leg.number, leg.from_, leg.to, leg.date) == ("l1", "12230", "NDLS", "LKO", "2026-12-19")
    assert leg.scheduledDep == "2026-12-19T22:00:00+05:30"
    assert leg.fromName == "New Delhi" and leg.toName == "Lucknow Charbagh"
    assert field(r, "l1", "number") == ("12230", "high")
    assert field(r, "l1", "date") == ("2026-12-19", "high")
    assert field(r, "l1", "time") == ("22:00", "high")
    assert r.missing == []


def test_irctc_sms_drops_personal_data_and_keeps_the_train_number() -> None:
    r = parse(IRCTC_SMS)
    assert discarded(r) == {"pnr": 1, "name": 1, "phone": 1}
    assert r.recognisedText is None  # never returned (see test_privacy_free_text_is_never_returned)
    assert r.recognisedText is None  # never returned (see test_privacy_free_text_is_never_returned)
    assert r.recognisedText is None  # never returned (see test_privacy_free_text_is_never_returned)


def test_fare_is_not_a_train_number() -> None:
    r = parse("TRN:12230 NDLS-LKO 19 Dec, Fare: 12345")
    assert len(r.legs) == 1 and isinstance(r.legs[0], TrainLegInput)
    assert r.legs[0].number == "12230"
    assert not any("Two numbers" in n for n in r.notes)


def test_indigo_email_reads_flight_leg() -> None:
    r = parse(INDIGO_EMAIL)
    assert len(r.legs) == 1
    leg = r.legs[0]
    assert isinstance(leg, FlightLegInput)
    assert (leg.number, leg.from_, leg.to, leg.date) == ("6E 2135", "DEL", "LKO", "2026-12-19")
    assert leg.scheduledDep == "2026-12-19T06:10:00+05:30"
    assert leg.scheduledArr == "2026-12-19T07:15:00+05:30"
    assert field(r, "l1", "from") == ("DEL", "high")
    assert field(r, "l1", "date") == ("2026-12-19", "high")  # the booking date is ignored


def test_indigo_email_counts_what_was_dropped() -> None:
    r = parse(INDIGO_EMAIL)
    assert discarded(r) == {"booking-ref": 1, "name": 2, "phone": 1, "email": 1}


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("6E 2135 DEL to LKO 20 Dec", "6E 2135"),
        ("6E2135 DEL-LKO 20 Dec", "6E 2135"),
        ("AI 435 DEL to BOM 20 Dec", "AI 435"),
        ("UK 811 DEL to BOM 20 Dec", "UK 811"),
        ("SG 8169 DEL to BOM 20 Dec", "SG 8169"),
        ("QP 1402 BOM to DEL 20 Dec", "QP 1402"),
        ("IX 1234 LKO to DEL 20 Dec", "IX 1234"),
    ],
)
def test_flight_number_shapes(text: str, number: str) -> None:
    r = parse(text)
    assert isinstance(r.legs[0], FlightLegInput)
    assert r.legs[0].number == number
    assert r.legs[0].date == "2026-12-20"


def test_flight_cities_map_through_airport_table() -> None:
    r = parse("Flight from Mumbai to Delhi on 22 Dec at 10:30 PM")
    leg = r.legs[0]
    assert isinstance(leg, FlightLegInput)
    assert (leg.from_, leg.to, leg.date) == ("BOM", "DEL", "2026-12-22")
    assert leg.scheduledDep == "2026-12-22T22:30:00+05:30"
    assert r.missing[0].fields == ["number"]


# ---------------------------------------------------------------- stations and routes


@pytest.mark.parametrize(
    "text",
    [
        "12230 NDLS to LKO 20 Dec",
        "12230 from Delhi to Lucknow 20 Dec",
        "12230 NDLS-LKO 20 Dec",
        "12230 NDLS → LKO 20 Dec",
        "ट्रेन 12230 दिल्ली से लखनऊ 20 दिसंबर",
        "train 12230 Delhi se Lucknow 20 Dec",
    ],
)
def test_route_patterns(text: str) -> None:
    leg = parse(text).legs[0]
    assert isinstance(leg, TrainLegInput)
    assert (leg.number, leg.from_, leg.to, leg.date) == ("12230", "NDLS", "LKO", "2026-12-20")


def test_alias_confidence_is_medium_code_is_high() -> None:
    r = parse("12230 Dilli se Lucknow 20 Dec")
    assert field(r, "l1", "from") == ("NDLS", "medium")
    r = parse("12230 NDLS to LKO 20 Dec")
    assert field(r, "l1", "from") == ("NDLS", "high")


def test_alias_left_out_when_code_not_in_table() -> None:
    small = {"NDLS": STATIONS["NDLS"]}
    r = parse_text("12230 Delhi to Lucknow 20 Dec", TODAY, small, {})
    leg = r.legs[0]
    assert isinstance(leg, TrainLegInput)
    assert leg.from_ == "NDLS" and leg.to == ""
    assert r.missing == [type(r.missing[0])("l1", ["to"])]


def test_unknown_capital_words_are_not_stations() -> None:
    leg = parse("Train 12230 XYZ to ABCD 20 Dec").legs[0]
    assert isinstance(leg, TrainLegInput)
    assert leg.from_ == "" and leg.to == ""


# ---------------------------------------------------------------- dates and times


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12230 NDLS-LKO 19 Dec", "2026-12-19"),
        ("12230 NDLS-LKO 19-12-2026", "2026-12-19"),
        ("12230 NDLS-LKO 19/12/26", "2026-12-19"),
        ("12230 NDLS-LKO 2026-12-19", "2026-12-19"),
        ("12230 NDLS-LKO Dec 21", "2026-12-21"),
        ("12230 NDLS-LKO 21 दिसंबर", "2026-12-21"),
        ("12230 NDLS-LKO today", "2026-12-19"),
        ("12230 NDLS-LKO aaj", "2026-12-19"),
        ("12230 NDLS-LKO आज", "2026-12-19"),
        ("12230 NDLS-LKO tomorrow", "2026-12-20"),
        ("12230 NDLS-LKO kal", "2026-12-20"),
        ("12230 NDLS-LKO कल", "2026-12-20"),
        ("12230 NDLS-LKO on Monday", "2026-12-21"),
        ("12230 NDLS-LKO on Saturday", "2026-12-19"),
        ("12230 NDLS-LKO 5 Jan", "2027-01-05"),
    ],
)
def test_date_shapes(text: str, expected: str) -> None:
    leg = parse(text).legs[0]
    assert isinstance(leg, TrainLegInput)
    assert leg.date == expected


def test_missing_year_is_medium_confidence() -> None:
    assert field(parse("12230 NDLS-LKO 21 Dec"), "l1", "date") == ("2026-12-21", "medium")
    assert field(parse("12230 NDLS-LKO 21 Dec 2026"), "l1", "date") == ("2026-12-21", "high")


def test_two_dates_note() -> None:
    r = parse("12230 NDLS-LKO 21 Dec or 22 Dec")
    assert r.legs[0].date == "2026-12-21"  # type: ignore[union-attr]
    assert "Two dates found; used the first" in r.notes


@pytest.mark.parametrize(
    ("text", "dep"),
    [
        ("12230 NDLS-LKO 20 Dec 22:00", "22:00"),
        ("12230 NDLS-LKO 20 Dec 10 pm", "22:00"),
        ("12230 NDLS-LKO 20 Dec 10:30 PM", "22:30"),
        ("12230 NDLS-LKO 20 Dec 0610 hrs", "06:10"),
        ("12230 दिल्ली से लखनऊ 20 दिसंबर सुबह 6 बजे", "06:00"),
        ("12230 दिल्ली से लखनऊ 20 दिसंबर रात 10 बजे", "22:00"),
        ("12230 Dilli se Lucknow 20 Dec shaam 6 baje", "18:00"),
    ],
)
def test_time_shapes(text: str, dep: str) -> None:
    leg = parse(text).legs[0]
    assert isinstance(leg, TrainLegInput)
    assert leg.scheduledDep == f"2026-12-20T{dep}:00+05:30"


def test_no_time_means_no_scheduled_departure() -> None:
    leg = parse("12230 NDLS-LKO 20 Dec").legs[0]
    assert isinstance(leg, TrainLegInput)
    assert leg.scheduledDep is None
    assert "scheduledDep" not in to_json(leg)


# ---------------------------------------------------------------- Hindi and Hinglish


def test_hinglish_voice_transcript() -> None:
    r = parse(HINGLISH_VOICE, input_kind="voice")
    assert r.input == "voice"
    assert [leg.kind for leg in r.legs] == ["train", "appointment"]
    train, appt = r.legs
    assert isinstance(train, TrainLegInput) and isinstance(appt, AppointmentLegInput)
    assert (train.number, train.from_, train.to, train.date) == ("", "NDLS", "LKO", "2026-12-20")
    assert train.scheduledDep == "2026-12-20T22:00:00+05:30"
    assert r.missing[0].legId == "l1" and r.missing[0].fields == ["number"]
    assert appt.by == "2026-12-21T09:00:00+05:30"  # 9 in the morning after a 22:00 departure
    assert appt.place == "office"
    assert any("Lucknow Mail" in n for n in r.notes)
    assert r.recognisedText is None  # never returned (see test_privacy_free_text_is_never_returned)


def test_hindi_text_with_appointment() -> None:
    r = parse("कल रात 10 बजे दिल्ली से लखनऊ की ट्रेन 12230 है, सुबह 9 बजे तक पहुँचना है")
    train, appt = r.legs
    assert isinstance(train, TrainLegInput) and isinstance(appt, AppointmentLegInput)
    assert (train.number, train.from_, train.to, train.date) == ("12230", "NDLS", "LKO", "2026-12-20")
    assert appt.place == "LKO" and appt.by == "2026-12-21T09:00:00+05:30"


def test_hindi_three_baje_tak() -> None:
    r = parse("लखनऊ 3 बजे तक पहुँचना है, 21 दिसंबर")
    appt = r.legs[0]
    assert isinstance(appt, AppointmentLegInput)
    assert appt.place == "LKO"
    assert appt.by == "2026-12-21T15:00:00+05:30"
    assert field(r, "l1", "by") == ("2026-12-21T15:00:00+05:30", "low")


# ---------------------------------------------------------------- appointments, ground, several legs


@pytest.mark.parametrize(
    ("text", "place", "by", "what"),
    [
        ("must be at Lucknow by 3 pm on 21 Dec", "LKO", "2026-12-21T15:00:00+05:30", "other"),
        ("reach Lucknow by 15:00 on 21 Dec", "LKO", "2026-12-21T15:00:00+05:30", "other"),
        ("exam at Lucknow University at 10 am, 21 Dec", "Lucknow University", "2026-12-21T10:00:00+05:30", "exam"),
        ("interview at 11:30 on 22 Dec", "", "2026-12-22T11:30:00+05:30", "interview"),
    ],
)
def test_appointments(text: str, place: str, by: str, what: str) -> None:
    r = parse(text)
    appt = r.legs[0]
    assert isinstance(appt, AppointmentLegInput)
    assert (appt.place, appt.by, appt.what) == (place, by, what)
    if not place:
        assert r.missing[0].fields == ["place"]


def test_check_in_goes_before_its_flight() -> None:
    r = parse("6E 2135 DEL to LKO 21 Dec 07:30, check-in closes 06:45")
    assert [leg.kind for leg in r.legs] == ["appointment", "flight"]
    check_in = r.legs[0]
    assert isinstance(check_in, AppointmentLegInput)
    assert (check_in.what, check_in.place, check_in.by) == ("check-in", "DEL", "2026-12-21T06:45:00+05:30")
    assert [leg.id for leg in r.legs] == ["l1", "l2"]


@pytest.mark.parametrize(
    ("text", "minutes"),
    [("30 min taxi", 30), ("1 hour by cab", 60), ("45 मिनट", 45), ("1 hr 30 min by metro", 90)],
)
def test_ground_minutes(text: str, minutes: int) -> None:
    r = parse(f"12230 NDLS-LKO 20 Dec 22:00, then {text}, then 15007 LKO to BSB 21 Dec")
    kinds = [leg.kind for leg in r.legs]
    assert kinds == ["train", "ground", "train"]
    ground = r.legs[1]
    assert isinstance(ground, GroundLegInput) and ground.minutes == minutes


def test_multiple_legs_in_order_with_ids() -> None:
    text = """1. 12230 NDLS to LKO, 20 Dec, dep 22:00
2. 30 min taxi
3. 15007 LKO to BSB 21 Dec 09:15
4. exam at 3 pm"""
    r = parse(text)
    assert [(leg.id, leg.kind) for leg in r.legs] == [
        ("l1", "train"),
        ("l2", "ground"),
        ("l3", "train"),
        ("l4", "appointment"),
    ]
    third, exam = r.legs[2], r.legs[3]
    assert isinstance(third, TrainLegInput) and third.scheduledDep == "2026-12-21T09:15:00+05:30"
    assert isinstance(exam, AppointmentLegInput) and exam.by == "2026-12-21T15:00:00+05:30"
    assert exam.place == "BSB"


def test_legs_split_on_phir_and_semicolon() -> None:
    r = parse("12230 Dilli se Lucknow kal; phir 15007 Lucknow se Varanasi")
    assert len(r.legs) == 2
    second = r.legs[1]
    assert isinstance(second, TrainLegInput)
    assert (second.from_, second.to, second.date) == ("LKO", "BSB", "2026-12-20")
    assert field(r, "l2", "date") == ("2026-12-20", "low")  # carried from the leg before


def test_route_line_and_number_line_join_into_one_leg() -> None:
    r = parse("Flight 6E 2135\nDelhi to Lucknow\n20 Dec 06:10")
    assert len(r.legs) == 1
    leg = r.legs[0]
    assert isinstance(leg, FlightLegInput)
    assert (leg.from_, leg.to, leg.scheduledDep) == ("DEL", "LKO", "2026-12-20T06:10:00+05:30")


# ---------------------------------------------------------------- missing fields and odd input


def test_missing_fields_listed_with_empty_strings() -> None:
    r = parse("train 12230")
    leg = r.legs[0]
    assert isinstance(leg, TrainLegInput)
    assert (leg.from_, leg.to, leg.date) == ("", "", "")
    assert r.missing[0].legId == "l1"
    assert r.missing[0].fields == ["from", "to", "date"]


def test_nothing_found() -> None:
    r = parse("hello, how are you?")
    assert r.legs == [] and r.fields == [] and r.missing == []
    assert "No train, flight or appointment found" in r.notes
    assert r.sources == []


@pytest.mark.parametrize("text", ["", "   ", "\n\n;;", "1234567890123456789", "→→→", "[removed]", "12:99 32/13/2026"])
def test_odd_input_never_raises(text: str) -> None:
    r = parse(text)
    assert isinstance(r, ParseResult)
    json.dumps(to_json(r))


def test_long_input_is_capped_with_note() -> None:
    text = "12230 NDLS-LKO 20 Dec. " + "word " * 3000 + "PNR 2345678901"
    r = parse(text)
    assert r.recognisedText is None  # never returned (see test_privacy_free_text_is_never_returned)
    assert any("5000" in n for n in r.notes)
    assert r.legs[0].number == "12230"  # type: ignore[union-attr]


def test_cap_does_not_leave_part_of_a_pnr() -> None:
    text = "x" * 4990 + " PNR 2345678901"
    r = parse(text)
    assert r.recognisedText is None  # never returned (see test_privacy_free_text_is_never_returned)
    assert r.legs == []


# ---------------------------------------------------------------- privacy


def test_scrub_kinds_and_counts() -> None:
    text = (
        "PNR No: 4512345678. Booking ref: ABC12D. Name: Anita Verma. Mr Rohit Singh. "
        "Call 9876543210 or +91 87654 32109. Mail anita@example.in. यात्री: राम कुमार. बुकिंग संदर्भ: QW12ER"
    )
    cleaned, counts = scrub(text)
    assert {d.kind: d.count for d in counts} == {"pnr": 1, "booking-ref": 2, "name": 3, "phone": 2, "email": 1}
    for secret in ("4512345678", "ABC12D", "Anita", "Verma", "Rohit", "9876543210", "87654", "anita@", "राम", "QW12ER"):
        assert secret not in cleaned
    assert cleaned.count("[removed]") == 9


def test_scrub_keeps_train_numbers_and_train_name() -> None:
    cleaned, counts = scrub("Train Name: LUCKNOW MAIL, Train No: 12230, 5 digit 15007")
    assert "12230" in cleaned and "15007" in cleaned and "LUCKNOW MAIL" in cleaned
    assert counts == []


def test_hinglish_name_removed() -> None:
    r = parse("mera naam ravi verma hai, kal 12230 Dilli se Lucknow")
    assert "ravi" not in dumped(r) and "verma" not in dumped(r)
    assert discarded(r) == {"name": 1}
    assert r.legs[0].number == "12230"  # type: ignore[union-attr]


SECRETS = (
    "2345678901",
    "RAVI KUMAR",
    "RAVI",
    "9812345678",
    "X7K9QZ",
    "Priya",
    "Sharma",
    "98765",
    "43210",
    "priya.sharma",
    "example.com",
    "Q7W8E9",
    "Sunita",
    "सुनीता",
    "7012345678",
)


def test_privacy_nothing_personal_in_the_result() -> None:
    text = "\n".join(
        [
            IRCTC_SMS,
            "then",
            INDIGO_EMAIL,
            "then exam at 10 am, Smt. Sunita Devi, यात्री: सुनीता, booking reference Q7W8E9, ph 70123 45678",
        ]
    )
    for kind, lang in itertools.product(("text", "voice", "image", "pdf"), ("en", "hi")):
        r = parse(text, input_kind=kind, lang=lang)
        out = dumped(r)
        for secret in SECRETS:
            assert secret not in out, secret
        assert r.recognisedText is None  # never returned (see test_privacy_free_text_is_never_returned)
        assert {"pnr", "name", "phone", "email", "booking-ref"} <= set(discarded(r))
        assert any(leg.kind == "train" for leg in r.legs) and any(leg.kind == "flight" for leg in r.legs)


def test_privacy_notes_quote_no_removed_name_in_hindi() -> None:
    r = parse("Passenger: RAVI KUMAR, Lucknow Mail se Dilli se Lucknow kal, PNR 2345678901", lang="hi")
    joined = " ".join(r.notes)
    assert "Lucknow Mail" in joined
    for secret in ("RAVI", "KUMAR", "2345678901"):
        assert secret not in joined


# ---------------------------------------------------------------- notes in the language asked


_DEVANAGARI = re.compile(r"[\u0900-\u097f]")


@pytest.mark.parametrize(
    ("text", "hindi", "values"),
    [
        ("Delhi to Lucknow 20 Dec", "ट्रेन या फ़्लाइट नंबर नहीं मिला", ()),
        (HINGLISH_VOICE, "ट्रेन का नाम 'Lucknow Mail' है, पर नंबर नहीं मिला", ("Lucknow Mail",)),
        (HINGLISH_VOICE, "इसे अगले दिन का माना गया", ()),
        ("12230 NDLS-LKO 21 Dec or 22 Dec", "दो तारीख़ें मिलीं; पहली तारीख़ ली गई", ()),
        ("12230 NDLS-LKO 10 Dec 2026", "तारीख़ 2026-12-10 बीत चुकी है", ("2026-12-10",)),
        ("hello, how are you?", "कोई ट्रेन, फ़्लाइट या अपॉइंटमेंट नहीं मिला", ()),
        ("6E 2135 DEL to LKO 21 Dec 07:30, check-in closes 06:45", "चेक-इन को उसकी फ़्लाइट से पहले", ()),
        ("12230 NDLS LKO 20 Dec", "को शुरुआत और", ("NDLS", "LKO")),
        ("12230 NDLS-LKO 20 Dec 10:00 11:00 12:00", "कई समय मिले", ()),
        ("12230 NDLS-LKO 20 Dec; phir 15007 LKO to BSB", "की तारीख़ नहीं मिली", ("15007",)),
        ("exam at 3 pm", "अपॉइंटमेंट की तारीख़ नहीं मिली; आज", ()),
        ("TRN:12230,DOJ:19-12-26,NDLS-LKO,Boarding at CNB", "बोर्डिंग स्टेशन CNB", ("CNB", "NDLS")),
        ("12230 NDLS-LKO 31/02/2027", "पढ़ी नहीं जा सकी", ("31/02/2027",)),
    ],
)
def test_notes_in_hindi(text: str, hindi: str, values: tuple[str, ...]) -> None:
    en = parse(text).notes
    hi = parse(text, lang="hi").notes
    assert len(hi) == len(en) and en
    match = next((n for n in hi if hindi in n), None)
    assert match is not None, hi
    assert _DEVANAGARI.search(match)
    for value in values:
        assert value in match
    assert not any(_DEVANAGARI.search(n) for n in en)


def test_long_input_note_in_hindi_keeps_the_number() -> None:
    r = parse("12230 NDLS-LKO 20 Dec. " + "word " * 3000, lang="hi")
    assert any("5000" in n and "अक्षरों" in n for n in r.notes)


def test_every_note_has_english_and_hindi_with_the_same_placeholders() -> None:
    def holes(template: str) -> set[str]:
        return set(re.findall(r"{(\w+)}", template))

    assert len(NOTES) >= 18
    for key, texts in NOTES.items():
        assert set(texts) == {"en", "hi"}, key
        assert texts["en"] and texts["hi"], key
        assert holes(texts["en"]) == holes(texts["hi"]), key
        assert _DEVANAGARI.search(texts["hi"]), key
        assert not _DEVANAGARI.search(texts["en"]), key


@pytest.mark.parametrize(
    "text",
    [
        "12230 MB to LKO 19 Dec 22:00. Passenger: RAVI KUMAR M 34 CNF/B2/34",
        "main Sunita Sharma hoon, kal 12230 se Moradabad se Lucknow jaana hai",
        "Booking ID TK1234567 flight 6E 2135 DEL to LKO 20 Dec",
        "Aadhaar 1234 5678 9012 train 12230 MB LKO 19 Dec",
        "pay to ravi.k@okaxis train 12230 MB LKO 19 Dec, UPI ravikumar@ybl",
    ],
)
def test_privacy_free_text_is_never_returned(text: str) -> None:
    """Only the fields the parser read come back; the recognised text is not returned at all."""
    out = json.dumps(to_json(parse_text(text, TODAY, STATIONS, AIRPORTS, "en", "voice")), ensure_ascii=False)
    for bad in ("RAVI", "KUMAR", "Sunita", "Sharma", "TK1234567", "5678 9012", "okaxis", "ravikumar", "ybl", "CNF/B2"):
        assert bad not in out, bad
    assert "recognisedText" not in out
