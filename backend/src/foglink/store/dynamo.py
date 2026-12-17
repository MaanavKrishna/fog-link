"""DynamoDB store for Lambda. Table: partition key `pk` (string), TTL attribute `expires_at` (epoch seconds).

DynamoDB deletes expired items lazily, so reads also check `expires_at`. boto3 is imported only when no table
object is passed in, so the module loads without the optional AWS extra.
"""

from __future__ import annotations

import json
import time
from typing import Any


class DynamoStore:
    name = "dynamodb"

    def __init__(self, table_name: str, table: Any = None, clock: Any = time.time) -> None:
        if table is None:
            import boto3  # optional dependency: `uv sync --extra aws`

            table = boto3.resource("dynamodb").Table(table_name)
        self._table = table
        self._clock = clock

    @staticmethod
    def _pk(namespace: str, key: str) -> str:
        return f"{namespace}#{key}"

    def get(self, namespace: str, key: str) -> Any | None:
        item = self._table.get_item(Key={"pk": self._pk(namespace, key)}).get("Item")
        if item is None:
            return None
        expires = item.get("expires_at")
        if expires is not None and float(expires) <= self._clock():
            return None
        if "value" not in item:
            return int(item["n"])  # a counter written by incr()
        return json.loads(item["value"])

    def put(self, namespace: str, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        item: dict[str, Any] = {"pk": self._pk(namespace, key), "value": json.dumps(value)}
        if ttl_seconds is not None:
            item["expires_at"] = int(self._clock() + ttl_seconds)
        self._table.put_item(Item=item)

    def delete(self, namespace: str, key: str) -> None:
        self._table.delete_item(Key={"pk": self._pk(namespace, key)})

    def incr(self, namespace: str, key: str, amount: int, ttl_seconds: int | None = None) -> int:
        """Atomic add. The counter is kept as a number attribute `n`, apart from JSON values."""
        expires = int(self._clock() + ttl_seconds) if ttl_seconds is not None else None
        result = self._table.update_item(
            Key={"pk": self._pk(namespace, key)},
            UpdateExpression="ADD n :a SET expires_at = if_not_exists(expires_at, :e)",
            ExpressionAttributeValues={":a": amount, ":e": expires},
            ReturnValues="UPDATED_NEW",
        )
        return int(result["Attributes"]["n"])
