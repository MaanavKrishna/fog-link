"""One-off check times for watches: a store-backed list for local runs, and EventBridge Scheduler on AWS.

Both replace any earlier time for the same watch; `cancel` of an unknown watch is not an error.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any, ClassVar, Protocol

from foglink.engine.timeutil import parse_iso
from foglink.store.base import Store


class CheckScheduler(Protocol):
    def schedule(self, watch_id: str, at: datetime) -> None: ...

    def cancel(self, watch_id: str) -> None: ...


class LocalScheduler:
    """Due times under one store key, as a list of {id, at}. For a single process on a laptop: the list is read
    and written whole, so two writers at once could lose an entry."""

    NAMESPACE, KEY = "watch-schedule", "due"

    def __init__(self, store: Store) -> None:
        self._store = store

    def _entries(self) -> list[dict[str, str]]:
        value = self._store.get(self.NAMESPACE, self.KEY)
        return list(value) if isinstance(value, list) else []

    def _save(self, entries: list[dict[str, str]]) -> None:
        entries.sort(key=lambda e: (parse_iso(e["at"]), e["id"]))
        self._store.put(self.NAMESPACE, self.KEY, entries)

    def schedule(self, watch_id: str, at: datetime) -> None:
        entries = [e for e in self._entries() if e["id"] != watch_id]
        entries.append({"id": watch_id, "at": at.astimezone(UTC).isoformat()})
        self._save(entries)

    def cancel(self, watch_id: str) -> None:
        entries = self._entries()
        kept = [e for e in entries if e["id"] != watch_id]
        if len(kept) != len(entries):
            self._save(kept)

    def due(self, now: datetime) -> list[str]:
        """Ids whose time has come, earliest first."""
        return [e["id"] for e in self._entries() if parse_iso(e["at"]) <= now]


_NAME_BAD = re.compile(r"[^0-9A-Za-z_.-]")
_NAME_MAX = 64


def schedule_name(watch_id: str) -> str:
    """`watch-<id>` in EventBridge Scheduler's allowed characters and length. Built from the watch id only."""
    return _NAME_BAD.sub("-", f"watch-{watch_id}")[:_NAME_MAX]


def _error_code(error: Exception) -> str | None:
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        code = response.get("Error", {}).get("Code")
        return code if isinstance(code, str) else None
    return None


class EventBridgeScheduler:
    """One `at()` schedule per watch, deleted by EventBridge after it runs. boto3 is imported only when no client
    is given."""

    RETRY_POLICY: ClassVar[dict[str, int]] = {"MaximumRetryAttempts": 2, "MaximumEventAgeInSeconds": 900}

    def __init__(self, group: str, target_arn: str, role_arn: str, region: str, client: Any = None) -> None:
        self._group, self._target_arn, self._role_arn = group, target_arn, role_arn
        if client is None:
            import boto3

            client = boto3.client("scheduler", region_name=region)
        self._client = client

    def _request(self, watch_id: str, at: datetime) -> dict[str, Any]:
        return {
            "Name": schedule_name(watch_id),
            "GroupName": self._group,
            "ScheduleExpression": f"at({at.astimezone(UTC):%Y-%m-%dT%H:%M:%S})",
            "ScheduleExpressionTimezone": "UTC",
            "FlexibleTimeWindow": {"Mode": "OFF"},
            "ActionAfterCompletion": "DELETE",
            "State": "ENABLED",
            "Target": {
                "Arn": self._target_arn,
                "RoleArn": self._role_arn,
                "Input": json.dumps({"watchId": watch_id}),
                "RetryPolicy": dict(self.RETRY_POLICY),
            },
        }

    def schedule(self, watch_id: str, at: datetime) -> None:
        request = self._request(watch_id, at)
        try:
            self._client.create_schedule(**request)
        except Exception as e:
            if _error_code(e) != "ConflictException":
                raise
            self._client.update_schedule(**request)

    def cancel(self, watch_id: str) -> None:
        try:
            self._client.delete_schedule(Name=schedule_name(watch_id), GroupName=self._group)
        except Exception as e:
            if _error_code(e) != "ResourceNotFoundException":
                raise
