from datetime import UTC, datetime

import pytest

from foglink.engine.metar_fields import parse_fields

REF = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)


def test_reads_temperature_dewpoint_wind_and_sky() -> None:
    f = parse_fields("METAR VIDP 180230Z 27003KT 0400 R28/0600N FG SCT100 09/08 Q1018 NOSIG", REF)
    assert (f.temperatureC, f.dewpointC) == (9.0, 8.0)
    assert (f.windDirectionDeg, f.windSpeedKt, f.gustKt) == (270, 3.0, None)
    assert f.skyOktas == 4
    assert f.observation.visibilityM == 400


def test_negative_values_calm_variable_and_mps() -> None:
    f = parse_fields("METAR VILH 180230Z VRB02MPS 2000 BR NSC M05/M07 Q1030", REF)
    assert (f.temperatureC, f.dewpointC) == (-5.0, -7.0)
    assert f.windDirectionDeg is None
    assert f.windSpeedKt == pytest.approx(3.887688)
    assert f.skyOktas == 0
    calm = parse_fields("METAR VIDP 180230Z 00000KT CAVOK 12/10 Q1017", REF)
    assert calm.windSpeedKt == 0 and calm.skyOktas == 0 and calm.observation.visibilityM == 10000


def test_missing_groups_stay_missing_and_trend_is_ignored() -> None:
    f = parse_fields("METAR VIDP 180230Z 0800 BR 10/ Q1017 TEMPO 0200 FG BKN002", REF)
    assert f.temperatureC == 10.0 and f.dewpointC is None
    assert f.windSpeedKt is None and f.skyOktas is None
