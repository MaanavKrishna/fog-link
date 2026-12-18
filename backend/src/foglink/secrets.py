"""API keys. Locally they come from the environment (`uv run --env-file ../.env`). On AWS, when FOGLINK_SSM_PREFIX
is set, they are read once per container from SSM Parameter Store SecureString parameters under that prefix:

    <prefix>/railradar-api-key          -> RAILRADAR_API_KEY
    <prefix>/aerodatabox-rapidapi-key   -> AERODATABOX_RAPIDAPI_KEY
    <prefix>/watch-key                  -> FOGLINK_WATCH_KEY        (only when "Watch my trip" is deployed)
    <prefix>/watch-hmac-key             -> FOGLINK_WATCH_HMAC_KEY   (only when "Watch my trip" is deployed)
    <prefix>/vapid-private-key          -> FOGLINK_VAPID_PRIVATE_KEY (web push for the night watch)

Only the names listed in FOGLINK_SSM_PARAMETERS are requested. The infrastructure sets that list from the same names
it grants `ssm:GetParameters` on, so the function never asks for a parameter its role may not read. Without the list
only the two data-source keys are requested.

A parameter that is missing, or that the role may not read, is logged once as a warning and left unset: the source
it belongs to then runs without a key and is labelled as not live, instead of taking the whole API down.

Keys are never logged and never written to the store.
"""

from __future__ import annotations

import importlib
import logging
import os
from collections.abc import Mapping
from typing import Any

log = logging.getLogger("foglink.secrets")

SOURCE_PARAMETERS = {
    "railradar-api-key": "RAILRADAR_API_KEY",
    "aerodatabox-rapidapi-key": "AERODATABOX_RAPIDAPI_KEY",
}
WATCH_PARAMETERS = {
    "watch-key": "FOGLINK_WATCH_KEY",  # base64 of 32 random bytes: AES-GCM key for stored email addresses
    "watch-hmac-key": "FOGLINK_WATCH_HMAC_KEY",  # separate secret for the per-address caps
}
WEBPUSH_PARAMETERS = {
    "vapid-private-key": "FOGLINK_VAPID_PRIVATE_KEY",  # base64url raw P-256 private key for web push (VAPID)
}
PARAMETERS = {**SOURCE_PARAMETERS, **WATCH_PARAMETERS, **WEBPUSH_PARAMETERS}


def requested_parameters(values: Mapping[str, str]) -> list[str]:
    """The parameter names to read from SSM, in PARAMETERS order. Unknown names in the list are ignored."""
    listed = values.get("FOGLINK_SSM_PARAMETERS")
    if listed is None:
        return list(SOURCE_PARAMETERS)
    wanted = {n.strip() for n in listed.split(",") if n.strip()}
    unknown = sorted(wanted - PARAMETERS.keys())
    if unknown:
        log.warning("FOGLINK_SSM_PARAMETERS names unknown parameters, ignored: %s", ",".join(unknown))
    return [name for name in PARAMETERS if name in wanted]


def _error_code(error: Exception) -> str:
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        return str(response.get("Error", {}).get("Code", type(error).__name__))
    return type(error).__name__


def _read(ssm: Any, prefix: str, names: list[str]) -> tuple[dict[str, str], list[str], dict[str, str]]:
    """Read names (short names) from SSM. Returns (values by short name, missing short names, errors by short name).
    One denied name fails a whole GetParameters call, so after a failed batch each name is asked for on its own."""
    full = [f"{prefix}/{n}" for n in names]
    try:
        response = ssm.get_parameters(Names=full, WithDecryption=True)
    except Exception as batch_error:
        if len(names) == 1:
            return {}, [], {names[0]: _error_code(batch_error)}
        values: dict[str, str] = {}
        missing: list[str] = []
        errors: dict[str, str] = {}
        for name in names:
            v, m, e = _read(ssm, prefix, [name])
            values.update(v)
            missing += m
            errors.update(e)
        return values, missing, errors
    values = {p["Name"].rsplit("/", 1)[-1]: p["Value"] for p in response.get("Parameters", []) if p.get("Value")}
    missing = [n.rsplit("/", 1)[-1] for n in response.get("InvalidParameters", [])]
    return values, missing, {}


def load_keys(env: Mapping[str, str] | None = None, ssm: Any = None) -> dict[str, str | None]:
    values = os.environ if env is None else env
    keys: dict[str, str | None] = {name: values.get(name) or None for name in PARAMETERS.values()}
    prefix = values.get("FOGLINK_SSM_PREFIX", "").rstrip("/")
    names = requested_parameters(values) if prefix else []
    if not names:
        return keys
    try:
        if ssm is None:
            ssm = importlib.import_module("boto3").client("ssm")
        found, missing, errors = _read(ssm, prefix, names)
    except Exception as e:  # no client at all (no region, no boto3): every key stays as the environment has it
        found, missing, errors = {}, [], {n: _error_code(e) for n in names}
    for name, value in found.items():
        if name in PARAMETERS:
            keys[PARAMETERS[name]] = value
    if missing:
        log.warning("SSM parameters not found, running without them: %s", ",".join(sorted(missing)))
    if errors:
        detail = ",".join(f"{n} ({code})" for n, code in sorted(errors.items()))
        log.warning("SSM parameters not readable, running without them: %s", detail)
    return keys
