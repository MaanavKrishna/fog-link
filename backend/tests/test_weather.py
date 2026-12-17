"""Parser tests. Reports marked REAL are verbatim from aviationweather.gov (17 Dec 2026) or the Iowa Environmental
Mesonet archive (Delhi, 28-29 Dec 2025). Reports marked FORMAT are written to the ICAO Annex 3 format to reach a
case no recorded report shows."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime

import pytest
from conftest import RECORDED, RECORDED_AT

from foglink.engine.weather import (
    WeatherParseError,
    build_timeline,
    forecast_at,
    parse_metar,
    parse_rvr,
    parse_taf,
)

REF = RECORDED_AT
DEC28 = datetime(2025, 12, 29, 2, 0, tzinfo=UTC)


def iem_reports() -> dict[str, str]:
    with (RECORDED / "iem_vidp_2025-12-28_to_2026-01-08.csv").open() as fh:
        return {row["valid"]: row["metar"] for row in csv.DictReader(fh)}


# ---------- METAR ----------


def test_real_dense_fog_with_runway_visual_range() -> None:
    raw = iem_reports()["2025-12-28 21:00"]  # REAL: VIDP 282100Z ... 0050 R28/0100 R27/0075 ...
    obs = parse_metar(raw, DEC28)
    assert obs.station == "VIDP"
    assert obs.time == datetime(2025, 12, 28, 21, 0, tzinfo=UTC)
    assert obs.visibilityM == 50
    assert [(r.runway, r.metres) for r in obs.runwayVisualRange] == [
        ("28", 100),
        ("27", 75),
        ("29R", 100),
        ("29L", 100),
    ]
    assert "FG" in obs.weather


def test_real_p2000_runway_groups_are_or_more() -> None:
    raw = "METAR VIDP 170830Z 30007KT 1800 R28/P2000 R27/P2000 R29R/P2000 R29L/P2000 HZ NSC 20/04 Q1016 NOSIG"  # REAL
    obs = parse_metar(raw, REF)
    assert obs.visibilityM == 1800
    assert all(r.metres == 2000 and r.orMore and not r.orLess for r in obs.runwayVisualRange)


def test_real_trend_visibility_is_not_the_observation() -> None:
    raw = iem_reports()["2025-12-28 19:30"]  # REAL: ... 0450 ... FG VV/// 11/10 Q1017 BECMG 0350 FG
    assert parse_metar(raw, DEC28).visibilityM == 450


def test_real_cavok_and_cor_after_time() -> None:
    assert parse_metar("METAR OMDB 171230Z 33009KT CAVOK 29/13 Q1012 NOSIG", REF).visibilityM == 10000  # REAL
    cor = parse_metar("METAR VILK 171100Z COR 27006KT 2500 HZ NSC 17/12 Q1014 NOSIG", REF)  # REAL
    assert (cor.station, cor.visibilityM) == ("VILK", 2500)


def test_real_recorded_feed_parses_every_report() -> None:
    rows = json.loads((RECORDED / "aviationweather.gov/api/data/metar.json").read_text())
    for row in rows:
        obs = parse_metar(row["rawOb"], REF)
        assert obs.station == row["icaoId"]
        assert obs.visibilityM is not None


def test_9999_means_ten_km() -> None:
    assert parse_metar("METAR EGLL 171250Z AUTO 18012KT 9999 SCT016 10/08 Q1006", REF).visibilityM == 10000  # REAL


@pytest.mark.parametrize(
    ("token", "metres", "or_more", "or_less", "trend"),
    [
        ("R29L/0500", 500, False, False, None),  # FORMAT
        ("R28/P2000", 2000, True, False, None),  # REAL
        ("R09/M0050", 50, False, True, None),  # FORMAT: below the lowest measured value
        ("R27/0300V0600U", 300, False, False, "U"),  # FORMAT: variable, lower bound kept
        ("R10C/0550N", 550, False, False, "N"),  # FORMAT
        ("R28/1200FT/D", 366, False, False, "D"),  # FORMAT: feet converted to metres
    ],
)
def test_rvr_groups(token: str, metres: int, or_more: bool, or_less: bool, trend: str | None) -> None:
    rvr = parse_rvr(token)
    assert rvr is not None
    assert (rvr.metres, rvr.orMore, rvr.orLess, rvr.trend) == (metres, or_more, or_less, trend)


def test_non_rvr_tokens_are_ignored() -> None:
    assert parse_rvr("27005KT") is None
    assert parse_rvr("16/05") is None


@pytest.mark.parametrize(
    ("vis", "metres"), [("P6SM", 10000), ("1/4SM", 402), ("M1/4SM", 402), ("3SM", 4828), ("1 1/2SM", 2414)]
)
def test_statute_mile_visibility(vis: str, metres: int) -> None:
    assert parse_metar(f"METAR KJFK 171251Z 28010KT {vis} FG 05/04 A3012", REF).visibilityM == metres  # FORMAT


def test_report_month_rolls_back_over_new_year() -> None:
    obs = parse_metar("METAR VIDP 312330Z VRB02KT 0100 FG 07/07 Q1018", datetime(2026, 1, 1, 0, 5, tzinfo=UTC))
    assert obs.time == datetime(2025, 12, 31, 23, 30, tzinfo=UTC)


def test_missing_visibility_is_none_not_guessed() -> None:
    assert parse_metar("METAR VIDP 171230Z 27005KT NSC 16/05 Q1016", REF).visibilityM is None  # FORMAT


@pytest.mark.parametrize("raw", ["", "METAR", "METAR VIDP", "METAR VIDP 171230Z NIL", "hello world"])
def test_unreadable_reports_raise(raw: str) -> None:
    with pytest.raises(WeatherParseError):
        parse_metar(raw, REF)


# ---------- TAF ----------

DELHI_TAF = (  # REAL, issued 17 Dec 2026 11:00 UTC
    "TAF VIDP 171100Z 1712/1818 29005KT 2500 HZ BR NSC BECMG 1718/1720 1500 BR BECMG 1800/1802 0300 FG "
    "BECMG 1804/1806 0800 MIFG BECMG 1807/1809 27008KT 1500 HZ BECMG 1810/1812 3000 HZ "
    "BECMG 1815/1817 27005KT 1500 HZ BR"
)


def at(day: int, hour: int) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=UTC)


def test_real_delhi_taf_groups() -> None:
    fc = parse_taf(DELHI_TAF, REF)
    assert (fc.station, fc.validFrom, fc.validTo) == ("VIDP", at(17, 12), at(18, 18))
    assert [(g.kind, g.visibilityM) for g in fc.groups] == [
        ("BASE", 2500),
        ("BECMG", 1500),
        ("BECMG", 300),
        ("BECMG", 800),
        ("BECMG", 1500),
        ("BECMG", 3000),
        ("BECMG", 1500),
    ]


def test_becmg_shows_the_lower_value_during_its_window_then_the_new_one() -> None:
    fc = parse_taf(DELHI_TAF, REF)
    assert forecast_at(fc, at(17, 23)).visibilityM == 1500  # before the 00-02 change
    assert forecast_at(fc, at(18, 0)).visibilityM == 300  # inside: lower of 1500 and 300
    assert forecast_at(fc, at(18, 2)).visibilityM == 300  # after
    assert forecast_at(fc, at(18, 4)).visibilityM == 300  # improving change: old value kept inside its window
    assert forecast_at(fc, at(18, 6)).visibilityM == 800


def test_tempo_is_a_variation_not_the_prevailing_value() -> None:
    raw = (  # REAL (Bengaluru)
        "TAF VOBL 171100Z 1712/1818 09008KT 6000 FEW012 BECMG 1721/1722 3000 BR FEW008 "
        "TEMPO 1800/1803 0800 FG BKN005 SCT012 BECMG 1804/1806 6000 FEW012"
    )
    fc = parse_taf(raw, REF)
    hour = forecast_at(fc, at(18, 1))
    assert hour.visibilityM == 3000
    assert hour.variation is not None
    assert (hour.variation.kind, hour.variation.visibilityM, hour.variation.band) == ("TEMPO", 800, "mist")
    assert forecast_at(fc, at(18, 3)).variation is None


def test_prob_tempo_over_several_lines() -> None:
    raw = """TAF AMD EGLL 171226Z 1712/1818 17012KT 9999 FEW024
  PROB30
  TEMPO 1712/1716 18015G25KT 6000 SHRA BKN014
  TEMPO 1802/1808 7000 RA
  BECMG 1808/1811 23010KT"""  # REAL (London)
    fc = parse_taf(raw, REF)
    assert [g.kind for g in fc.groups] == ["BASE", "PROB30 TEMPO", "TEMPO", "BECMG"]
    assert fc.groups[-1].visibilityM is None  # wind-only change leaves visibility alone
    var = forecast_at(fc, at(17, 13)).variation
    assert var is not None and var.kind == "PROB30 TEMPO"


def test_fm_replaces_prevailing_from_its_time() -> None:
    raw = "TAF KJFK 171121Z 1712/1818 28010KT P6SM SKC FM171700 25006KT P6SM SKC FM172000 20009KT 1/2SM FG"  # FORMAT
    fc = parse_taf(raw, REF)
    assert forecast_at(fc, at(17, 19)).visibilityM == 10000
    assert forecast_at(fc, at(17, 20)).visibilityM == 805


def test_hour_24_and_month_rollover() -> None:
    raw = "TAF VIAR 311100Z 3112/0118 29005KT 4000 HZ BECMG 3122/3124 0400 FG"  # FORMAT, real VIAR shape
    fc = parse_taf(raw, datetime(2026, 12, 31, 11, 30, tzinfo=UTC))
    assert fc.validTo == datetime(2027, 1, 1, 18, tzinfo=UTC)
    assert fc.groups[1].end == datetime(2027, 1, 1, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "raw", ["TAF VIDP 171100Z NIL", "TAF VIDP 171100Z 2500 HZ", "TAF VIDP 171100Z 1712/1818 2500 TEMPO 0300 FG"]
)
def test_unreadable_forecasts_raise(raw: str) -> None:
    with pytest.raises(WeatherParseError):
        parse_taf(raw, REF)


def test_every_recorded_forecast_parses() -> None:
    for row in json.loads((RECORDED / "aviationweather.gov/api/data/taf.json").read_text()):
        assert parse_taf(row["rawTAF"], REF).groups[0].visibilityM is not None


# ---------- timeline ----------


def test_timeline_uses_recent_observation_then_forecast() -> None:
    obs = parse_metar("METAR VIDP 171230Z 27005KT 2700 HZ NSC 16/05 Q1016 NOSIG", REF)  # REAL
    points = build_timeline(obs, parse_taf(DELHI_TAF, REF), REF, hours=30)
    assert points[0].freshness == "live" and points[0].visibilityM == 2700
    assert points[0].time == "2026-12-17T18:00:00+05:30"
    assert all(p.freshness == "forecast" for p in points[1:])
    # The forecast ends at 18 Dec 18:00 UTC: hours after it are left out, not guessed.
    assert points[-1].time == "2026-12-18T22:30:00+05:30"  # the hour 17:00-18:00 UTC
    fog_hours = [p.time for p in points if p.band == "fog"]
    assert fog_hours[0] == "2026-12-18T05:30:00+05:30"


def test_stale_observation_is_not_shown_as_now() -> None:
    obs = parse_metar("METAR VIDP 171000Z 30009KT 2500 HZ NSC 20/04 Q1016 NOSIG", REF)  # REAL, 2 h 45 min old
    points = build_timeline(obs, None, REF)
    assert points == []


def test_timeline_without_forecast_or_observation_is_empty() -> None:
    assert build_timeline(None, None, REF) == []


def test_timeline_length_is_bounded() -> None:
    long_taf = "TAF VIDP 170500Z 1706/1912 2500 HZ"  # FORMAT
    points = build_timeline(None, parse_taf(long_taf, REF), REF, hours=30)
    assert len(points) == 31
    assert points[-1].time == "2026-12-18T23:30:00+05:30"  # 12:00 UTC + 30 h
