"""Text model clients, used only to rephrase text or fill gaps that plain code then checks.

boto3 is optional off AWS (`uv sync --extra aws`), so it is imported inside the call.
Nothing here decides a rule, a score, a verdict or a deadline.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

DEFAULT_REGION = "ap-south-1"
MAX_TOKENS = 800  # always explicit: an unset limit reserves the model's maximum against the quota
# One attempt and a short read timeout: a slow model must not outlast the API's own timeout; the template is the
# fallback.
CLIENT_CONFIG = {"retries": {"max_attempts": 1, "mode": "standard"}, "connect_timeout": 3, "read_timeout": 10}


def _client_config() -> object:
    botocore_config = importlib.import_module("botocore.config")
    return botocore_config.Config(**CLIENT_CONFIG)


class TextModel(Protocol):
    def complete(self, system: str, prompt: str) -> str: ...


@dataclass(frozen=True)
class BedrockTextModel:
    """Amazon Bedrock through the runtime Converse API."""

    model_id: str
    region: str

    def complete(self, system: str, prompt: str) -> str:
        boto3 = importlib.import_module("boto3")
        client = boto3.client("bedrock-runtime", region_name=self.region, config=_client_config())
        response = client.converse(
            modelId=self.model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0},
        )
        parts = response["output"]["message"]["content"]
        return "".join(str(part.get("text", "")) for part in parts)


def text_model_from_env(env: Mapping[str, str] | None = None) -> TextModel | None:
    """The configured text model, or None when `BEDROCK_MODEL_ID` is not set.

    The plain Bedrock Converse client (boto3).
    """
    values = os.environ if env is None else env
    model_id = values.get("BEDROCK_MODEL_ID", "").strip()
    if not model_id:
        return None
    region = values.get("AWS_REGION", "").strip() or DEFAULT_REGION
    return BedrockTextModel(model_id, region)
