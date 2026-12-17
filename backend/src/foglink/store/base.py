"""Storage interface. Values are JSON-serialisable; every entry may carry an expiry."""

from __future__ import annotations

from typing import Any, Protocol


class Store(Protocol):
    name: str

    def get(self, namespace: str, key: str) -> Any | None:
        """The stored value, or None when absent or expired."""

    def put(self, namespace: str, key: str, value: Any, ttl_seconds: int | None = None) -> None: ...

    def incr(self, namespace: str, key: str, amount: int, ttl_seconds: int | None = None) -> int:
        """Add to a counter and return the new total. Used for monthly API budgets."""

    def delete(self, namespace: str, key: str) -> None:
        """Remove an entry; removing one that is absent is not an error."""
