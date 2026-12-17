"""Pick the store from FOGLINK_STORE: "local" (default) or "dynamodb"."""

from __future__ import annotations

import os

from foglink.data import BACKEND_DIR
from foglink.store.base import Store
from foglink.store.dynamo import DynamoStore
from foglink.store.local import SqliteStore


def store_from_env() -> Store:
    kind = os.environ.get("FOGLINK_STORE", "local")
    if kind == "dynamodb":
        return DynamoStore(os.environ.get("FOGLINK_TABLE", "foglink"))
    if kind == "local":
        return SqliteStore(os.environ.get("FOGLINK_LOCAL_DB", str(BACKEND_DIR / ".local" / "foglink.db")))
    raise ValueError(f"FOGLINK_STORE must be 'local' or 'dynamodb', not {kind!r}")
