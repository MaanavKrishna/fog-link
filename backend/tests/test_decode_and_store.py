import pytest

from foglink.engine.contract import Deadline, Leg, Rule, RunwayVisualRange, SourceRef, to_json
from foglink.engine.decode import DecodeError, from_json
from foglink.store.dynamo import DynamoStore
from foglink.store.local import SqliteStore

LEG_JSON = {
    "id": "l1",
    "mode": "train",
    "number": "12230",
    "from": "LKO",
    "to": "NDLS",
    "scheduledDep": "2026-12-17T22:00:00+05:30",
    "scheduledArr": "2026-12-18T06:30:00+05:30",
}


def test_leg_round_trip_restores_from_key() -> None:
    leg = from_json(Leg, LEG_JSON)
    assert leg.from_ == "LKO"
    assert to_json(leg) == LEG_JSON  # optional fields left out, `from` restored


def test_optional_vs_nullable_fields() -> None:
    assert "trend" not in to_json(RunwayVisualRange("28", 100, False))
    assert to_json(Deadline("none")) == {"kind": "none"}
    assert to_json(SourceRef("a", "b", "c", "live"))["freshness"] == "live"


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"mode": "bus"}, "$.mode: 'bus' is not one of"),
        ({"from": None}, "$.from: expected str"),
        ({"farePaid": "a lot"}, "$.farePaid"),
        ({"linkedToPrevious": 1}, "$.linkedToPrevious"),
    ],
)
def test_bad_values_name_their_path(patch: dict[str, object], message: str) -> None:
    with pytest.raises(DecodeError, match=message.replace("$", r"\$").replace("(", r"\(")):
        from_json(Leg, {**LEG_JSON, **patch})


def test_missing_required_field() -> None:
    data = dict(LEG_JSON)
    del data["scheduledArr"]
    with pytest.raises(DecodeError, match=r"\$.scheduledArr: missing"):
        from_json(Leg, data)


def test_int_accepted_where_float_expected_but_not_bool() -> None:
    assert from_json(Leg, {**LEG_JSON, "farePaid": 1250}).farePaid == 1250.0
    with pytest.raises(DecodeError):
        from_json(Leg, {**LEG_JSON, "farePaid": True})


def test_rule_with_unknown_trigger_is_rejected() -> None:
    rule = {
        "id": "r",
        "mode": "train",
        "situation": "s",
        "entitlement": "e",
        "action": "a",
        "deadline": {"kind": "none"},
        "status": "settled",
        "quote": "q",
        "source": {"id": "x", "label": "x", "url": "x", "freshness": "history"},
        "trigger": "sunny-day",
    }
    with pytest.raises(DecodeError, match="trigger"):
        from_json(Rule, rule)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_sqlite_store_expiry_and_counter() -> None:
    clock = Clock()
    store = SqliteStore(":memory:", clock=clock)
    store.put("ns", "k", {"a": 1}, ttl_seconds=10)
    assert store.get("ns", "k") == {"a": 1}
    clock.now += 10
    assert store.get("ns", "k") is None
    assert store.incr("b", "m", 2, ttl_seconds=100) == 2
    assert store.incr("b", "m", 2, ttl_seconds=100) == 4
    clock.now += 100
    assert store.incr("b", "m", 2, ttl_seconds=100) == 2  # expired counter restarts


class FakeTable:
    """The three DynamoDB Table calls the store uses, in memory."""

    def __init__(self) -> None:
        self.items: dict[str, dict[str, object]] = {}

    def get_item(self, Key: dict[str, str]) -> dict[str, object]:
        item = self.items.get(Key["pk"])
        return {"Item": item} if item else {}

    def delete_item(self, Key: dict[str, str]) -> None:
        self.items.pop(Key["pk"], None)

    def put_item(self, Item: dict[str, object]) -> None:
        self.items[str(Item["pk"])] = Item

    def update_item(
        self, Key: dict[str, str], ExpressionAttributeValues: dict[str, object], **_: object
    ) -> dict[str, object]:
        item = self.items.setdefault(
            Key["pk"], {"pk": Key["pk"], "n": 0, "expires_at": ExpressionAttributeValues[":e"]}
        )
        item["n"] = int(item["n"]) + int(ExpressionAttributeValues[":a"])  # type: ignore[call-overload]
        return {"Attributes": {"n": item["n"]}}


def test_dynamo_store_with_fake_table() -> None:
    clock = Clock()
    store = DynamoStore("t", table=FakeTable(), clock=clock)
    store.put("ns", "k", [1, 2], ttl_seconds=5)
    assert store.get("ns", "k") == [1, 2]
    clock.now += 6
    assert store.get("ns", "k") is None  # TTL deletion is lazy, so reads check expiry
    assert store.incr("budget", "x", 2) == 2
    assert store.incr("budget", "x", 2) == 4


def test_budget_counter_reads_back_on_dynamodb() -> None:
    from foglink.adapters.http import Budget

    budget = Budget(DynamoStore("t", table=FakeTable()), "railradar", 5, 5)
    budget.spend(1)
    budget.spend(1)
    assert budget.spent() == 2


def test_delete_on_both_stores() -> None:
    for store in (SqliteStore(":memory:"), DynamoStore("t", table=FakeTable())):
        store.put("ns", "k", 1)
        store.delete("ns", "k")
        store.delete("ns", "absent")
        assert store.get("ns", "k") is None
