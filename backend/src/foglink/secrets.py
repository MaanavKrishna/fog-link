"""API keys. Locally they come from the environment (`uv run --env-file ../.env`). On AWS, when FOGLINK_SSM_PREFIX
is set, they are read once per container from SSM Parameter Store SecureString parameters under that prefix:

    <prefix>/railradar-api-key          -> RAILRADAR_API_KEY
    <prefix>/aerodatabox-rapidapi-key   -> AERODATABOX_RAPIDAPI_KEY
    <prefix>/watch-key                  -> FOGLINK_WATCH_KEY
    <prefix>/watch-hmac-key             -> FOGLINK_WATCH_HMAC_KEY

Keys are never logged and never written to the store.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Mapping

PARAMETERS = {
    "railradar-api-key": "RAILRADAR_API_KEY",
    "aerodatabox-rapidapi-key": "AERODATABOX_RAPIDAPI_KEY",
    "watch-key": "FOGLINK_WATCH_KEY",  # base64 of 32 random bytes: AES-GCM key for stored email addresses
    "watch-hmac-key": "FOGLINK_WATCH_HMAC_KEY",  # separate secret for the per-address caps
}


def load_keys(env: Mapping[str, str] | None = None) -> dict[str, str | None]:
    values = os.environ if env is None else env
    keys: dict[str, str | None] = {name: values.get(name) or None for name in PARAMETERS.values()}
    prefix = values.get("FOGLINK_SSM_PREFIX", "").rstrip("/")
    if prefix:
        boto3 = importlib.import_module("boto3")
        ssm = boto3.client("ssm")
        names = [f"{prefix}/{p}" for p in PARAMETERS]
        found = ssm.get_parameters(Names=names, WithDecryption=True)["Parameters"]
        for param in found:
            env_name = PARAMETERS[param["Name"].rsplit("/", 1)[-1]]
            keys[env_name] = param["Value"] or None
    return keys
