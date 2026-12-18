"""SSM key loading: only granted names are requested, and a denied or missing parameter never takes the API down."""

from __future__ import annotations

import logging
import re
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from foglink import secrets
from foglink.secrets import PARAMETERS, SOURCE_PARAMETERS, WATCH_PARAMETERS, load_keys, requested_parameters

INFRA_PARAMETERS = Path(__file__).resolve().parents[2] / "infra" / "lib" / "parameters.ts"


class ClientError(Exception):
    """Same shape as botocore.exceptions.ClientError (botocore is not installed locally)."""

    def __init__(self, code: str, operation: str = "GetParameters") -> None:
        super().__init__(f"An error occurred ({code}) when calling the {operation} operation")
        self.response = {"Error": {"Code": code, "Message": "denied"}}


class FakeSsm:
    """Grants `allowed` names, stores `values`; any call naming a non-allowed parameter is denied as a whole,
    the way IAM denies a GetParameters call when one of its names is not allowed."""

    def __init__(self, values: dict[str, str], allowed: set[str]) -> None:
        self.values, self.allowed, self.calls = values, allowed, []  # type: ignore[var-annotated]

    def get_parameters(self, Names: list[str], WithDecryption: bool) -> dict[str, Any]:
        self.calls.append(list(Names))
        if any(n not in self.allowed for n in Names):
            raise ClientError("AccessDeniedException")
        return {
            "Parameters": [{"Name": n, "Value": self.values[n]} for n in Names if n in self.values],
            "InvalidParameters": [n for n in Names if n not in self.values],
        }


ENV = {"FOGLINK_SSM_PREFIX": "/foglink"}
ALL_VALUES = {f"/foglink/{name}": f"value-of-{name}" for name in PARAMETERS}


def test_no_prefix_reads_environment_only() -> None:
    keys = load_keys({"RAILRADAR_API_KEY": "local"}, ssm=object())
    assert keys["RAILRADAR_API_KEY"] == "local"
    assert keys["FOGLINK_WATCH_KEY"] is None


def test_without_list_only_source_keys_are_requested() -> None:
    ssm = FakeSsm(ALL_VALUES, {f"/foglink/{n}" for n in SOURCE_PARAMETERS})
    keys = load_keys(ENV, ssm=ssm)
    assert ssm.calls == [["/foglink/railradar-api-key", "/foglink/aerodatabox-rapidapi-key"]]
    assert keys["RAILRADAR_API_KEY"] == "value-of-railradar-api-key"
    assert keys["FOGLINK_WATCH_KEY"] is None


def test_list_selects_names_and_ignores_unknown(caplog: pytest.LogCaptureFixture) -> None:
    env = {**ENV, "FOGLINK_SSM_PARAMETERS": "watch-hmac-key, railradar-api-key,watch-key,not-a-key"}
    with caplog.at_level(logging.WARNING, "foglink.secrets"):
        assert requested_parameters(env) == ["railradar-api-key", "watch-key", "watch-hmac-key"]
    assert "not-a-key" in caplog.text


def test_deployed_failure_access_denied_on_watch_key(caplog: pytest.LogCaptureFixture) -> None:
    """The first deploy: the code asked for watch-key, which the role may not read, and the whole API failed."""
    env = {**ENV, "FOGLINK_SSM_PARAMETERS": ",".join(PARAMETERS)}
    ssm = FakeSsm(ALL_VALUES, {f"/foglink/{n}" for n in SOURCE_PARAMETERS})
    with caplog.at_level(logging.WARNING, "foglink.secrets"):
        keys = load_keys(env, ssm=ssm)
    assert keys["RAILRADAR_API_KEY"] == "value-of-railradar-api-key"
    assert keys["AERODATABOX_RAPIDAPI_KEY"] == "value-of-aerodatabox-rapidapi-key"
    assert keys["FOGLINK_WATCH_KEY"] is None and keys["FOGLINK_WATCH_HMAC_KEY"] is None
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "watch-key (AccessDeniedException)" in warnings[0].getMessage()
    assert "value-of" not in caplog.text  # values never logged


def test_missing_parameters_are_left_unset(caplog: pytest.LogCaptureFixture) -> None:
    values = {"/foglink/railradar-api-key": "rr"}
    ssm = FakeSsm(values, {f"/foglink/{n}" for n in PARAMETERS})
    with caplog.at_level(logging.WARNING, "foglink.secrets"):
        keys = load_keys(ENV, ssm=ssm)
    assert keys["RAILRADAR_API_KEY"] == "rr"
    assert keys["AERODATABOX_RAPIDAPI_KEY"] is None
    assert len(ssm.calls) == 1
    assert "not found" in caplog.text and "aerodatabox-rapidapi-key" in caplog.text


def test_everything_denied_still_returns_environment_keys() -> None:
    ssm = FakeSsm(ALL_VALUES, set())
    keys = load_keys({**ENV, "AERODATABOX_RAPIDAPI_KEY": "from-env"}, ssm=ssm)
    assert keys["AERODATABOX_RAPIDAPI_KEY"] == "from-env"
    assert keys["RAILRADAR_API_KEY"] is None


def test_no_client_at_all_does_not_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("boto3")

    def client(name: str) -> Any:
        raise RuntimeError("no region")

    fake.client = client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", fake)
    assert load_keys(ENV)["RAILRADAR_API_KEY"] is None


def test_services_start_when_ssm_denies(monkeypatch: pytest.MonkeyPatch) -> None:
    """The API builds its services (and so answers) when every SSM read is denied; the sources run keyless."""
    fake = types.ModuleType("boto3")
    fake.client = lambda name: FakeSsm(ALL_VALUES, set())  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", fake)
    monkeypatch.setenv("FOGLINK_SSM_PREFIX", "/foglink")
    monkeypatch.setenv("FOGLINK_SSM_PARAMETERS", ",".join(PARAMETERS))
    monkeypatch.delenv("RAILRADAR_API_KEY", raising=False)
    monkeypatch.delenv("AERODATABOX_RAPIDAPI_KEY", raising=False)
    from foglink.service import services_from_env

    services = services_from_env()
    assert not services.trains.configured
    assert not services.flights.configured


def test_names_match_infra() -> None:
    if not INFRA_PARAMETERS.exists():
        pytest.skip("infra folder not present")
    text = INFRA_PARAMETERS.read_text()

    def names(const: str) -> list[str]:
        m = re.search(rf"{const}[^=]*=\s*\[([^\]]*)\]", text)
        assert m, const
        return re.findall(r'"([a-z0-9-]+)"', m.group(1))

    assert names("SOURCE_KEY_PARAMETERS") == list(SOURCE_PARAMETERS)
    assert names("WATCH_KEY_PARAMETERS") == list(WATCH_PARAMETERS)
    assert secrets.PARAMETERS == {**SOURCE_PARAMETERS, **WATCH_PARAMETERS, **secrets.WEBPUSH_PARAMETERS}
