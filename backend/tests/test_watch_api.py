"""Watch my trip through HTTP, end to end on the laptop: file outbox, local scheduler, no AWS."""

import json
import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import RECORDED_AT
from fastapi.testclient import TestClient

from foglink.api.app import create_app
from foglink.engine.contract import Headline
from foglink.service import Services
from foglink.store.local import SqliteStore
from foglink.watch.crypto import AddressCipher
from foglink.watch.mail import FileOutbox
from foglink.watch.runner import run_due
from foglink.watch.schedulers import LocalScheduler
from foglink.watch.service import WatchService

ADDRESS = "traveller@example.com"
# A trip a day after the recorded weather, so it is still ahead at the test clock.
TRIP = {
    "legs": [
        {
            "id": "leg-1",
            "mode": "train",
            "number": "12230",
            "from": "LKO",
            "to": "NDLS",
            "scheduledDep": "2026-12-18T22:00:00+05:30",
            "scheduledArr": "2026-12-19T06:30:00+05:30",
        },
        {
            "id": "leg-2",
            "mode": "flight",
            "number": "6E 826",
            "from": "DEL",
            "to": "BLR",
            "scheduledDep": "2026-12-19T09:30:00+05:30",
            "scheduledArr": "2026-12-19T12:25:00+05:30",
        },
    ]
}


class Clock:
    def __init__(self) -> None:
        self.now = RECORDED_AT

    def __call__(self) -> Any:
        return self.now


@pytest.fixture
def rig(make_services: Callable[..., Services], tmp_path: Path) -> dict[str, Any]:
    clock = Clock()
    services = make_services()
    services.clock = clock
    store = SqliteStore(tmp_path / "watch.db")
    verdict = {"value": None}

    def assess(legs: Any, transfer: Any, lang: Any) -> Any:
        result = services.assess(legs, transfer, lang)
        if verdict["value"]:
            return replace(result, headline=Headline(verdict["value"], f"{verdict['value']}: changed"))
        return result

    watch = WatchService(
        store=store,
        assess=assess,
        mailer=FileOutbox(tmp_path / "outbox"),
        scheduler=LocalScheduler(store),
        cipher=AddressCipher(b"k" * 32),
        mac_key=b"m" * 32,
        clock=clock,
        base_url="http://localhost:3000",
    )
    client = TestClient(create_app(lambda: services, lambda: watch))
    return {
        "client": client,
        "watch": watch,
        "clock": clock,
        "outbox": tmp_path / "outbox",
        "db": tmp_path / "watch.db",
        "verdict": verdict,
    }


def mails(folder: Path) -> list[dict[str, str]]:
    return [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]


def link_token(text: str, kind: str) -> tuple[str, str]:
    m = re.search(rf"/watch/{kind}\?id=([\w-]+)&token=([\w-]+)", text)
    assert m, text
    return m.group(1), m.group(2)


def test_watch_end_to_end(rig: dict[str, Any], caplog: pytest.LogCaptureFixture) -> None:
    client: TestClient = rig["client"]
    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/watch", json={"trip": TRIP, "email": ADDRESS, "lang": "en"})
    assert r.status_code == 202 and r.json()["status"] == "pending"
    watch_id = r.json()["id"]
    (confirm_mail,) = mails(rig["outbox"])
    assert confirm_mail["to"] == ADDRESS and ADDRESS not in confirm_mail["subject"]
    _, token = link_token(confirm_mail["text"], "confirm")

    assert client.post(f"/api/watch/{watch_id}/confirm", json={"token": "x" * 43}).status_code == 404
    view = client.post(f"/api/watch/{watch_id}/confirm", json={"token": token}).json()
    assert view["status"] == "active" and "email" not in json.dumps(view)

    rig["clock"].now += timedelta(hours=7)
    assert [r.outcome for r in run_due(rig["watch"], rig["watch"].scheduler, rig["clock"]())] == ["quiet"]

    rig["verdict"]["value"] = "risky"
    rig["clock"].now += timedelta(hours=7)
    assert [r.outcome for r in run_due(rig["watch"], rig["watch"].scheduler, rig["clock"]())] == ["sent"]
    alert = mails(rig["outbox"])[-1]
    assert "risky: changed" in alert["text"]
    _, stop_token = link_token(alert["text"], "stop")

    assert client.delete(f"/api/watch/{watch_id}", headers={"x-watch-token": "y" * 43}).status_code == 404
    assert client.delete(f"/api/watch/{watch_id}", headers={"x-watch-token": stop_token}).status_code == 204
    assert client.get(f"/api/watch/{watch_id}", headers={"x-watch-token": stop_token}).status_code == 404

    stored = " ".join(str(v) for (v,) in sqlite3.connect(rig["db"]).execute("SELECT value FROM kv"))
    assert ADDRESS not in stored and "traveller" not in stored
    assert ADDRESS not in caplog.text


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"trip": TRIP, "email": "not-an-address"}, 400),
        ({"trip": TRIP}, 400),
        ({"trip": TRIP, "email": ADDRESS, "cc": "x@example.com"}, 400),
        ({"trip": {"legs": []}, "email": ADDRESS}, 400),
    ],
)
def test_watch_input_is_checked(rig: dict[str, Any], body: dict[str, Any], status: int) -> None:
    r = rig["client"].post("/api/watch", json=body)
    assert r.status_code == status
    assert ADDRESS not in r.text and "not-an-address" not in r.text
    assert mails(rig["outbox"]) == [] if rig["outbox"].exists() else True


def test_one_address_cannot_be_flooded(rig: dict[str, Any]) -> None:
    client: TestClient = rig["client"]
    codes = [
        client.post("/api/watch", json={"trip": TRIP, "email": "VICTIM@Example.com"}).status_code for _ in range(5)
    ]
    assert codes == [202] * 5  # the same answer whether or not the address is capped: no oracle
    assert len(mails(rig["outbox"])) == 3  # but nothing is sent past the cap, whatever the letter case


def test_watch_needs_real_numbers_ordered_legs_and_a_near_date(rig: dict[str, Any]) -> None:
    client: TestClient = rig["client"]
    leg1, leg2 = TRIP["legs"]
    spam = {"trip": {"legs": [{**leg1, "number": "CALL 9876543210"}]}, "email": ADDRESS}
    assert client.post("/api/watch", json=spam).status_code == 400
    overlap = {"trip": {"legs": [leg1, {**leg2, "scheduledDep": "2026-12-19T05:00:00+05:30"}]}, "email": ADDRESS}
    assert "previous leg" in client.post("/api/watch", json=overlap).json()["detail"]
    far = {**leg1, "scheduledDep": "2027-01-20T22:00:00+05:30", "scheduledArr": "2027-01-21T06:30:00+05:30"}
    assert "14 days" in client.post("/api/watch", json={"trip": {"legs": [far]}, "email": ADDRESS}).json()["detail"]
    assert mails(rig["outbox"]) == [] if rig["outbox"].exists() else True


def test_stop_during_a_running_check_wins(rig: dict[str, Any]) -> None:
    client: TestClient = rig["client"]
    watch: WatchService = rig["watch"]
    watch_id = client.post("/api/watch", json={"trip": TRIP, "email": ADDRESS}).json()["id"]
    _, token = link_token(mails(rig["outbox"])[0]["text"], "confirm")
    client.post(f"/api/watch/{watch_id}/confirm", json={"token": token})
    _, stop = link_token(mails(rig["outbox"])[0]["text"], "stop")
    original = watch.assess

    def assess_while_stopping(*args: Any) -> Any:
        result = original(*args)
        assert client.delete(f"/api/watch/{watch_id}", headers={"x-watch-token": stop}).status_code == 204
        return result

    watch.assess = assess_while_stopping
    rig["clock"].now += timedelta(hours=7)
    assert watch.check(watch_id).outcome == "gone"
    assert watch.store.get("watch", f"w:{watch_id}") is None
    assert watch.scheduler.due(rig["clock"]() + timedelta(days=30)) == []  # type: ignore[attr-defined]


def test_malformed_ids_and_tokens(rig: dict[str, Any]) -> None:
    client: TestClient = rig["client"]
    assert client.get("/api/watch/x", headers={"x-watch-token": "a" * 43}).status_code == 400
    assert client.get("/api/watch/abcdefghij").status_code == 400
    assert client.delete("/api/watch/abcdefghij", headers={"x-watch-token": "short"}).status_code == 400
