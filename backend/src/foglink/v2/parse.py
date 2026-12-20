"""Read pasted travel text (a booking SMS, an email, free text or a voice transcript) into the v2 trip shape.

Plain code only: regular expressions and lookup tables, no text model and no network. English, Hindi (Devanagari)
and Hinglish (Hindi in Latin letters) are understood. Personal data (PNR, booking references, names, phone numbers,
emails) is removed by `scrub` before anything else reads the text, and only counts of what was removed are returned.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Literal, Protocol

from foglink.engine.contract import Lang
from foglink.engine.timeutil import IST, to_ist_iso
from foglink.v2.model import (
    AppointmentLegInput,
    Discarded,
    FlightLegInput,
    GroundLegInput,
    JourneyLeg,
    MissingFields,
    ParseField,
    ParseResult,
    TrainLegInput,
)
from foglink.v2.stations import OUR_ALIASES, rename_in_text

__all__ = ["AirportLike", "StationLike", "parse_text", "scrub"]

Conf = Literal["high", "medium", "low"]
Mode = Literal["train", "flight"]
What = Literal["check-in", "exam", "interview", "event", "other"]
InputKind = Literal["text", "image", "pdf", "voice"]
DiscardKind = Literal["name", "pnr", "booking-ref", "phone", "email"]


class StationLike(Protocol):
    """Anything with a station code and an English name (foglink.engine.contract.Station fits)."""

    @property
    def code(self) -> str: ...

    @property
    def name(self) -> str: ...


class AirportLike(Protocol):
    """Anything with an IATA code and a city (foglink.engine.contract.Airport fits)."""

    @property
    def iata(self) -> str: ...

    @property
    def city(self) -> str: ...


MAX_CHARS = 5000
REMOVED = "[removed]"
MAX_GROUND_MINUTES = 600
YEARS_AHEAD = 2
_DISCARD_ORDER: tuple[DiscardKind, ...] = ("pnr", "booking-ref", "name", "phone", "email")
_RANK: dict[Conf, int] = {"low": 0, "medium": 1, "high": 2}

# Every note the parser can return, in each language asked for. Codes, numbers, dates and times stay in Latin
# digits and letters in both languages; a train name quoted from the text is kept as written.
NOTES: dict[str, dict[Lang, str]] = {
    "text_too_long": {
        "en": "Text was longer than {max_chars} characters; only the start was read",
        "hi": "पाठ {max_chars} अक्षरों से लंबा था; केवल शुरुआत का हिस्सा पढ़ा गया",
    },
    "unreadable": {
        "en": "Could not read this text",
        "hi": "यह पाठ पढ़ा नहीं जा सका",
    },
    "two_numbers": {
        "en": "Two numbers found ({first}, {second}); used the first",
        "hi": "दो नंबर मिले ({first}, {second}); पहला नंबर लिया गया",
    },
    "no_number": {
        "en": "No train or flight number; read as a train",
        "hi": "ट्रेन या फ़्लाइट नंबर नहीं मिला; इसे ट्रेन माना गया",
    },
    "train_named_no_number": {
        "en": "Train named '{name}' but no number; add the train number",
        "hi": "ट्रेन का नाम '{name}' है, पर नंबर नहीं मिला; ट्रेन नंबर जोड़ें",
    },
    "two_routes": {
        "en": "Two routes found; used the first",
        "hi": "दो रूट मिले; पहला रूट लिया गया",
    },
    "route_guessed": {
        "en": "Read {start} as the start and {end} as the end; please check",
        "hi": "{start} को शुरुआत और {end} को मंज़िल माना गया; कृपया जाँच लें",
    },
    "boarding_differs": {
        "en": "Boarding station {code} differs from the ticket start {start}; used {code}",
        "hi": "बोर्डिंग स्टेशन {code} टिकट के शुरुआती स्टेशन {start} से अलग है; {code} लिया गया",
    },
    "unlisted_code": {
        "en": "Station {code} is not in our station list; please check it",
        "hi": "स्टेशन {code} हमारी स्टेशन सूची में नहीं है; कृपया जाँच लें",
    },
    "same_place": {
        "en": "Start and end are the same place; please check",
        "hi": "शुरुआत और मंज़िल एक ही जगह है; कृपया जाँच लें",
    },
    "bad_date": {
        "en": "Could not read the date '{raw}'",
        "hi": "तारीख़ '{raw}' पढ़ी नहीं जा सकी",
    },
    "two_dates_labelled": {
        "en": "Two dates found; used the one labelled as the journey date",
        "hi": "दो तारीख़ें मिलीं; यात्रा की तारीख़ के रूप में लिखी तारीख़ ली गई",
    },
    "two_dates": {
        "en": "Two dates found; used the first",
        "hi": "दो तारीख़ें मिलीं; पहली तारीख़ ली गई",
    },
    "date_past": {
        "en": "The date {date} is in the past",
        "hi": "तारीख़ {date} बीत चुकी है",
    },
    "several_times": {
        "en": "Several times found; used the first as the departure",
        "hi": "कई समय मिले; पहले समय को प्रस्थान का समय माना गया",
    },
    "arrival_next_day": {
        "en": "Arrival read as the next day",
        "hi": "पहुँचने का समय अगले दिन का माना गया",
    },
    "nothing_found": {
        "en": "No train, flight or appointment found",
        "hi": "कोई ट्रेन, फ़्लाइट या अपॉइंटमेंट नहीं मिला",
    },
    "check_in_moved": {
        "en": "Check-in placed before its flight",
        "hi": "चेक-इन को उसकी फ़्लाइट से पहले रखा गया",
    },
    "no_date_leg": {
        "en": "No date for {number}; used the date before it",
        "hi": "{number} की तारीख़ नहीं मिली; उससे पहले वाली तारीख़ ली गई",
    },
    "no_date_unnumbered_leg": {
        "en": "No date for a leg; used the date before it",
        "hi": "यात्रा के एक हिस्से की तारीख़ नहीं मिली; उससे पहले वाली तारीख़ ली गई",
    },
    "appointment_next_day": {
        "en": "Appointment time is before the departure; read it as the next day",
        "hi": "अपॉइंटमेंट का समय प्रस्थान से पहले है; इसे अगले दिन का माना गया",
    },
    "appointment_no_date": {
        "en": "No date for the appointment; assumed today",
        "hi": "अपॉइंटमेंट की तारीख़ नहीं मिली; आज की तारीख़ मानी गई",
    },
}


def _note(lang: Lang, key: str, **values: object) -> str:
    """One note from NOTES in the language asked for (English when the language has no entry)."""
    texts = NOTES[key]
    return (texts.get(lang) or texts["en"]).format(**values)


_DEVA = "\u0900-\u097f"
_L = rf"(?<![\w{_DEVA}])"  # word start that also works for Devanagari (vowel signs are not \w)
_R = rf"(?![\w{_DEVA}])"


def _words(text: str) -> list[str]:
    return text.split()


_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Spoken and written names of a few cities: alias -> (English city as in the airport table, station code).
# A station code is used only when it is in the station table passed in; the city only when an airport has it.
CITY_ALIASES: dict[str, tuple[str, str | None]] = {
    "delhi": ("Delhi", "NDLS"),
    "new delhi": ("Delhi", "NDLS"),
    "dilli": ("Delhi", "NDLS"),
    "nai dilli": ("Delhi", "NDLS"),
    "दिल्ली": ("Delhi", "NDLS"),
    "नई दिल्ली": ("Delhi", "NDLS"),
    "lucknow": ("Lucknow", "LKO"),
    "lakhnau": ("Lucknow", "LKO"),
    "लखनऊ": ("Lucknow", "LKO"),
    "kanpur": ("Kanpur", "CNB"),
    "कानपुर": ("Kanpur", "CNB"),
    "prayagraj": ("Prayagraj", "PRYJ"),
    "allahabad": ("Prayagraj", "PRYJ"),
    "प्रयागराज": ("Prayagraj", "PRYJ"),
    "इलाहाबाद": ("Prayagraj", "PRYJ"),
    "varanasi": ("Varanasi", "BSB"),
    "banaras": ("Varanasi", "BSB"),
    "benares": ("Varanasi", "BSB"),
    "वाराणसी": ("Varanasi", "BSB"),
    "बनारस": ("Varanasi", "BSB"),
    "patna": ("Patna", "PNBE"),
    "पटना": ("Patna", "PNBE"),
    "jaipur": ("Jaipur", "JP"),
    "जयपुर": ("Jaipur", "JP"),
    "agra": ("Agra", "AGC"),
    "आगरा": ("Agra", "AGC"),
    "moradabad": ("Moradabad", "MB"),
    "मुरादाबाद": ("Moradabad", "MB"),
    "gorakhpur": ("Gorakhpur", "GKP"),
    "गोरखपुर": ("Gorakhpur", "GKP"),
    "amritsar": ("Amritsar", "ASR"),
    "अमृतसर": ("Amritsar", "ASR"),
    "chandigarh": ("Chandigarh", "CDG"),
    "चंडीगढ़": ("Chandigarh", "CDG"),
    "चण्डीगढ़": ("Chandigarh", "CDG"),
    "mumbai": ("Mumbai", None),
    "bombay": ("Mumbai", None),
    "मुंबई": ("Mumbai", None),
    "kolkata": ("Kolkata", None),
    "calcutta": ("Kolkata", None),
    "कोलकाता": ("Kolkata", None),
    "bengaluru": ("Bengaluru", None),
    "bangalore": ("Bengaluru", None),
    "बेंगलुरु": ("Bengaluru", None),
    "chennai": ("Chennai", None),
    "चेन्नई": ("Chennai", None),
    "hyderabad": ("Hyderabad", None),
    "हैदराबाद": ("Hyderabad", None),
}
# Place names that are also everyday Hinglish words; matched only when written with a capital letter.
_COMMON_WORDS = frozenset({"gaya", "rewa", "goa"})
# Capital-letter words in booking text that are never station or airport codes.
_STOP_CODES = frozenset(
    _words(
        "PNR TRN DOJ DP DEP ARR STD STA IST AM PM HRS HR TO AND FOR THE CNF RAC WL GN TQ PQ SL CC EC AC GEN "
        "NO MR MRS MS DR SMT SHRI DEAR FARE SC PG CHGS OK ID BY AT ON IN OF MOB PH INR RS TTE GST "
    )
)

# ---------------------------------------------------------------- personal data patterns

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_SEP = r"[\s:#.\-()]*"
# Ten digits after "PNR", also when read out in groups ("PNR 23456 78901").
_PNR_RE = re.compile(rf"(?:\b(?i:pnr)\b|पीएनआर){_SEP}(?:(?i:no|number){_SEP})?(\d(?:[ \-]?\d){{9}})(?!\d)")
_REF_RE = re.compile(
    r"(?:\b(?i:pnr|booking\s*(?:ref(?:erence)?|id|code|no)|confirmation(?:\s*(?:no|number|code))?)\b"
    r"|पीएनआर|बुकिंग(?:\s*(?:संदर्भ|नंबर|आईडी|कोड))?)"
    rf"{_SEP}(?:(?i:no|number|pnr|is){_SEP})?"
    r"((?=[A-Z0-9]*[A-Z])[A-Z0-9]{6}(?![A-Za-z0-9])|\d{6,9}(?!\d))"
)
_PHONE_LABEL_RE = re.compile(
    r"(?:\b(?i:mob(?:ile)?|ph(?:one)?|contact|tel|cell|whatsapp)\b|मोबाइल|फ़ोन|फोन)"
    r"[\s:#.\-]*(?:(?i:no|number)[\s:#.\-]*)?(\+?\d[\d\s\-]{8,14}\d)(?!\d)"
)
_PHONE_RE = re.compile(
    r"(?<![\w+])(?:(?:\+|00)?91[\s\-]?)?[6-9]\d{9}(?!\d)"
    r"|\+91[\s\-]?[6-9]\d{4}[\s\-]\d{5}(?!\d)"
    r"|(?<![\w])[6-9]\d{4}-\d{5}(?!\d)"
    r"|(?<![\w])0[6-9]\d{9}(?!\d)"
)
_TEN_DIGITS_RE = re.compile(r"(?<!\d)\d{10}(?!\d)")
_NAME_TOKEN = rf"(?:[A-Za-z][A-Za-z'\-]*\.?|[{_DEVA}]+)"
_TOKEN_RE = re.compile(rf"(?:[ \t]+|/)({_NAME_TOKEN})|({_NAME_TOKEN})")  # "/" for "MEHTA/ARJUN"
_NAME_LABEL_RE = re.compile(
    r"(?:(?<![A-Za-z])(?i:passengers?(?:\s*names?)?|pax(?:\s*names?)?|travell?ers?(?:\s*names?)?|guest\s*names?"
    r"|names?|naam)\b|यात्री(?:\s*का)?(?:\s*नाम)?|नाम)"
    r"(?:\s*\(s\))?[ \t]*[:\-]?[ \t]*(?:\d[.)][ \t]*)?"
)
_TITLE_RE = re.compile(
    r"(?:(?<![A-Za-z])(?i:mrs|mr|ms|miss|mstr|master|shri|smt|kumari|dr|dear)\b\.?|श्रीमती|श्री|सुश्री|कुमारी)[ \t]*"
)
# A passenger table row on a ticket: "1 RAVI KUMAR 34 M CNF/B2/34" or "2. Asha Rao 29 Female RAC 12".
_PASSENGER_ROW_RE = re.compile(
    r"(?m)^[ \t]*\d{1,2}[.)]?[ \t]+([A-Za-z][A-Za-z.'\-]*(?:[ \t]+[A-Za-z][A-Za-z.'\-]*){0,3})[ \t]+\d{1,3}[ \t]+"
    r"(?i:m|f|t|male|female|transgender)(?![A-Za-z])"
)
_PLUS_NAME_RE = re.compile(r"(?<![A-Za-z])([A-Z][A-Za-z]*(?:[ \t]+[A-Z][A-Za-z]*){0,3})\+\d(?!\d)")
_NAME_STOP = frozenset(
    _words(
        "age gender sex male female m f seat berth coach status from to train flight pnr date doj class fare "
        "mobile phone email se ko ka ki ke hai h hoon hu and aur is on in at by for with then phir details "
        "detail list info no number adult child cnf rac wl booking ref dep arr boarding quota customer sir "
        "madam passenger passengers traveller traveler user guest all mail express exp of the your our name "
        "naam mr mrs ms miss shri smt dr "
    )
) | frozenset({"से", "को", "का", "की", "के", "है", "हूँ", "हूं", "और", "उम्र", "जी"})
_NAME_MAX_TOKENS = 4
_NAME_BEFORE_SKIP = re.compile(r"(?i:\b(?:train|station|flight|airline|hotel|airport|user|file|domain|stn)\s*)$")

# ---------------------------------------------------------------- travel patterns

_AIRLINES = r"6[Ee]|AI|UK|SG|QP|IX|I5|G8|9I|S5"
_FLIGHT_RE = re.compile(rf"(?<![A-Za-z0-9])({_AIRLINES})[ \t]?-?[ \t]?(\d{{1,4}})(?![\d:]|\.\d)")
_TRAIN_LABEL_RE = re.compile(
    r"(?:\b(?i:trn|train|gaadi|gadi)\b(?:\s*(?i:no\.?|number|num|#))?(?:\s*/\s*(?i:name))?"
    r"|ट्रेन(?:\s*(?:नंबर|संख्या|नं\.?))?|गाड़ी(?:\s*(?:नंबर|संख्या))?)"
    r"\s*[:#.\-]?\s*(\d{5})(?!\d)"
)
_TRAIN_BARE_RE = re.compile(r"(?<![\w.])(\d{5})(?!\d|[./:]\d)")
_MONEY_BEFORE_RE = re.compile(
    r"(?i:\b(?:fare|rs|inr|amount|amt|total|price|paid|pin(?:code)?|otp|sc|charges?|id|txn|transaction)\b\.?|₹)"
    r"\s*[:\-]?\s*$"
)
_TRAIN_NAME_RE = re.compile(
    r"\b((?:[A-Z][A-Za-z]+|[A-Z]{2,})(?:[ \t]+(?:[A-Z][A-Za-z]+|[A-Z]{2,})){0,2})[ \t]+"
    r"(?i:(mail|express|exp|superfast|rajdhani|shatabdi|duronto|vande bharat|humsafar|garib rath|tejas))\b"
)
_FLIGHT_WORD_RE = re.compile(r"(?i:\b(?:flight|fly|flying|plane|airport|udaan|hawai\s*jahaz)\b)|उड़ान|फ्लाइट|हवाई")
_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2,5})(?![A-Za-z0-9])")

_FROM_LABEL_RE = re.compile(
    r"(?i:\b(?:from|frm|origin|source|boarding(?:\s+(?:at|from|station|point|stn))?|dep(?:arture)?\s+from)\b)"
    r"\s*[:\-]?\s*$"
)
_BOARDING_RE = re.compile(r"(?i:\bboarding(?:\s+(?:at|from|station|point|stn))?\b)\s*[:\-]?\s*$")
_TO_LABEL_RE = re.compile(
    r"(?i:\b(?:to|destination|dest|upto|up\s+to|till|arriving\s+at|reservation\s+upto)\b)\s*[:\-]?\s*$"
)
_LABELLED_CODE_RE = re.compile(
    r"(?P<label>\b(?:From|To|Boarding\s+At|Reservation\s+Upto|Booked\s+From))\s*:\s*(?P<code>[A-Z]{2,5})\b"
)
_CONNECTORS = frozenset(
    {"to", "-", "\u2013", "\u2014", "→", "->", ">", "=>", "se", "से", "till", "upto", "up to", "to:"}
)

# Splits between legs: lines, semicolons, the Hindi full stop, "then", "phir", "फिर", numbered items.
_SPLIT_RE = re.compile(
    r"\n|;|।|(?i:\b(?:and\s+then|after\s+that|then|phir|fir|uske\s+baad|iske\s+baad)\b)|फिर|उसके बाद|इसके बाद"
    r"|(?<!\S)[1-8]\)(?=\s)"
)
_LINE_NUMBER_RE = re.compile(r"^\s*[1-8][.)]\s+")

# ---------------------------------------------------------------- dates

_MONTHS_EN = (
    ("jan", r"jan(?:uary)?"),
    ("feb", r"feb(?:ruary)?"),
    ("mar", r"mar(?:ch)?"),
    ("apr", r"apr(?:il)?"),
    ("may", r"may"),
    ("jun", r"june?"),
    ("jul", r"july?"),
    ("aug", r"aug(?:ust)?"),
    ("sep", r"sep(?:t(?:ember)?)?"),
    ("oct", r"oct(?:ober)?"),
    ("nov", r"nov(?:ember)?"),
    ("dec", r"dec(?:ember)?"),
)
_MONTHS_HI: dict[str, int] = {
    "जनवरी": 1,
    "फ़रवरी": 2,
    "फरवरी": 2,
    "मार्च": 3,
    "अप्रैल": 4,
    "मई": 5,
    "जून": 6,
    "जुलाई": 7,
    "अगस्त": 8,
    "सितंबर": 9,
    "सितम्बर": 9,
    "अक्टूबर": 10,
    "अक्तूबर": 10,
    "नवंबर": 11,
    "नवम्बर": 11,
    "दिसंबर": 12,
    "दिसम्बर": 12,
}
_MON = (
    "(?:"
    + "|".join(rf"(?i:{p})\.?(?![A-Za-z])" for _, p in _MONTHS_EN)
    + "|"
    + "|".join(sorted((unicodedata.normalize("NFC", k) for k in _MONTHS_HI), key=len, reverse=True))
    + ")"
)
_NOT_CLOCK = r"(?!\s*(?:[AaPp]\.?\s?[Mm]\b|(?i:hrs?|hours|h)\b|baje|bje|बजे))"
_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
_NUM_DATE_RE = re.compile(r"(?<!\d)(?<!\d:)(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?!\d)")
_DAY_MON_RE = re.compile(
    rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[\s\-/.]*(?:of\s+)?({_MON})(?:[\s\-/,.']+(\d{{4}}|\d{{2}})(?![\d:.]){_NOT_CLOCK})?"
)
_MON_DAY_RE = re.compile(rf"({_MON})[\s\-]+(\d{{1,2}})(?:st|nd|rd|th)?(?![\d:.])(?:,?\s+(\d{{4}})(?!\d){_NOT_CLOCK})?")
_RELATIVE: dict[str, int] = {
    "today": 0,
    "tonight": 0,
    "aaj": 0,
    "आज": 0,
    "tomorrow": 1,
    "tmrw": 1,
    "kal": 1,
    "कल": 1,
    "day after tomorrow": 2,
    "parso": 2,
    "parson": 2,
    "परसों": 2,
}
_RELATIVE_RE = re.compile(
    _L + "(" + "|".join(sorted(map(re.escape, _RELATIVE), key=len, reverse=True)) + ")" + _R, re.IGNORECASE
)
_WEEKDAYS: dict[str, int] = {}
for _i, _names in enumerate(
    (
        "monday somvar somwar सोमवार",
        "tuesday mangalvar mangalwar मंगलवार",
        "wednesday budhvar budhwar बुधवार",
        "thursday guruvar guruwar veervar गुरुवार",
        "friday shukravar shukrawar शुक्रवार",
        "saturday shanivar shaniwar शनिवार",
        "sunday ravivar raviwar itvaar रविवार",
    )
):
    for _n in _names.split():
        _WEEKDAYS[_n] = _i
_WEEKDAY_RE = re.compile(_L + "(" + "|".join(sorted(_WEEKDAYS, key=len, reverse=True)) + ")" + _R, re.IGNORECASE)
_BOOKING_DATE_RE = re.compile(r"(?i:\b(?:book(?:ed|ing)?|issued|transaction|generated|printed|purchased)\b)")
_DATE_LABEL_RE = re.compile(
    r"(?i:\b(?:doj|date\s+of\s+journey|journey\s+date|travel\s+date|departure\s+date|flight\s+date|date)\b)"
)

# ---------------------------------------------------------------- times

_PERIODS: dict[str, str] = {
    "subah": "morning",
    "subha": "morning",
    "savere": "morning",
    "sawere": "morning",
    "सुबह": "morning",
    "सवेरे": "morning",
    "dopahar": "afternoon",
    "dopehar": "afternoon",
    "dophar": "afternoon",
    "दोपहर": "afternoon",
    "shaam": "evening",
    "sham": "evening",
    "शाम": "evening",
    "raat": "night",
    "rat": "night",
    "रात": "night",
}
_PERIOD_ALT = "|".join(sorted(_PERIODS, key=len, reverse=True))
_BAJE = r"(?:baje|bje|बजे)"
_NOT_AFTER_NUMBER = r"(?<!\d)(?<!\d[:.])"
_TIME_PARTS = (
    rf"{_L}(?P<p1>{_PERIOD_ALT})\s*(?:(?:ko|को|ke|के)\s+)?(?P<h1>\d{{1,2}})(?:[:.](?P<m1>[0-5]\d))?"
    rf"(?:\s*{_BAJE})?(?![\d:])",
    rf"{_NOT_AFTER_NUMBER}(?P<h3>\d{{1,2}})(?:[:.](?P<m3>[0-5]\d))?\s*(?P<ap>[AaPp])\.?\s?[Mm]\.?(?![A-Za-z])",
    rf"{_NOT_AFTER_NUMBER}(?P<h4>[01]\d|2[0-3])[:.]?(?P<m4>[0-5]\d)\s*(?:(?i:hrs?|hours|h))(?![A-Za-z])",
    rf"{_NOT_AFTER_NUMBER}(?P<h5>[01]?\d|2[0-3]):(?P<m5>[0-5]\d)(?!\d|[:.]\d)",
    rf"{_NOT_AFTER_NUMBER}(?P<h2>\d{{1,2}})(?:[:.](?P<m2>[0-5]\d))?\s*{_BAJE}(?:\s*(?P<p2>{_PERIOD_ALT}){_R})?",
    r"\b(?P<noon>(?i:noon|midday))\b",
)
_TIME_RE = re.compile("|".join(_TIME_PARTS), re.IGNORECASE)
_TIME_NC = "(?:" + re.sub(r"\?P<\w+>", "", "|".join(f"(?:{p})" for p in _TIME_PARTS)) + ")"
_DEP_LABEL_RE = re.compile(
    r"(?i:\b(?:dep(?:arture|arts?|t)?|dp|std|etd|leaves?|leaving|chal(?:egi|ti|ega)|boarding\s+time)\b)|छूट|प्रस्थान"
)
_ARR_LABEL_RE = re.compile(r"(?i:\b(?:arr(?:ival|ives?)?|sta|eta|reach(?:es)?|pahunch\w*)\b)|पहुँच|पहुंच|आगमन")
_LABEL_WINDOW = 30
# "08:55 AM - 10:05 AM" or "07:10 PM (Jan 9) - 03:13 AM (Jan 10)" (any dash or "to"): departure-arrival, each end
# optionally dated.
_RANGE_DASH = r"\s*(?:[-\u2013\u2014]|(?i:to|till|until))\s*"
_TIME_RANGE_RE = re.compile(
    rf"(?P<t1>{_TIME_NC})(?:\s*\((?P<d1>[^()\n]{{3,24}})\))?{_RANGE_DASH}"
    rf"(?P<t2>{_TIME_NC})(?:\s*\((?P<d2>[^()\n]{{3,24}})\))?"
)
# "(Flight)", "(Train)", "(by air)": the mode tag of a section summary such as "Chennai → Agra (Flight)".
_MODE_TAG_RE = re.compile(r"\((?i:\s*(?:by\s+)?(?:flights?|trains?|air|rail)\s*)\)")

# ---------------------------------------------------------------- appointments and ground legs

_WHAT_WORDS = unicodedata.normalize(
    "NFC",
    r"exam(?:ination)?|pariksha|परीक्षा|इम्तिहान|एग्ज़ाम|एग्जाम|interview|इंटरव्यू|साक्षात्कार"
    r"|wedding|shaadi|shadi|शादी|समारोह|मीटिंग|बैठक|meeting|event|function|ceremony|party|appointment|reporting"
    r"|check[\s\-]?in(?:\s+counter)?(?:\s+(?:closes|close|closing|ends))?|चेक[\s\-]?इन"
    r"|boarding\s+gate\s+closes|gate\s+closes",
)
_APPT_RES = (
    re.compile(
        r"(?:\b(?:must|need\s+to|needs\s+to|have\s+to|has\s+to|should|got\s+to|want\s+to|will)\s+)?"
        r"\b(?:be|reach|get|arrive|report)\b(?:\s+(?:to|at|in))?(?:\s+the)?"
        r"(?:\s+(?P<place>[^,;\n]{1,60}?))?\s+(?:by|before|latest\s+by|no\s+later\s+than)\s+"
        rf"(?P<time>{_TIME_NC})",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?<![\w{_DEVA}])(?P<what>{_WHAT_WORDS})(?:\s+(?:centre|center|hall|venue))?"
        r"(?:\s+(?:at|in)\s+(?P<place>[^,;\n\d]{1,60}?))?"
        r"(?:\s+(?:kal|aaj|कल|आज|tomorrow|today))?"
        r"\s*(?:is\s+)?(?:at|by|on|from|starts(?:\s+at)?|closes(?:\s+at)?|:|-)?\s*"
        rf"(?P<time>{_TIME_NC})",
        re.IGNORECASE,
    ),
    # "10 baje exam hai", "10 बजे परीक्षा है": the time first, then what it is for.
    re.compile(
        rf"(?P<time>{_TIME_NC})\s*(?:(?:ka|ki|ko|par|pe|का|की|को|पर)\s+)?(?P<what>{_WHAT_WORDS})"
        r"(?:\s+(?:centre|center|hall|venue))?(?=\s|,|\.|।|$)",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?P<time>{_TIME_NC})\s*(?:tak|तक|se\s+pehle|से\s+पहले)\s*(?P<place>[^,;\n।\d]{{0,40}}?)\s*"
        r"(?:pahunchna|pahuchna|pohonchna|pahunchana|pahunch\w*|पहुँच|पहुंच|reach\w*)",
        re.IGNORECASE,
    ),
)
# What an appointment is for, read from its "what" word or, when the clause has none, from its place words.
# Flight words count only here (never as a "what" word): "उड़ान सुबह 6 बजे" is the flight, not a check-in.
_PURPOSES: tuple[tuple[str, What], ...] = (
    (r"(?i:\bcheck[\s\-]?in\b|\bgate\b)|चेक[\s\-]?इन|फ़्लाइट|फ्लाइट|उड़ान", "check-in"),
    (r"(?i:\b(?:exam(?:ination)?s?|pariksha)\b)|परीक्षा|इम्तिहान|एग्ज़ाम|एग्जाम", "exam"),
    (r"(?i:\binterview\b)|इंटरव्यू|साक्षात्कार", "interview"),
    (r"(?i:\b(?:wedding|shaadi|shadi|meeting|event|function|ceremony|party)\b)|शादी|समारोह|मीटिंग|बैठक", "event"),
)
_WHAT_MAP: tuple[tuple[re.Pattern[str], What], ...] = tuple(
    (re.compile(unicodedata.normalize("NFC", rx)), what) for rx, what in _PURPOSES
)
_ANY_PURPOSE_RE = re.compile("|".join(f"(?:{rx.pattern})" for rx, _ in _WHAT_MAP))
# Words that only join a purpose to the sentence ("परीक्षा में", "for the exam", "shaadi ke liye").
_PLACE_FILLER = frozenset(
    _words("the my a an for at in to on mein me par tak ko se ke ki ka liye lie apna apni apne")
) | frozenset(unicodedata.normalize("NFC", w) for w in _words("में पर तक को से के की का लिए मेरी मेरा मेरे अपनी अपना अपने"))
_PURPOSE_BEFORE_RE = re.compile(
    f"(?:{_ANY_PURPOSE_RE.pattern})"
    + unicodedata.normalize("NFC", r"(?:\s+(?:के\s+लिए|में|पर|को|(?i:ke\s+liye|mein|me|par|ko|for)))?\s*$")
)
_TRAILING_POSTPOSITION_RE = re.compile(
    unicodedata.normalize("NFC", r"(?:^|\s+)(?:में|पर|तक|के\s+लिए|को|से|mein|me|par|tak|ko|se|ke\s+liye)$"),
    re.IGNORECASE,
)
_DURATION_RE = re.compile(
    r"(?<![\d:.])(?:(?P<h>\d{1,2}(?:\.\d)?)\s*(?:hours?|hrs?|ghante|ghanta|घंटे|घंटा)"
    r"(?:\s*(?:and\s+|aur\s+|और\s+)?(?P<hm>\d{1,2})\s*(?:minutes?|mins?|मिनट))?"
    r"|(?P<m>\d{1,3})\s*(?:minutes?|mins?|मिनट)"
    rf"|(?P<half>half\s+an\s+hour|aadha\s+ghanta|आधा\s+घंटा)){_R}",
    re.IGNORECASE,
)
_GROUND_MODE_RE = re.compile(
    rf"{_L}(?P<mode>taxi|cab|auto|rickshaw|walk(?:ing)?|metro|bus|drive|car|ola|uber|by\s+road"
    rf"|टैक्सी|कैब|ऑटो|मेट्रो|बस|पैदल){_R}",
    re.IGNORECASE,
)
_NOT_GROUND_RE = re.compile(
    r"(?i:\b(?:late|delay(?:ed)?|journey|safar|flight|train|before|early|duration)\b)|लेट|देर|सफर|यात्रा|पहले"
)
_GROUND_FILLER = frozenset(
    _words(
        "then phir fir about around approx approximately lagbhag ka ki ke rasta transfer travel ride gap "
        "ground and aur hai lagenge lagega takes take by the a to se "
    )
) | frozenset({"लगभग", "का", "की", "के", "रास्ता", "और", "लगेंगे", "लगेगा", "है", "फिर", "से"})


# ---------------------------------------------------------------- scrub


def scrub(text: str) -> tuple[str, list[Discarded]]:
    """Text with PNRs, booking references, names, phone numbers and emails replaced by "[removed]".

    Returns the cleaned text and how many of each kind were removed (counts only, never the values).
    """
    counts: dict[DiscardKind, int] = dict.fromkeys(_DISCARD_ORDER, 0)
    cleaned = _normalise(text)

    def sub(pattern: re.Pattern[str], kind: DiscardKind, value: str, group: int = 0) -> str:
        def repl(m: re.Match[str]) -> str:
            counts[kind] += 1
            if group == 0:
                return REMOVED
            whole = m.group(0)
            return whole[: m.start(group) - m.start()] + REMOVED + whole[m.end(group) - m.start() :]

        return pattern.sub(repl, value)

    cleaned = sub(_EMAIL_RE, "email", cleaned)
    cleaned = sub(_PNR_RE, "pnr", cleaned, 1)
    cleaned = sub(_REF_RE, "booking-ref", cleaned, 1)
    cleaned = sub(_PHONE_LABEL_RE, "phone", cleaned, 1)
    cleaned = sub(_PHONE_RE, "phone", cleaned)
    cleaned = sub(_TEN_DIGITS_RE, "pnr", cleaned)
    cleaned, names = _scrub_names(cleaned)
    counts["name"] += names
    return cleaned, [Discarded(kind, counts[kind]) for kind in _DISCARD_ORDER if counts[kind]]


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFC", text).translate(_DIGITS).replace("\r\n", "\n").replace("\r", "\n")


def _scrub_names(text: str) -> tuple[str, int]:
    """Names after a label ("Name:", "Passenger", "यात्री"), after a title ("Mr", "Smt") or before "+1"."""
    spans: list[tuple[int, int]] = []
    for m in _TITLE_RE.finditer(text):
        end = _name_end(text, m.end(), need_capital=True)
        if end is not None:
            spans.append((m.end(), end))
    for m in _NAME_LABEL_RE.finditer(text):
        if _NAME_BEFORE_SKIP.search(text[max(0, m.start() - 12) : m.start()]):
            continue  # "Train Name", "Station name": not a person
        end = _name_end(text, m.end(), need_capital=False)
        if end is not None:
            spans.append((m.end(), end))
    for m in _PASSENGER_ROW_RE.finditer(text):
        spans.append((m.start(1), m.end(1)))
    for m in _PLUS_NAME_RE.finditer(text):
        if not any(_is_alias(tok) for tok in m.group(1).split()):
            spans.append((m.start(1), m.end(1)))
    merged = _merge_spans(spans)
    out: list[str] = []
    last = 0
    for start, end in merged:
        out.append(text[last:start])
        out.append(REMOVED)
        last = end
    out.append(text[last:])
    return "".join(out), len(merged)


def _is_alias(token: str) -> bool:
    return _key(token) in CITY_ALIASES


def _name_end(text: str, pos: int, need_capital: bool) -> int | None:
    """End of up to four name words starting at `pos`; None when no name is there."""
    end: int | None = None
    count = 0
    cursor = pos
    while count < _NAME_MAX_TOKENS:
        m = _TOKEN_RE.match(text, cursor)
        if m is None:
            break
        token = m.group(1) or m.group(2) or ""
        bare = token.rstrip(".").lower()
        if bare in _NAME_STOP or _is_alias(bare) or text.startswith(REMOVED, m.start(1) if m.group(1) else cursor):
            break
        if count == 0 and need_capital and token[0].isascii() and not token[0].isupper():
            return None
        if count > 0 and re.fullmatch(r"[A-Z]{2,5}", token) and not _all_upper(text[pos:end]):
            break  # a station code after a mixed-case name
        count += 1
        end = m.end()
        cursor = m.end()
        if token.endswith(".") and len(token) > 2:
            break  # "Verma." ends a sentence; "K." is an initial
    return end


def _all_upper(fragment: str) -> bool:
    letters = [c for c in fragment if c.isalpha() and c.isascii()]
    return bool(letters) and all(c.isupper() for c in letters)


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


# ---------------------------------------------------------------- spoken and grouped train numbers
#
# Voice transcripts and people write a train number as "12,230", "12 230", "1 2 2 3 0", "one two two three zero",
# "एक दो दो तीन शून्य" or "बारह हज़ार दो सौ तीस". These are rewritten as plain digits before the number matching runs.
# Only a result of exactly five digits is written back, so dates, times, fares and PNRs are left as they are.

_EN_NUMBER_WORDS: dict[str, int] = {
    "zero": 0,
    "oh": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_EN_TENS = frozenset({"twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"})
# Hindi in Latin letters, digits only (as people read a number out one digit at a time).
_HINGLISH_DIGITS: dict[str, int] = {
    "shunya": 0,
    "shoonya": 0,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "chhah": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
}
_HI_NUMBER_WORDS: dict[str, int] = {
    unicodedata.normalize("NFC", word): value
    for value, words in (
        (0, "शून्य ज़ीरो जीरो"),
        (1, "एक"),
        (2, "दो"),
        (3, "तीन"),
        (4, "चार"),
        (5, "पाँच पांच"),
        (6, "छह छः छे"),
        (7, "सात"),
        (8, "आठ"),
        (9, "नौ"),
        (10, "दस"),
        (11, "ग्यारह"),
        (12, "बारह"),
        (13, "तेरह"),
        (14, "चौदह"),
        (15, "पंद्रह पन्द्रह"),
        (16, "सोलह"),
        (17, "सत्रह"),
        (18, "अठारह"),
        (19, "उन्नीस"),
        (20, "बीस"),
        (21, "इक्कीस"),
        (22, "बाईस"),
        (23, "तेईस"),
        (24, "चौबीस"),
        (25, "पच्चीस"),
        (26, "छब्बीस"),
        (27, "सत्ताईस"),
        (28, "अट्ठाईस अठाईस"),
        (29, "उनतीस"),
        (30, "तीस"),
        (31, "इकतीस इकत्तीस"),
        (32, "बत्तीस"),
        (33, "तैंतीस"),
        (34, "चौंतीस"),
        (35, "पैंतीस"),
        (36, "छत्तीस"),
        (37, "सैंतीस"),
        (38, "अड़तीस"),
        (39, "उनतालीस"),
        (40, "चालीस"),
        (41, "इकतालीस"),
        (42, "बयालीस"),
        (43, "तैंतालीस"),
        (44, "चवालीस"),
        (45, "पैंतालीस"),
        (46, "छियालीस"),
        (47, "सैंतालीस"),
        (48, "अड़तालीस"),
        (49, "उनचास"),
        (50, "पचास"),
        (51, "इक्यावन"),
        (52, "बावन"),
        (53, "तिरपन"),
        (54, "चौवन"),
        (55, "पचपन"),
        (56, "छप्पन"),
        (57, "सत्तावन"),
        (58, "अट्ठावन"),
        (59, "उनसठ"),
        (60, "साठ"),
        (61, "इकसठ"),
        (62, "बासठ"),
        (63, "तिरसठ"),
        (64, "चौंसठ"),
        (65, "पैंसठ"),
        (66, "छियासठ"),
        (67, "सड़सठ"),
        (68, "अड़सठ"),
        (69, "उनहत्तर"),
        (70, "सत्तर"),
        (71, "इकहत्तर"),
        (72, "बहत्तर"),
        (73, "तिहत्तर"),
        (74, "चौहत्तर"),
        (75, "पचहत्तर"),
        (76, "छिहत्तर"),
        (77, "सतहत्तर"),
        (78, "अठहत्तर"),
        (79, "उन्यासी"),
        (80, "अस्सी"),
        (81, "इक्यासी"),
        (82, "बयासी"),
        (83, "तिरासी"),
        (84, "चौरासी"),
        (85, "पचासी"),
        (86, "छियासी"),
        (87, "सत्तासी"),
        (88, "अट्ठासी"),
        (89, "नवासी"),
        (90, "नब्बे"),
        (91, "इक्यानबे"),
        (92, "बानबे"),
        (93, "तिरानबे"),
        (94, "चौरानबे"),
        (95, "पचानबे"),
        (96, "छियानबे"),
        (97, "सत्तानबे"),
        (98, "अट्ठानबे"),
        (99, "निन्यानबे"),
    )
    for word in words.split()
}
_NUMBER_WORDS: dict[str, int] = {**_EN_NUMBER_WORDS, **_HINGLISH_DIGITS, **_HI_NUMBER_WORDS}
_MULTIPLIERS: dict[str, int] = {
    "hundred": 100,
    "sau": 100,
    unicodedata.normalize("NFC", "सौ"): 100,
    "thousand": 1000,
    "hazaar": 1000,
    "hazar": 1000,
    unicodedata.normalize("NFC", "हज़ार"): 1000,
    unicodedata.normalize("NFC", "हजार"): 1000,
}
_REPEATERS: dict[str, int] = {
    "double": 2,
    "triple": 3,
    unicodedata.normalize("NFC", "डबल"): 2,
    unicodedata.normalize("NFC", "ट्रिपल"): 3,
}
_NUMBER_WORD_RE = re.compile(
    _L
    + "("
    + "|".join(sorted(map(re.escape, {**_NUMBER_WORDS, **_MULTIPLIERS, **_REPEATERS}), key=len, reverse=True))
    + ")"
    + _R,
    re.IGNORECASE,
)
_NUMBER_WORD_GAP_RE = re.compile(r"[\s,\-]*|\s+(?:and|aur|और)\s+", re.IGNORECASE)
TRAIN_NUMBER_DIGITS = 5
_PNR_DIGITS = 10
# Digit groups ("12,230", "12 230", "1 2 2 3 0") not glued to a time, a date or a coach ("B2 34").
_DIGIT_GROUPS_RE = re.compile(r"(?<![\w:./\-])\d{1,4}(?:(?:, ?| )\d{1,4})+(?!\d|[:./\-]\d)")
_GROUP_SPLIT_RE = re.compile(r", ?| ")
_COMMA_NUMBER_RE = re.compile(r"\d{1,2},\d{3}")
# A train cue right before the digits: "train 12 230", "Train No./Name: 1 2 9 5 2", "गाड़ी नंबर 12 230", "no. 12 230".
_NUMBER_CUE_RE = re.compile(
    unicodedata.normalize(
        "NFC",
        r"(?:(?i:\b(?:trn|train|gaadi|gadi)\b)|ट्रेन|गाड़ी)?"
        r"(?:\s*(?:(?i:\b(?:no|number|num)\b)|नंबर|संख्या|नं)\.?)?(?:\s*/\s*(?i:name))?\s*[:#.\-]?\s*$",
    )
)
_CUE_WINDOW = 25


def _normalise_numbers(text: str) -> str:
    """Spoken, written-out and grouped train numbers rewritten as five plain digits; everything else unchanged."""
    return _join_digit_groups(_spoken_numbers(text))


def _spoken_numbers(text: str) -> str:
    runs: list[list[re.Match[str]]] = []
    for m in _NUMBER_WORD_RE.finditer(text):
        if runs and _NUMBER_WORD_GAP_RE.fullmatch(text, runs[-1][-1].end(), m.start()):
            runs[-1].append(m)
        else:
            runs.append([m])
    out: list[str] = []
    last = 0
    for run in runs:
        if len(run) < 2:
            continue
        value = _spoken_value([unicodedata.normalize("NFC", m.group(1)).lower() for m in run])
        if value is None or len(value) != TRAIN_NUMBER_DIGITS:
            continue
        out.append(text[last : run[0].start()])
        out.append(value)
        last = run[-1].end()
    out.append(text[last:])
    return "".join(out)


def _spoken_value(tokens: list[str]) -> str | None:
    """The digits a run of number words stands for, or None when the run is not one number."""
    if any(t in _MULTIPLIERS for t in tokens):
        total = current = 0
        for token in tokens:
            if token in _REPEATERS:
                return None
            if token in _MULTIPLIERS:
                if _MULTIPLIERS[token] == 1000:
                    total += (current or 1) * 1000
                    current = 0
                else:
                    current = (current or 1) * 100
            else:
                current += _NUMBER_WORDS[token]
        return str(total + current)
    parts: list[str] = []
    repeat = 1
    prev_tens = False
    for token in tokens:
        if token in _REPEATERS:
            if repeat != 1:
                return None
            repeat = _REPEATERS[token]
            prev_tens = False
            continue
        value = _NUMBER_WORDS[token]
        if prev_tens and repeat == 1 and 1 <= value <= 9:
            parts[-1] = str(int(parts[-1]) + value)  # "twenty two" is 22
            prev_tens = False
            continue
        if repeat != 1 and value > 9:
            return None
        parts.append(str(value) * repeat)
        prev_tens = token in _EN_TENS and repeat == 1
        repeat = 1
    if repeat != 1:
        return None
    return "".join(parts)


def _join_digit_groups(text: str) -> str:
    out: list[str] = []
    last = 0
    for m in _DIGIT_GROUPS_RE.finditer(text):
        span = _train_number_span(text, m)
        if span is None:
            continue
        start, end = span
        out.append(text[last:start])
        out.append(re.sub(r"\D", "", text[start:end]))
        last = end
    out.append(text[last:])
    return "".join(out)


def _train_number_span(text: str, m: re.Match[str]) -> tuple[int, int] | None:
    """Where the leading groups of `m` make exactly five digits and read as a train number, else None."""
    whole = m.group(0)
    if len(re.sub(r"\D", "", whole)) >= _PNR_DIGITS:
        return None  # a PNR read out in groups: never turned into anything
    count = 0
    end = m.start()
    groups = 0
    for g in re.finditer(r"\d+", whole):
        count += len(g.group(0))
        groups += 1
        end = m.start() + g.end()
        if count >= TRAIN_NUMBER_DIGITS:
            break
    if count != TRAIN_NUMBER_DIGITS or groups < 2:
        return None
    joined = text[m.start() : end]
    line_start = text.rfind("\n", 0, m.start()) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end == -1 else line_end
    before = text[max(line_start, m.start() - _CUE_WINDOW) : m.start()]
    parts = re.findall(r"\d+", joined)
    date_shaped = len(parts) == 3 and int(parts[0]) <= 31 and 1 <= int(parts[1]) <= 12 and len(parts[2]) in (2, 4)
    alone = not date_shaped and not re.search(rf"[\w{_DEVA}]", text[line_start : m.start()] + text[end:line_end])
    cue = _NUMBER_CUE_RE.search(before)
    if _COMMA_NUMBER_RE.fullmatch(joined) or (cue is not None and cue.group(0).strip()) or alone:
        return m.start(), end
    return None


# ---------------------------------------------------------------- places


@dataclass(frozen=True)
class _Place:
    station: str | None
    station_conf: Conf
    airport: str | None
    airport_conf: Conf

    def code(self, mode: Mode) -> str | None:
        return self.station if mode == "train" else self.airport

    def conf(self, mode: Mode) -> Conf:
        return self.station_conf if mode == "train" else self.airport_conf


@dataclass(frozen=True)
class _Mention:
    start: int
    end: int
    place: _Place


class _Places:
    """Station and airport names, codes and aliases, matched in text."""

    def __init__(self, stations: Mapping[str, StationLike], airports: Mapping[str, AirportLike]) -> None:
        self.stations = stations
        self.airports = airports
        entries: dict[str, dict[str, tuple[str, Conf]]] = {}

        def add(name: str, kind: str, code: str, conf: Conf) -> None:
            key = _key(name)
            if not key:
                return
            slot = entries.setdefault(key, {})
            if kind not in slot or _RANK[conf] > _RANK[slot[kind][1]]:
                slot[kind] = (code, conf)

        for station in stations.values():
            add(station.name, "station", station.code, "high")
        city_iata: dict[str, str] = {}
        for airport in airports.values():
            city_iata.setdefault(_key(airport.city), airport.iata)
            add(airport.city, "airport", airport.iata, "high")
        for alias, (city, code) in CITY_ALIASES.items():
            if code is not None and code in stations:
                add(alias, "station", code, "medium")
            iata = city_iata.get(_key(city))
            if iata is not None:
                add(alias, "airport", iata, "high" if _key(alias) == _key(city) else "medium")
        self.lookup: dict[str, _Place] = {}
        for key, slot in entries.items():
            st = slot.get("station")
            ap = slot.get("airport")
            self.lookup[key] = _Place(
                st[0] if st else None, st[1] if st else "low", ap[0] if ap else None, ap[1] if ap else "low"
            )
        names = sorted(self.lookup, key=len, reverse=True)
        alternation = "|".join(re.escape(n).replace(r"\ ", r"\s+") for n in names)
        self.name_re = re.compile(f"{_L}(?:{alternation}){_R}", re.IGNORECASE) if names else None

    def mentions(self, text: str) -> list[_Mention]:
        found: list[_Mention] = []
        taken: list[tuple[int, int]] = []
        if self.name_re is not None:
            for m in self.name_re.finditer(text):
                key = _key(m.group(0))
                if key in _COMMON_WORDS and m.group(0).islower():
                    continue
                place = self.lookup.get(key)
                if place is not None:
                    found.append(_Mention(m.start(), m.end(), place))
                    taken.append((m.start(), m.end()))
        for m in _CODE_RE.finditer(text):
            code = m.group(1)
            if code in _STOP_CODES or any(s < m.end() and m.start() < e for s, e in taken):
                continue
            station = code if code in self.stations else None
            airport = code if len(code) == 3 and code in self.airports else None
            if station or airport:
                found.append(_Mention(m.start(), m.end(), _Place(station, "high", airport, "high")))
        found.sort(key=lambda x: x.start)
        return _merge_brackets(text, found)

    def station_name(self, code: str) -> str | None:
        station = self.stations.get(code)
        return station.name if station is not None else None

    def station_name_hi(self, code: str) -> str | None:
        station = self.stations.get(code)
        value = getattr(station, "nameHi", None) if station is not None else None
        return value if isinstance(value, str) and value else None


def _merge_brackets(text: str, mentions: list[_Mention]) -> list[_Mention]:
    """ "Delhi (DEL)" and "NEW DELHI (NDLS)" are one place: the code in brackets wins where it applies."""
    out: list[_Mention] = []
    for m in mentions:
        if out and re.fullmatch(r"\s*\(\s*", text[out[-1].end : m.start]):
            prev = out[-1]
            end = m.end
            close = re.match(r"\s*\)", text[end:])
            if close:
                end += close.end()
            a, b = prev.place, m.place
            merged = _Place(
                b.station or a.station,
                b.station_conf if b.station else a.station_conf,
                b.airport or a.airport,
                b.airport_conf if b.airport else a.airport_conf,
            )
            out[-1] = _Mention(prev.start, end, merged)
        else:
            out.append(m)
    return out


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


# ---------------------------------------------------------------- dates and times


@dataclass(frozen=True)
class _DateHit:
    start: int
    end: int
    raw: str
    value: date | None
    kind: Literal["explicit", "relative", "weekday"]
    conf: Conf
    labelled: bool


def _find_dates(text: str, today: date) -> list[_DateHit]:
    hits: list[_DateHit] = []
    taken: list[tuple[int, int]] = []

    def add(m: re.Match[str], value: date | None, kind: Literal["explicit", "relative", "weekday"], conf: Conf) -> None:
        if any(s < m.end() and m.start() < e for s, e in taken):
            return
        before = text[max(0, text.rfind("\n", 0, m.start()) + 1, m.start() - 30) : m.start()]
        if _BOOKING_DATE_RE.search(before):
            return  # the day the ticket was booked, not the journey
        taken.append((m.start(), m.end()))
        labelled = bool(_DATE_LABEL_RE.search(before[-25:]))
        hits.append(_DateHit(m.start(), m.end(), m.group(0).strip(), value, kind, conf, labelled))

    for m in _ISO_DATE_RE.finditer(text):
        add(m, _make_date(int(m.group(3)), int(m.group(2)), m.group(1), today), "explicit", "high")
    for m in _NUM_DATE_RE.finditer(text):
        add(m, _make_date(int(m.group(1)), int(m.group(2)), m.group(3), today), "explicit", "high")
    for m in _DAY_MON_RE.finditer(text):
        year = m.group(3)
        add(m, _make_date(int(m.group(1)), _month(m.group(2)), year, today), "explicit", "high" if year else "medium")
    for m in _MON_DAY_RE.finditer(text):
        year = m.group(3)
        add(m, _make_date(int(m.group(2)), _month(m.group(1)), year, today), "explicit", "high" if year else "medium")
    for m in _RELATIVE_RE.finditer(text):
        offset = _RELATIVE[m.group(1).lower()]
        add(m, today + timedelta(days=offset), "relative", "medium")
    for m in _WEEKDAY_RE.finditer(text):
        weekday = _WEEKDAYS[m.group(1).lower()]
        add(m, today + timedelta(days=(weekday - today.weekday()) % 7), "weekday", "medium")
    hits.sort(key=lambda h: h.start)
    return hits


def _month(token: str) -> int:
    token = unicodedata.normalize("NFC", token.strip(". "))
    if token in _MONTHS_HI:
        return _MONTHS_HI[token]
    low = token.lower()[:3]
    return next(i for i, (abbr, _) in enumerate(_MONTHS_EN, start=1) if abbr == low)


def _make_date(day: int, month: int, year_text: str | None, today: date) -> date | None:
    """A calendar date; without a year, the next time that day comes round on or after `today`."""
    if year_text is not None:
        year = int(year_text) + (2000 if len(year_text) == 2 else 0)
        if not today.year - 1 <= year <= today.year + YEARS_AHEAD:
            return None
        return _safe_date(year, month, day)
    for year in range(today.year, today.year + 5):
        candidate = _safe_date(year, month, day)
        if candidate is not None and candidate >= today:
            return candidate
    return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


@dataclass(frozen=True)
class _TimeHit:
    start: int
    end: int
    value: time
    conf: Conf


def _find_times(text: str) -> list[_TimeHit]:
    hits: list[_TimeHit] = []
    for m in _TIME_RE.finditer(text):
        parsed = _time_value(m)
        if parsed is not None:
            hits.append(_TimeHit(m.start(), m.end(), parsed[0], parsed[1]))
    return hits


def _time_value(m: re.Match[str]) -> tuple[time, Conf] | None:
    g = m.groupdict()
    try:
        if g["p1"] is not None:
            return time(_period_hour(g["p1"], int(g["h1"])), int(g["m1"] or 0)), "medium"
        if g["h3"] is not None:
            hour = int(g["h3"])
            if not 1 <= hour <= 12:
                return None
            return time(hour % 12 + (12 if g["ap"] in "Pp" else 0), int(g["m3"] or 0)), "medium"
        if g["h4"] is not None:
            return time(int(g["h4"]), int(g["m4"])), "medium"
        if g["h5"] is not None:
            return time(int(g["h5"]), int(g["m5"])), "medium"
        if g["h2"] is not None:
            hour = int(g["h2"])
            if g["p2"] is not None:
                return time(_period_hour(g["p2"], hour), int(g["m2"] or 0)), "medium"
            if 1 <= hour <= 6:
                hour += 12  # "3 baje" with no part of the day: afternoon is the usual reading
            return time(hour, int(g["m2"] or 0)), "low"
        if g["noon"] is not None:
            return time(12, 0), "medium"
    except ValueError:
        return None
    return None


def _period_hour(word: str, hour: int) -> int:
    period = _PERIODS.get(word.lower(), _PERIODS.get(word, "morning"))
    if period == "morning":
        return hour if hour < 12 else 0
    if period == "afternoon":
        return hour + 12 if 1 <= hour <= 6 else hour
    if period == "evening":
        return hour + 12 if hour < 12 else hour
    if hour == 12:
        return 0
    return hour + 12 if 6 <= hour <= 11 else hour


def _label_of(text: str, start: int) -> Literal["dep", "arr"] | None:
    """Which label ("Dep", "Arrival", "पहुँच"...) stands right before a time on its line, if any."""
    line_start = text.rfind("\n", 0, start) + 1
    window = text[max(line_start, start - _LABEL_WINDOW) : start]
    dep = [m.end() for m in _DEP_LABEL_RE.finditer(window)]
    arr = [m.end() for m in _ARR_LABEL_RE.finditer(window)]
    if not dep and not arr:
        return None
    return "dep" if max(dep, default=-1) > max(arr, default=-1) else "arr"


# ---------------------------------------------------------------- reading a transport leg


@dataclass
class _Value:
    value: str
    conf: Conf


_Day = date  # the `date` field of _Transport shadows the type inside the class body


@dataclass
class _Transport:
    start: int
    text: str
    mode: Mode = "train"
    number: _Value | None = None
    from_: _Value | None = None
    to: _Value | None = None
    date: date | None = None
    date_conf: Conf = "low"
    dep: tuple[time, Conf] | None = None
    arr: tuple[time, Conf] | None = None
    arr_date: _Day | None = None  # when the text dates the arrival itself ("03:13 AM (Jan 10)")
    notes: list[str] = field(default_factory=list)
    lang: Lang = "en"


def _numbers(text: str) -> list[tuple[int, int, Mode, str, Conf]]:
    """Train and flight numbers in order: (start, end, mode, number, confidence)."""
    out: list[tuple[int, int, Mode, str, Conf]] = []
    for m in _FLIGHT_RE.finditer(text):
        out.append((m.start(), m.end(), "flight", f"{m.group(1).upper()} {m.group(2)}", "high"))
    for m in _TRAIN_LABEL_RE.finditer(text):
        out.append((m.start(), m.end(), "train", m.group(1), "high"))
    for m in _TRAIN_BARE_RE.finditer(text):
        if any(s <= m.start() < e for s, e, *_ in out):
            continue
        if _MONEY_BEFORE_RE.search(text[max(0, m.start() - 14) : m.start()]):
            continue
        out.append((m.start(), m.end(), "train", m.group(1), "medium"))
    out.sort(key=lambda n: n[0])
    return out


def _has_pair(text: str, places: _Places) -> bool:
    mentions = places.mentions(text)
    return any(_is_connector(text[a.end : b.start]) and (a.place != b.place) for a, b in itertools.pairwise(mentions))


def _is_connector(gap: str) -> bool:
    cleaned = _TIME_RE.sub(" ", gap)
    cleaned = cleaned.strip(" \t\n:()[]").lower()
    return re.sub(r"\s+", " ", cleaned) in _CONNECTORS


def _mask(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        for i in range(start, min(end, len(chars))):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def _read_transport(piece_start: int, text: str, places: _Places, today: date, lang: Lang = "en") -> _Transport:
    leg = _Transport(start=piece_start, text=text, lang=lang)
    numbers = _numbers(text)
    train_name = _TRAIN_NAME_RE.search(text)
    if numbers:
        first = numbers[0]
        leg.mode = first[2]
        leg.number = _Value(first[3], first[4])
        if len({n[3] for n in numbers}) > 1:
            leg.notes.append(_note(lang, "two_numbers", first=numbers[0][3], second=numbers[1][3]))
    elif _FLIGHT_WORD_RE.search(text):
        leg.mode = "flight"
    masked = _mask(text, [(n[0], n[1]) for n in numbers] + ([train_name.span()] if train_name else []))
    mentions = places.mentions(masked)
    if not numbers and not _FLIGHT_WORD_RE.search(text):
        has_station = any(m.place.station for m in mentions)
        has_airport = any(m.place.airport for m in mentions)
        if has_airport and not has_station:
            leg.mode = "flight"
        elif mentions:
            leg.notes.append(_note(lang, "no_number"))
    if leg.mode == "train" and leg.number is None and train_name is not None:
        leg.notes.append(_note(lang, "train_named_no_number", name=train_name.group(0).strip()))
    _read_route(leg, masked, mentions)
    span = _read_range(leg, masked, today)
    if span is not None:
        # The range's times and dates are read; any other time on the line (a later "(departs CDG at 03:30 AM)")
        # is not this leg's departure or arrival.
        masked = _mask(masked, [span])
        if leg.date is None:
            _read_date(leg, masked, today)
    else:
        _read_date(leg, masked, today)
        _read_times(leg, masked)
    return leg


def _read_range(leg: _Transport, text: str, today: date) -> tuple[int, int] | None:
    """A "departs - arrives" time range: the first one on the line, with the date written beside either end."""
    m = _TIME_RANGE_RE.search(text)
    if m is None:
        return None
    t1, t2 = _TIME_RE.fullmatch(m.group("t1")), _TIME_RE.fullmatch(m.group("t2"))
    v1 = _time_value(t1) if t1 else None
    v2 = _time_value(t2) if t2 else None
    if v1 is None or v2 is None:
        return None
    leg.dep, leg.arr = v1, v2

    def day(raw: str | None) -> tuple[date, Conf] | None:
        if raw is None:
            return None
        hit = next((h for h in _find_dates(raw, today) if h.value is not None and h.kind == "explicit"), None)
        return (hit.value, hit.conf) if hit and hit.value else None

    d1, d2 = day(m.group("d1")), day(m.group("d2"))
    if d1 is not None:
        leg.date, leg.date_conf = d1
    if d2 is not None:
        leg.arr_date = d2[0]
    return m.span()


def _read_route(leg: _Transport, text: str, mentions: list[_Mention]) -> None:
    mode = leg.mode
    valid = [m for m in mentions if m.place.code(mode)]
    pairs = [
        (a, b)
        for a, b in itertools.pairwise(valid)
        if _is_connector(text[a.end : b.start]) and a.place.code(mode) != b.place.code(mode)
    ]
    if pairs:
        a, b = pairs[0]
        leg.from_ = _Value(a.place.code(mode) or "", a.place.conf(mode))
        leg.to = _Value(b.place.code(mode) or "", b.place.conf(mode))
        if len({(p.place.code(mode), q.place.code(mode)) for p, q in pairs}) > 1:
            leg.notes.append(_note(leg.lang, "two_routes"))
    else:
        for m in valid:
            code = m.place.code(mode) or ""
            before = text[max(0, m.start - 30) : m.start]
            after = text[m.end : m.end + 14]
            if leg.from_ is None and _FROM_LABEL_RE.search(before):
                leg.from_ = _Value(code, "high")
            elif leg.to is None and _TO_LABEL_RE.search(before):
                leg.to = _Value(code, "high")
            elif leg.from_ is None and re.match(rf"\s*(?:se|से){_R}", after, re.IGNORECASE):
                leg.from_ = _Value(code, "medium")
            elif leg.to is None and re.match(rf"\s*(?:tak|तक|ko|को|jaana|jana|जाना){_R}", after, re.IGNORECASE):
                leg.to = _Value(code, "medium")
            elif leg.from_ is None and re.match(r"\s*(?:to\b|-|\u2192)", after, re.IGNORECASE):
                leg.from_ = _Value(code, "medium")
        codes = list(dict.fromkeys(m.place.code(mode) or "" for m in valid))
        if leg.from_ is None and leg.to is None and len(codes) == 2:
            leg.from_ = _Value(codes[0], "low")
            leg.to = _Value(codes[1], "low")
            leg.notes.append(_note(leg.lang, "route_guessed", start=codes[0], end=codes[1]))
    for m in valid:
        if _BOARDING_RE.search(text[max(0, m.start - 25) : m.start]):
            code = m.place.code(mode) or ""
            if leg.from_ is not None and leg.from_.value != code:
                leg.notes.append(_note(leg.lang, "boarding_differs", code=code, start=leg.from_.value))
            leg.from_ = _Value(code, "high")
            break
    if mode == "train":
        # A station code our station list does not have yet, but written right after an explicit "From:" or "To:"
        # label (an e-ticket line such as "From: NDLS To: MMCT"): taken at medium confidence, with a note. The
        # assessment checks it against the train's schedule.
        for lm in _LABELLED_CODE_RE.finditer(text):
            label, code = lm.group("label"), lm.group("code")
            is_to = _TO_LABEL_RE.search(label + " ") is not None and _FROM_LABEL_RE.search(label + " ") is None
            if is_to and leg.to is None:
                leg.to = _Value(code, "medium")
                leg.notes.append(_note(leg.lang, "unlisted_code", code=code))
            elif not is_to and leg.from_ is None:
                leg.from_ = _Value(code, "medium")
                leg.notes.append(_note(leg.lang, "unlisted_code", code=code))
    if leg.from_ is not None and leg.to is not None and leg.from_.value == leg.to.value:
        leg.notes.append(_note(leg.lang, "same_place"))


def _read_date(leg: _Transport, text: str, today: date) -> None:
    hits = _find_dates(text, today)
    for bad in (h for h in hits if h.value is None):
        leg.notes.append(_note(leg.lang, "bad_date", raw=bad.raw))
    good = [h for h in hits if h.value is not None]
    explicit = [h for h in good if h.kind == "explicit"]
    pool = explicit or [h for h in good if h.kind == "relative"] or [h for h in good if h.kind == "weekday"]
    if not pool:
        return
    labelled = [h for h in pool if h.labelled]
    chosen = labelled[0] if labelled else pool[0]
    if len({h.value for h in pool}) > 1:
        leg.notes.append(_note(leg.lang, "two_dates_labelled" if labelled else "two_dates"))
    leg.date = chosen.value
    leg.date_conf = "high" if chosen.labelled and chosen.conf == "high" else chosen.conf
    if leg.date is not None and leg.date < today:
        leg.notes.append(_note(leg.lang, "date_past", date=leg.date.isoformat()))


def _read_times(leg: _Transport, text: str) -> None:
    hits = _find_times(text)
    dep: tuple[time, Conf] | None = None
    arr: tuple[time, Conf] | None = None
    unlabelled: list[_TimeHit] = []
    for hit in hits:
        label = _label_of(text, hit.start)
        if label == "dep" and dep is None:
            dep = (hit.value, "high")
        elif label == "arr" and arr is None:
            arr = (hit.value, "high")
        elif label is None:
            unlabelled.append(hit)
    if dep is None and unlabelled:
        first = unlabelled.pop(0)
        dep = (first.value, first.conf)
        if arr is None and len(unlabelled) == 1:
            arr = (unlabelled[0].value, "medium" if leg.mode == "flight" else "low")
        elif unlabelled:
            leg.notes.append(_note(leg.lang, "several_times"))
    leg.dep = dep
    leg.arr = arr


# ---------------------------------------------------------------- appointments and ground


@dataclass
class _Appointment:
    start: int
    place_text: str
    at: time
    time_conf: Conf
    what: What
    clause: str
    place_before: str = ""
    extra: list[str] = field(default_factory=list)


@dataclass
class _Ground:
    start: int
    minutes: int
    note: str | None


def _find_appointments(chunk: str) -> list[tuple[int, int, _Appointment]]:
    found: list[tuple[int, int, _Appointment]] = []
    for pattern in _APPT_RES:
        for m in pattern.finditer(chunk):
            if any(s < m.end() and m.start() < e for s, e, _ in found):
                continue
            times = _find_times(m.group("time"))
            if not times:
                continue
            groups = m.groupdict()
            what_text = groups.get("what") or groups.get("place") or ""
            what: What = next((w for rx, w in _WHAT_MAP if rx.search(what_text)), "other")
            clause_start = max(chunk.rfind(",", 0, m.start()) + 1, 0)
            clause_end = chunk.find(",", m.end())
            clause = chunk[clause_start : clause_end if clause_end != -1 else len(chunk)]
            before = chunk[clause_start : m.start()]
            lead = _PURPOSE_BEFORE_RE.search(before) if what == "other" and not groups.get("what") else None
            if lead is not None:  # "परीक्षा के लिए 10 बजे तक पहुँचना है": the purpose comes before the time
                what = next((w for rx, w in _WHAT_MAP if rx.search(lead.group(0))), "other")
            place = (groups.get("place") or "").strip()
            found.append(
                (
                    m.start(),
                    m.end(),
                    _Appointment(m.start(), place, times[0].value, times[0].conf, what, clause, before),
                )
            )
    found.sort(key=lambda f: f[0])
    return found


def _find_grounds(chunk: str) -> list[tuple[int, int, _Ground]]:
    found: list[tuple[int, int, _Ground]] = []
    for m in _DURATION_RE.finditer(chunk):
        minutes = _minutes(m)
        if minutes is None or not 0 < minutes <= MAX_GROUND_MINUTES:
            continue
        clause_start = chunk.rfind(",", 0, m.start()) + 1
        clause_end = chunk.find(",", m.end())
        clause_end = len(chunk) if clause_end == -1 else clause_end
        clause = chunk[clause_start:clause_end]
        if _NOT_GROUND_RE.search(clause):
            continue
        mode = _GROUND_MODE_RE.search(chunk, clause_start, clause_end)
        if mode is not None:
            start, end = min(m.start(), mode.start()), max(m.end(), mode.end())
            found.append((start, end, _Ground(start, minutes, mode.group("mode").lower())))
            continue
        rest = (chunk[clause_start : m.start()] + " " + chunk[m.end() : clause_end]).lower()
        words = re.findall(rf"[a-z{_DEVA}]+", rest)
        if all(w in _GROUND_FILLER for w in words) and not _numbers(rest) and not _find_times(rest):
            found.append((clause_start, clause_end, _Ground(m.start(), minutes, None)))
    return found


def _minutes(m: re.Match[str]) -> int | None:
    if m.group("half"):
        return 30
    if m.group("m"):
        return int(m.group("m"))
    if m.group("h"):
        return round(float(m.group("h")) * 60) + int(m.group("hm") or 0)
    return None


# ---------------------------------------------------------------- splitting into pieces


@dataclass
class _Piece:
    kind: Literal["transport", "context", "appt", "ground"]
    start: int
    text: str = ""
    appt: _Appointment | None = None
    ground: _Ground | None = None
    section: tuple[date, Conf] | None = None  # the date of the section header above a numbered leg


def _chunks(text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    last = 0
    for m in _SPLIT_RE.finditer(text):
        out.append((last, text[last : m.start()]))
        last = m.end()
    out.append((last, text[last:]))
    cleaned: list[tuple[int, str]] = []
    for start, chunk in out:
        numbered = _LINE_NUMBER_RE.match(chunk)
        if numbered:
            chunk = " " * numbered.end() + chunk[numbered.end() :]
        if chunk.strip():
            cleaned.append((start, chunk))
    return cleaned


def _pieces(text: str, places: _Places) -> list[_Piece]:
    pieces: list[_Piece] = []
    for start, chunk in _chunks(text):
        appts = _find_appointments(chunk)
        rest = _mask(chunk, [(s, e) for s, e, _ in appts])
        grounds = _find_grounds(rest)
        rest = _mask(rest, [(s, e) for s, e, _ in grounds])
        chunk_pieces = [_Piece("appt", start + s, appt=a) for s, _, a in appts]
        chunk_pieces += [_Piece("ground", start + g.start, ground=g) for _, _, g in grounds]
        for offset, part in _split_numbers(rest):
            if not re.search(rf"[\w{_DEVA}]", part.replace(REMOVED, "")):
                continue
            first = next((i for i, c in enumerate(part) if not c.isspace()), 0)
            kind: Literal["transport", "context"] = (
                "transport" if _numbers(part) or _has_pair(part, places) else "context"
            )
            if kind == "context" and appts and not _numbers(part):
                for _, _, a in appts:
                    a.extra.append(part)
                continue
            chunk_pieces.append(_Piece(kind, start + offset + first, text=part))
        pieces.extend(chunk_pieces)
    pieces.sort(key=lambda p: p.start)
    return pieces


def _split_numbers(text: str) -> list[tuple[int, str]]:
    """One part per train or flight number when a line holds several ("12230 NDLS-LKO, 15007 LKO-BSB")."""
    numbers = _numbers(text)
    cuts = [0]
    seen: set[str] = set()
    prev_end = 0
    for start, end, _, number, _ in numbers:
        if seen and number not in seen:
            comma = text.rfind(",", prev_end, start)
            cuts.append(comma + 1 if comma != -1 else start)
        seen.add(number)
        prev_end = end
    cuts.append(len(text))
    return [(cuts[i], text[cuts[i] : cuts[i + 1]]) for i in range(len(cuts) - 1)]


def _sections(pieces: list[_Piece], places: _Places, today: date, lang: Lang = "en") -> list[_Piece]:
    """Section headers and titles of a multi-day itinerary.

    A line with no train or flight number that is followed by numbered legs is a section header when it carries a
    date, an "A → B" summary of the legs under it, or a mode tag ("(Flight)"): it is not a leg itself, and its date
    (the first, for "Sat, Jan 9 - Sun, Jan 10") dates every numbered leg under it that has no date of its own, until
    the next header. A line with a date range and no place or number (a title such as "TRAVEL SCHEDULE (JAN 9 -
    JAN 17)") sets nothing. A plain date line under a leg ("Date: 15 Jan") still belongs to that leg."""
    out: list[_Piece] = []
    section: tuple[date, Conf] | None = None
    for index, piece in enumerate(pieces):
        if piece.kind not in ("transport", "context") or _numbers(piece.text):
            if piece.kind == "transport" and section is not None:
                piece.section = section
            out.append(piece)
            continue
        dates = [h for h in _find_dates(piece.text, today) if h.value is not None and h.kind != "relative"]
        explicit = [h for h in dates if h.kind == "explicit"] or dates
        has_places = bool(places.mentions(_mask(piece.text, [(h.start, h.end) for h in dates])))  # "JAN" is a code
        nxt = next((p for p in pieces[index + 1 :] if p.kind != "context"), None)
        numbered_below = nxt is not None and nxt.kind == "transport" and bool(_numbers(nxt.text))
        title = len({h.value for h in explicit}) > 1 and not has_places and not _find_times(piece.text)
        if title and (not numbered_below or (nxt is not None and nxt.kind == "transport" and not _numbers(nxt.text))):
            continue  # a title with the whole trip's date range (headers or nothing below it, not a numbered leg)
        if nxt is None or not numbered_below:
            out.append(piece)
            continue
        summary = piece.kind == "transport" or bool(_MODE_TAG_RE.search(piece.text)) or "|" in piece.text
        if not summary and explicit:
            # A bare date line between legs heads the legs below it when the leg above is already dated (or there is
            # none); otherwise it is that leg's date ("6E 584 ATQ-DEL" then "Date: 15 Jan").
            above = next((p for p in reversed(out) if p.kind == "transport"), None)
            summary = (
                above is None
                or above.section is not None
                or (_read_transport(above.start, above.text, places, today, lang).date is not None)
            )
        if piece.kind == "transport" and not explicit and not _MODE_TAG_RE.search(piece.text):
            # "DEL to LKO" then "Flight 6E 2135": the route of the numbered leg below, unless that leg has its own.
            following = _read_transport(nxt.start, nxt.text, places, today, lang)
            summary = following.from_ is not None and following.to is not None
        if not summary or (piece.kind == "context" and not explicit):
            out.append(piece)
            continue
        if piece.kind == "transport" and explicit:
            following = _read_transport(nxt.start, nxt.text, places, today, lang)
            if following.from_ is None or following.to is None:
                out.append(piece)  # the leg below needs this line's route: keep the two joined
                continue
        first = explicit[0] if explicit else None
        section = (first.value, first.conf) if first is not None and first.value is not None else None
    return out


def _attach_context(pieces: list[_Piece]) -> list[_Piece]:
    """Lines with only a date, a time or a single labelled place belong to the leg before them (or the first)."""
    out: list[_Piece] = []
    pending: list[str] = []
    for piece in pieces:
        if piece.kind != "context":
            if piece.kind in ("transport", "appt") and pending:
                _add_text(piece, pending)
                pending = []
            out.append(piece)
            continue
        target = next((p for p in reversed(out) if p.kind in ("transport", "appt")), None)
        if target is None:
            pending.append(piece.text)
        else:
            _add_text(target, [piece.text])
    return out


def _add_text(piece: _Piece, texts: list[str]) -> None:
    if piece.kind == "transport":
        piece.text = "\n".join([piece.text, *texts])
    elif piece.appt is not None:
        piece.appt.extra.extend(texts)


def _merge_transport(pieces: list[_Piece], places: _Places, today: date, lang: Lang = "en") -> list[_Piece]:
    """Join neighbouring transport parts that complete each other ("Flight 6E 2135" then "DEL to LKO")."""
    out: list[_Piece] = []
    for piece in pieces:
        if out and piece.kind == "transport" and out[-1].kind == "transport":
            a = _read_transport(out[-1].start, out[-1].text, places, today, lang)
            b = _read_transport(piece.start, piece.text, places, today, lang)
            if _complementary(a, b):
                out[-1].text = out[-1].text + "\n" + piece.text
                out[-1].section = out[-1].section or piece.section
                continue
        out.append(piece)
    return out


def _complementary(a: _Transport, b: _Transport) -> bool:
    if a.number is not None and b.number is not None:
        return False
    for x, y in ((a.from_, b.from_), (a.to, b.to)):
        if x is not None and y is not None and x.value != y.value:
            return False
    return not (a.date is not None and b.date is not None and a.date != b.date)


# ---------------------------------------------------------------- building the result

_Item = _Transport | _Appointment | _Ground


@dataclass
class _Built:
    leg: JourneyLeg
    fields: list[tuple[str, str, Conf]]
    missing: list[str]


def parse_text(
    text: str,
    today: date,
    stations: Mapping[str, StationLike],
    airports: Mapping[str, AirportLike],
    lang: Lang = "en",
    input_kind: InputKind = "text",
    aliases: Mapping[str, str] | None = None,
) -> ParseResult:
    """Legs, per-field confidence, missing fields and notes read from pasted travel text. Never raises.
    `aliases` maps old station codes to current ones (DataSet.station_aliases); OUR_ALIASES when not given."""
    notes: list[str] = []
    raw = text if isinstance(text, str) else ""
    if len(raw) > MAX_CHARS:
        cut = raw[:MAX_CHARS]
        space = max(cut.rfind(" "), cut.rfind("\n"))
        raw = cut[:space] if space > MAX_CHARS // 2 else cut
        notes.append(_note(lang, "text_too_long", max_chars=MAX_CHARS))
    try:
        cleaned, discarded = scrub(raw)
    except Exception:  # pragma: no cover - a safety net: never return text that was not scrubbed
        return ParseResult([], [], [], [], [*notes, _note(lang, "unreadable")], input_kind, [], None)
    try:
        legs, fields, missing, more = _parse(cleaned, today, stations, airports, lang, aliases)
    except Exception:  # pragma: no cover - odd input must never break the caller
        legs, fields, missing, more = [], [], [], [_note(lang, "unreadable")]
    notes.extend(more)
    return ParseResult(
        legs=legs,
        fields=fields,
        missing=missing,
        discarded=discarded,
        notes=list(dict.fromkeys(notes)),
        input=input_kind,
        sources=[],
        # Never returned: free text can hold personal data the scrubber does not know (a name in a sentence, an
        # Aadhaar or UPI id). Only the fields the parser read come back.
        recognisedText=None,
    )


def _parse(
    text: str,
    today: date,
    stations: Mapping[str, StationLike],
    airports: Mapping[str, AirportLike],
    lang: Lang = "en",
    aliases: Mapping[str, str] | None = None,
) -> tuple[list[JourneyLeg], list[ParseField], list[MissingFields], list[str]]:
    places = _Places(stations, airports)
    text = rename_in_text(_normalise_numbers(text), OUR_ALIASES if aliases is None else aliases)  # old codes
    pieces = _merge_transport(
        _attach_context(_sections(_pieces(text, places), places, today, lang)), places, today, lang
    )
    notes: list[str] = []
    items: list[_Transport | _Appointment | _Ground] = []
    for piece in pieces:
        if piece.kind == "transport":
            leg = _read_transport(piece.start, piece.text, places, today, lang)
            if leg.date is None and piece.section is not None:
                leg.date, leg.date_conf = piece.section
                if leg.date < today:
                    leg.notes.append(_note(lang, "date_past", date=leg.date.isoformat()))
            notes.extend(leg.notes)
            items.append(leg)
        elif piece.appt is not None:
            items.append(piece.appt)
        elif piece.ground is not None:
            items.append(piece.ground)
    items = _order_check_in(items, notes, lang)
    if not any(isinstance(i, _Transport | _Appointment) for i in items):
        notes.append(_note(lang, "nothing_found"))
    built = _build(items, today, places, notes, lang)
    legs: list[JourneyLeg] = []
    fields: list[ParseField] = []
    missing: list[MissingFields] = []
    for index, b in enumerate(built, start=1):
        leg_id = f"l{index}"
        b.leg.id = leg_id
        legs.append(b.leg)
        fields.extend(ParseField(leg_id, name, value, conf) for name, value, conf in b.fields)
        if b.missing:
            missing.append(MissingFields(leg_id, b.missing))
    return legs, fields, missing, notes


def _order_check_in(
    items: list[_Transport | _Appointment | _Ground], notes: list[str], lang: Lang = "en"
) -> list[_Transport | _Appointment | _Ground]:
    """A check-in written after its flight is put before it: the traveller must be there first."""
    out = list(items)
    for i in range(1, len(out)):
        cur, prev = out[i], out[i - 1]
        is_check_in = isinstance(cur, _Appointment) and cur.what == "check-in"
        if is_check_in and isinstance(prev, _Transport) and prev.mode == "flight":
            out[i - 1], out[i] = cur, prev
            notes.append(_note(lang, "check_in_moved"))
    return out


def _build(
    items: list[_Transport | _Appointment | _Ground],
    today: date,
    places: _Places,
    notes: list[str],
    lang: Lang = "en",
) -> list[_Built]:
    built: list[_Built] = []
    last_date: tuple[date, time | None] | None = None
    for index, item in enumerate(items):
        if isinstance(item, _Transport):
            if item.date is None and last_date is not None:
                item.date = last_date[0]
                item.date_conf = "low"
                notes.append(
                    _note(lang, "no_date_leg", number=item.number.value)
                    if item.number
                    else _note(lang, "no_date_unnumbered_leg")
                )
            built.append(_build_transport(item, places))
            if item.date is not None:
                last_date = (item.date, item.dep[0] if item.dep else None)
        elif isinstance(item, _Appointment):
            built.append(_build_appointment(item, items, index, last_date, today, places, notes, lang))
        else:
            fields: list[tuple[str, str, Conf]] = [("minutes", str(item.minutes), "high" if item.note else "medium")]
            built.append(_Built(GroundLegInput(id="", minutes=item.minutes, note=item.note), fields, []))
    return built


def _build_transport(t: _Transport, places: _Places) -> _Built:
    number = t.number.value if t.number else ""
    from_ = t.from_.value if t.from_ else ""
    to = t.to.value if t.to else ""
    day = t.date.isoformat() if t.date else ""
    dep = arr = None
    if t.date is not None and t.dep is not None:
        dep_dt = datetime.combine(t.date, t.dep[0], IST)
        dep = to_ist_iso(dep_dt)
        if t.arr is not None:
            arr_dt = datetime.combine(t.arr_date or t.date, t.arr[0], IST)
            if arr_dt <= dep_dt and t.arr_date is None:
                arr_dt += timedelta(days=1)
                t.notes.append(_note(t.lang, "arrival_next_day"))
            arr = to_ist_iso(arr_dt)
    fields: list[tuple[str, str, Conf]] = []
    for name, value in (("number", t.number), ("from", t.from_), ("to", t.to)):
        if value is not None and value.value:
            fields.append((name, value.value, value.conf))
    if t.date is not None:
        fields.append(("date", day, t.date_conf))
    if t.dep is not None:
        fields.append(("time", t.dep[0].strftime("%H:%M"), t.dep[1]))
    if t.arr is not None:
        fields.append(("arrivalTime", t.arr[0].strftime("%H:%M"), t.arr[1]))
    missing = [name for name, value in (("number", number), ("from", from_), ("to", to), ("date", day)) if not value]
    leg: JourneyLeg
    if t.mode == "flight":
        leg = FlightLegInput(id="", number=number, from_=from_, to=to, date=day, scheduledDep=dep, scheduledArr=arr)
    else:
        leg = TrainLegInput(
            id="",
            number=number,
            from_=from_,
            to=to,
            date=day,
            fromName=places.station_name(from_),
            toName=places.station_name(to),
            fromNameHi=places.station_name_hi(from_),
            toNameHi=places.station_name_hi(to),
            scheduledDep=dep,
            scheduledArr=arr,
        )
    return _Built(leg, fields, missing)


def _build_appointment(
    a: _Appointment,
    items: list[_Transport | _Appointment | _Ground],
    index: int,
    last_date: tuple[date, time | None] | None,
    today: date,
    places: _Places,
    notes: list[str],
    lang: Lang = "en",
) -> _Built:
    prev = next((i for i in reversed(items[:index]) if isinstance(i, _Transport)), None)
    nxt = next((i for i in items[index + 1 :] if isinstance(i, _Transport)), None)
    right_after = index > 0 and items[index - 1] is prev
    hits = [h for h in _find_dates(" , ".join([a.clause, *a.extra]), today) if h.value is not None]
    explicit = [h for h in hits if h.kind == "explicit"] or hits
    day: date
    date_conf: Conf
    if explicit and explicit[0].value is not None:
        day, date_conf = explicit[0].value, explicit[0].conf
    elif a.what == "check-in" and nxt is not None and nxt.date is not None:
        day, date_conf = nxt.date, "medium"
    elif last_date is not None:
        day, date_conf = last_date[0], "medium"
        if last_date[1] is not None and a.at <= last_date[1]:
            day += timedelta(days=1)
            notes.append(_note(lang, "appointment_next_day"))
    elif nxt is not None and nxt.date is not None:
        day, date_conf = nxt.date, "medium"
    else:
        day, date_conf = today, "low"
        notes.append(_note(lang, "appointment_no_date"))
    mode: Mode = "flight" if (a.what == "check-in" or (prev is not None and prev.mode == "flight")) else "train"
    place, place_conf = _appointment_place(a, places, mode)
    if not place:
        anchor = nxt if a.what == "check-in" and nxt is not None else (prev if right_after else None)
        if anchor is not None:
            ref = anchor.from_ if a.what == "check-in" and anchor is nxt else anchor.to
            if ref is not None and ref.value:
                place, place_conf = ref.value, "medium"
    by = to_ist_iso(datetime.combine(day, a.at, IST))
    fields: list[tuple[str, str, Conf]] = []
    if place:
        fields.append(("place", place, place_conf))
    fields.append(("by", by, _min_conf(a.time_conf, date_conf)))
    fields.append(("what", a.what, "high" if a.what != "other" else "medium"))
    leg = AppointmentLegInput(id="", place=place, by=by, what=a.what)
    return _Built(leg, fields, [] if place else ["place"])


def _appointment_place(a: _Appointment, places: _Places, mode: Mode) -> tuple[str, Conf]:
    text = re.sub(r"(?i)^(?:the|my|apne|apna)\s+|\s+(?:hai|है)$", "", a.place_text.strip()).strip(" .:-")
    if REMOVED in text or _only_purpose(text):
        text = ""
    while text and _TRAILING_POSTPOSITION_RE.search(text):
        text = _TRAILING_POSTPOSITION_RE.sub("", text).strip(" .:-")
    if text:
        mentions = places.mentions(text)
        if len(mentions) == 1 and mentions[0].start == 0 and mentions[0].end >= len(text.rstrip(") ")):
            return _place_code(mentions[0].place, mode)
        return text[:60], "medium"
    before = a.place_before
    tail = re.sub(r"(?:\s+(?:mein|me|में|par|पर))?\s*$", "", before, flags=re.IGNORECASE)
    mentions = places.mentions(tail)
    if mentions and not tail[mentions[-1].end :].strip():
        return _place_code(mentions[-1].place, mode)
    return "", "low"


def _only_purpose(text: str) -> bool:
    """True when a place text names only what the appointment is ("परीक्षा में", "the exam"), not where."""
    if not _ANY_PURPOSE_RE.search(text):
        return False
    rest = _ANY_PURPOSE_RE.sub(" ", text)
    return all(w.lower() in _PLACE_FILLER for w in re.findall(rf"[\w{_DEVA}]+", rest))


def _place_code(place: _Place, mode: Mode) -> tuple[str, Conf]:
    other: Mode = "train" if mode == "flight" else "flight"
    code = place.code(mode)
    if code:
        return code, place.conf(mode)
    return place.code(other) or "", place.conf(other)


def _min_conf(a: Conf, b: Conf) -> Conf:
    return a if _RANK[a] <= _RANK[b] else b
