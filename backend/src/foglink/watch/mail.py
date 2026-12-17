"""Mailers: a folder outbox for local demos and tests, and Amazon SES (v2) for AWS. Plain text only.

Neither logs the address or the body.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from foglink.engine.timeutil import utc_now


class Mailer(Protocol):
    def send(self, to: str, subject: str, text: str) -> None: ...


class FileOutbox:
    """One JSON file per email ({to, subject, text, sent_at}) in a folder. For a laptop only: the file holds the
    address in the clear, so never point it at shared storage."""

    def __init__(self, folder: Path | str, clock: Callable[[], datetime] = utc_now) -> None:
        self._folder, self._clock = Path(folder), clock

    def send(self, to: str, subject: str, text: str) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        sent_at = self._clock()
        sequence = sum(1 for _ in self._folder.glob("*.json"))
        name = f"{sent_at:%Y%m%dT%H%M%S%f}-{sequence:06d}-{secrets.token_hex(3)}.json"
        body = {"to": to, "subject": subject, "text": text, "sent_at": sent_at.isoformat()}
        (self._folder / name).write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")


class SesMailer:
    """Amazon SES v2 `send_email`. boto3 is imported only when no client is given."""

    def __init__(self, sender: str, region: str, configuration_set: str | None = None, client: Any = None) -> None:
        self._sender, self._configuration_set = sender, configuration_set
        if client is None:
            import boto3

            client = boto3.client("sesv2", region_name=region)
        self._client = client

    def send(self, to: str, subject: str, text: str) -> None:
        request: dict[str, Any] = {
            "FromEmailAddress": self._sender,
            "Destination": {"ToAddresses": [to]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": subject, "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": text, "Charset": "UTF-8"}},
                }
            },
        }
        if self._configuration_set:
            request["ConfigurationSetName"] = self._configuration_set
        self._client.send_email(**request)
