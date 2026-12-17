"""Tests for "Watch my trip": cadence, address handling, change detection, caps, tokens, mail and schedulers.

Assessments are built by hand from the contract dataclasses; the values are illustrative, made up for the tests.
No test touches the network: mail goes to a folder outbox and the AWS clients are fakes.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from foglink.engine.contract import (
    Action,
    FogBand,
    FogExposure,
    Headline,
    Lang,
    Leg,
    LegExposure,
    TripAssessment,
    Verdict,
    to_json,
)
from foglink.store.local import SqliteStore
from foglink.watch.cadence import END_GRACE, check_interval, next_check_at, trip_end
from foglink.watch.caps import WatchCaps
from foglink.watch.crypto import AddressCipher, address_mac, hash_token, normalise_address
from foglink.watch.handler import check_handler
from foglink.watch.mail import FileOutbox, SesMailer
from foglink.watch.runner import run_due
from foglink.watch.schedulers import EventBridgeScheduler, LocalScheduler, schedule_name
from foglink.watch.service import WatchNotFound, WatchRefused, WatchService
from foglink.watch.text import missing_translations
from foglink.watch.wiring import default_service

T0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
ADDRESS = "Traveller.One@Example.COM"
NORMALISED = "Traveller.One@example.com"
KEY = bytes(range(32))
MAC_KEY = b"mac-key-for-tests-only-0123456789"


def make_leg(leg_id: str, dep: datetime, hours: float = 2, **extra: Any) -> Leg:
    return Leg(
        id=leg_id,
        mode="flight",
        number="6E 2135",
        from_="DEL",
        to="BLR",
        scheduledDep=dep.isoformat(),
        scheduledArr=(dep + timedelta(hours=hours)).isoformat(),
        **extra,
    )


# ---------------------------------------------------------------- cadence


@pytest.mark.parametrize(
    ("until_departure", "expected"),
    [
        (timedelta(hours=48), timedelta(hours=6)),
        (timedelta(hours=24, minutes=1), timedelta(hours=6)),
        (timedelta(hours=24), timedelta(hours=1)),
        (timedelta(hours=6), timedelta(hours=1)),
        (timedelta(hours=5, minutes=59), timedelta(minutes=15)),
        (timedelta(minutes=1), timedelta(minutes=15)),
    ],
)
def test_check_interval_tightens_as_departure_approaches(until_departure: timedelta, expected: timedelta) -> None:
    legs = [make_leg("a", T0 + until_departure)]
    assert check_interval(legs, T0) == expected


def test_check_interval_is_15_minutes_while_a_leg_is_under_way() -> None:
    legs = [make_leg("a", T0 - timedelta(hours=1), hours=3), make_leg("b", T0 + timedelta(hours=30))]
    assert check_interval(legs, T0) == timedelta(minutes=15)


def test_next_check_is_capped_at_trip_end_and_none_after_it() -> None:
    legs = [make_leg("a", T0 - timedelta(hours=1), hours=1)]  # arrived at T0
    assert trip_end(legs) == T0 + END_GRACE
    assert timedelta(hours=2) == END_GRACE
    assert next_check_at(legs, T0) == T0 + timedelta(minutes=15)
    assert next_check_at(legs, T0 + timedelta(hours=1, minutes=50)) == T0 + END_GRACE
    assert next_check_at(legs, T0 + END_GRACE) is None


def test_next_check_uses_the_cadence() -> None:
    legs = [make_leg("a", T0 + timedelta(days=3))]
    assert next_check_at(legs, T0) == T0 + timedelta(hours=6)


# ---------------------------------------------------------------- address and tokens


def test_normalise_address_lowercases_the_domain_only() -> None:
    assert normalise_address("  " + ADDRESS + " ") == NORMALISED


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "no-at-sign",
        "a@b",
        "a@@b.com",
        "a b@c.com",
        "a@-b.com",
        "<a@b.com>",
        "a@b.com\nBcc: c@d.com",
        "x" * 250 + "@b.com",
    ],
)
def test_normalise_address_refuses_bad_input(bad: str) -> None:
    with pytest.raises(ValueError) as e:
        normalise_address(bad)
    assert bad.strip() == "" or bad.strip() not in str(e.value)


def test_address_mac_ignores_case_and_depends_on_key() -> None:
    assert address_mac(MAC_KEY, "a@b.com") == address_mac(MAC_KEY, "A@B.COM")
    assert address_mac(MAC_KEY, "a@b.com") != address_mac(b"another-key-another-key-0123456", "a@b.com")
    assert "a@b.com" not in address_mac(MAC_KEY, "a@b.com")


def test_cipher_round_trip_uses_fresh_nonce_and_binds_context() -> None:
    cipher = AddressCipher(KEY)
    one, two = cipher.encrypt(NORMALISED, "w1"), cipher.encrypt(NORMALISED, "w1")
    assert one != two
    assert NORMALISED not in one and "Traveller" not in base64.b64decode(one).decode("latin-1")
    assert cipher.decrypt(one, "w1") == NORMALISED
    with pytest.raises(ValueError):
        cipher.decrypt(one, "w2")
    with pytest.raises(ValueError):
        AddressCipher(KEY).decrypt(one[:-4] + "AAAA", "w1")


def test_cipher_needs_a_32_byte_key() -> None:
    with pytest.raises(ValueError):
        AddressCipher(b"short")


def test_hash_token_is_sha256_hex() -> None:
    assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


# ---------------------------------------------------------------- service harness


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class RecordingStore(SqliteStore):
    """The real local store, also keeping every key and value written, to check what reaches storage."""

    def __init__(self, clock: Clock) -> None:
        super().__init__(":memory:", clock=lambda: clock().timestamp())
        self.writes: list[str] = []

    def put(self, namespace: str, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        self.writes.append(json.dumps([namespace, key, value, ttl_seconds], ensure_ascii=False))
        super().put(namespace, key, value, ttl_seconds)

    def incr(self, namespace: str, key: str, amount: int, ttl_seconds: int | None = None) -> int:
        self.writes.append(json.dumps([namespace, key, amount], ensure_ascii=False))
        return super().incr(namespace, key, amount, ttl_seconds)


@dataclass
class FakeTrip:
    """A stand-in for the assessment engine whose answer the test changes between checks."""

    verdict: Verdict = "safe"
    actions: list[Action] = field(default_factory=list)
    bands: dict[str, tuple[FogBand | None, FogBand | None]] = field(default_factory=dict)
    calls: list[tuple[list[Leg], int | None, Lang]] = field(default_factory=list)

    def __call__(self, legs: list[Leg], transfer: int | None, lang: Lang) -> TripAssessment:
        self.calls.append((legs, transfer, lang))
        words = {"en": "Headline", "hi": "मुख्य बात"}[lang]
        return TripAssessment(
            generatedAt="2026-12-18T17:30:00+05:30",
            legs=legs,
            statuses=[],
            exposures=[
                LegExposure(leg.id, FogExposure(10, None, None, *self.bands.get(leg.id, (None, None)), []))
                for leg in legs
            ],
            fog=[],
            connections=[],
            headline=Headline(self.verdict, f"{words}: {self.verdict}"),
            actions=self.actions,
            rights=[],
            alternatives=[],
            sources=[],
        )


@dataclass
class Harness:
    service: WatchService
    clock: Clock
    trip: FakeTrip
    store: RecordingStore
    scheduler: LocalScheduler
    outbox: Path

    def mails(self) -> list[dict[str, Any]]:
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.outbox.glob("*.json"))]

    def legs(self) -> list[Leg]:
        return [
            Leg(
                "leg-1",
                "train",
                "12004",
                "LKO",
                "NDLS",
                (T0 + timedelta(hours=30)).isoformat(),
                (T0 + timedelta(hours=38)).isoformat(),
                name="Illustrative Express",
                fromName="Lucknow",
                toName="New Delhi",
                farePaid=1450.0,
                classOrFare="3A",
            ),
            Leg(
                "leg-2",
                "flight",
                "6E 2135",
                "DEL",
                "BLR",
                (T0 + timedelta(hours=41)).isoformat(),
                (T0 + timedelta(hours=44)).isoformat(),
                linkedToPrevious=False,
            ),
        ]

    def create(self, address: str = ADDRESS, client: str | None = "client-a", lang: Lang = "en") -> str:
        return self.service.create(self.legs(), 90, lang, address, client).id


def token_in(text: str, kind: str) -> str:
    match = re.search(rf"/watch/{kind}#id=[A-Za-z0-9_-]+&token=([A-Za-z0-9_-]+)", text)
    assert match is not None, f"no {kind} link"
    return match.group(1)


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    yield make_harness(tmp_path)


def make_harness(tmp_path: Path, caps: WatchCaps | None = None) -> Harness:
    clock = Clock(T0)
    store = RecordingStore(clock)
    trip = FakeTrip()
    scheduler = LocalScheduler(store)
    outbox = tmp_path / "outbox"
    service = WatchService(
        store=store,
        assess=trip,
        mailer=FileOutbox(outbox, clock=clock),
        scheduler=scheduler,
        cipher=AddressCipher(KEY),
        mac_key=MAC_KEY,
        clock=clock,
        base_url="http://localhost:3000",
        caps=caps or WatchCaps(),
    )
    return Harness(service, clock, trip, store, scheduler, outbox)


def confirmed(h: Harness, **kwargs: Any) -> tuple[str, str]:
    """Create and confirm a watch; returns (watch id, stop token)."""
    watch_id = h.create(**kwargs)
    mail = h.mails()[-1]
    h.service.confirm(watch_id, token_in(mail["text"], "confirm"))
    return watch_id, token_in(mail["text"], "stop")


# ---------------------------------------------------------------- create and confirm


def test_create_sends_one_confirmation_and_nothing_else(h: Harness) -> None:
    created = h.service.create(h.legs(), 90, "en", ADDRESS, "client-a")
    assert created.status == "pending" and len(created.id) >= 20
    mails = h.mails()
    assert len(mails) == 1
    assert mails[0]["to"] == NORMALISED
    assert ADDRESS.lower() not in mails[0]["subject"].lower()
    assert "/watch/confirm#id=" in mails[0]["text"] and "/watch/stop#id=" in mails[0]["text"]
    assert "?id=" not in mails[0]["text"]  # tokens only in the fragment, never in a request line
    assert h.scheduler.due(T0 + timedelta(days=30)) == []
    h.clock.advance(hours=1)
    assert h.service.check(created.id).outcome == "pending"
    assert len(h.mails()) == 1


def test_confirm_with_wrong_token_or_unknown_id_is_not_found(h: Harness) -> None:
    watch_id = h.create()
    stop = token_in(h.mails()[0]["text"], "stop")
    for wid, token in [(watch_id, "wrong"), (watch_id, stop), ("no-such-watch", "wrong")]:
        with pytest.raises(WatchNotFound) as e:
            h.service.confirm(wid, token)
        assert str(e.value) == "watch not found"
    assert h.service.view(watch_id, stop).status == "pending"


def test_confirm_activates_and_schedules_by_cadence(h: Harness) -> None:
    watch_id = h.create()
    view = h.service.confirm(watch_id, token_in(h.mails()[0]["text"], "confirm"))
    assert view.status == "active" and view.lastVerdict == "safe"
    assert view.nextCheckAt == (T0 + timedelta(hours=6)).isoformat()
    assert h.scheduler.due(T0 + timedelta(hours=6)) == [watch_id]
    assert h.trip.calls[-1][1:] == (90, "en")


def test_confirm_refuses_a_trip_that_is_already_over(h: Harness) -> None:
    short = [make_leg("only", T0 + timedelta(minutes=30), hours=1)]
    watch_id = h.service.create(short, None, "en", ADDRESS, "client-a").id
    stop = token_in(h.mails()[0]["text"], "stop")
    h.clock.advance(hours=3, minutes=30)
    with pytest.raises(WatchRefused) as e:
        h.service.confirm(watch_id, token_in(h.mails()[0]["text"], "confirm"))
    assert e.value.reason_code == "trip-over"
    with pytest.raises(WatchNotFound):
        h.service.view(watch_id, stop)


def test_pending_watch_expires_after_a_day(h: Harness) -> None:
    watch_id = h.create()
    h.clock.advance(hours=24, minutes=1)
    with pytest.raises(WatchNotFound):
        h.service.confirm(watch_id, token_in(h.mails()[0]["text"], "confirm"))


def test_create_refuses_a_trip_already_over(h: Harness) -> None:
    h.clock.advance(hours=44 + 2)
    with pytest.raises(WatchRefused) as e:
        h.create()
    assert e.value.reason_code == "trip-over"
    assert h.mails() == []


@pytest.mark.parametrize("address", ["not-an-address", "a@b", ""])
def test_create_refuses_a_bad_address(h: Harness, address: str) -> None:
    with pytest.raises(WatchRefused) as e:
        h.create(address=address)
    assert e.value.reason_code == "bad-address"
    assert h.mails() == []


def test_create_refuses_no_legs(h: Harness) -> None:
    with pytest.raises(WatchRefused) as e:
        h.service.create([], None, "en", ADDRESS, None)
    assert e.value.reason_code == "bad-trip"


# ---------------------------------------------------------------- change detection


def test_first_check_after_confirm_is_quiet_when_nothing_changed(h: Harness) -> None:
    watch_id, _ = confirmed(h)
    h.clock.advance(hours=6)
    result = h.service.check(watch_id)
    assert result.outcome == "quiet" and result.changes == 0
    assert len(h.mails()) == 1
    assert result.nextCheckAt == (h.clock.now + timedelta(hours=1)).isoformat()  # 24 h out now
    assert h.scheduler.due(h.clock.now + timedelta(hours=1)) == [watch_id]


def test_verdict_change_sends_one_alert(h: Harness) -> None:
    watch_id, stop = confirmed(h)
    h.trip.verdict = "risky"
    h.clock.advance(hours=6)
    assert h.service.check(watch_id).outcome == "sent"
    alert = h.mails()[-1]
    assert alert["to"] == NORMALISED
    assert "Headline: risky" in alert["text"]
    alert_stop = token_in(alert["text"], "stop")
    assert alert_stop != stop  # each email carries its own stop link; every one of them works
    assert h.service.view(watch_id, alert_stop).status == "active"
    h.clock.advance(hours=1)
    assert h.service.check(watch_id).outcome == "quiet"
    assert len(h.mails()) == 2
    assert h.service.view(watch_id, stop).lastVerdict == "risky"


def test_action_deadline_entering_window_alerts_once(h: Harness) -> None:
    deadline = T0 + timedelta(hours=20)
    h.trip.actions = [Action("act-refund", "File the refund claim", "detail", deadline.isoformat(), "soon")]
    watch_id, _ = confirmed(h)
    h.clock.advance(hours=6)  # 14 h left: soon, but outside the 12 h window
    assert h.service.check(watch_id).outcome == "quiet"
    h.clock.advance(hours=3)  # 11 h left
    assert h.service.check(watch_id).outcome == "sent"
    assert "File the refund claim" in h.mails()[-1]["text"]
    h.clock.advance(hours=1)
    assert h.service.check(watch_id).outcome == "quiet"
    assert len(h.mails()) == 2


def test_action_marked_now_alerts_at_once(h: Harness) -> None:
    watch_id, _ = confirmed(h)
    h.trip.actions = [Action("act-now", "Go to the counter", "d", (T0 + timedelta(hours=8)).isoformat(), "now")]
    h.clock.advance(hours=6)
    assert h.service.check(watch_id).outcome == "sent"
    assert "Go to the counter" in h.mails()[-1]["text"]


def test_action_in_window_at_confirmation_is_not_alerted_later(h: Harness) -> None:
    h.trip.actions = [Action("act-now", "Go to the counter", "d", (T0 + timedelta(hours=9)).isoformat(), "now")]
    watch_id, _ = confirmed(h)
    h.clock.advance(hours=6)
    assert h.service.check(watch_id).outcome == "quiet"


def test_fog_appearing_alerts_once(h: Harness) -> None:
    h.trip.bands = {"leg-2": ("mist", "clear")}
    watch_id, _ = confirmed(h)
    h.trip.bands = {"leg-2": ("fog", "clear")}
    h.clock.advance(hours=6)
    assert h.service.check(watch_id).outcome == "sent"
    text = h.mails()[-1]["text"]
    assert "Fog forecast at DEL" in text
    h.trip.bands = {"leg-2": ("dense", "clear")}  # worse, but already reported as fog
    h.clock.advance(hours=1)
    assert h.service.check(watch_id).outcome == "quiet"
    h.trip.bands = {"leg-2": ("dense", "dense")}  # the arrival end is new
    h.clock.advance(hours=1)
    assert h.service.check(watch_id).outcome == "sent"
    assert "BLR" in h.mails()[-1]["text"]
    assert len(h.mails()) == 3


def test_alert_lists_only_what_changed(h: Harness) -> None:
    h.trip.bands = {"leg-1": ("fog", None)}
    watch_id, _ = confirmed(h)
    h.trip.verdict = "tight"
    h.clock.advance(hours=6)
    h.service.check(watch_id)
    text = h.mails()[-1]["text"]
    assert "Headline: tight" in text and "LKO" not in text


# ---------------------------------------------------------------- caps


def test_per_address_cap_answers_like_success_and_sends_nothing(h: Harness) -> None:
    for client in ("c1", "c2", "c3"):
        h.create(client=client)
    decoy = h.service.create(h.legs(), 90, "en", ADDRESS.upper(), "c4")  # no error: the caller learns nothing
    assert decoy.status == "pending"
    assert h.service.store.get("watch", f"w:{decoy.id}") is None
    assert len(h.mails()) == 3


def test_confirmed_watches_keep_counting_after_a_day(h: Harness) -> None:
    for client in ("c1", "c2", "c3"):
        confirmed(h, client=client)
    h.clock.advance(hours=25)  # past the pending TTL; the confirmed watches are still alive
    sent = len(h.mails())
    for client in ("c5", "c6", "c7"):
        h.create(address=ADDRESS, client=client)
    assert len(h.mails()) == sent  # still three live watches for the address: nothing more is sent


def test_plus_tags_and_gmail_dots_share_one_cap(h: Harness) -> None:
    for i, variant in enumerate(["vic.tim+1@gmail.com", "victim+2@googlemail.com", "V.I.C.T.I.M@gmail.com"]):
        h.create(address=variant, client=f"c{i}")
    h.create(address="victim@gmail.com", client="c9")
    assert len(h.mails()) == 3


def test_per_address_daily_confirmation_cap_and_next_day(h: Harness) -> None:
    ids = [h.create(client=c) for c in ("c1", "c2", "c3")]
    h.service.stop(ids[0], token_in(h.mails()[0]["text"], "stop"))
    h.create(address=ADDRESS, client="c4")  # answered as usual, nothing sent
    assert len(h.mails()) == 3
    h.clock.advance(days=1)
    h.create(client="c5")  # the pending ones have expired and it is a new day
    assert len(h.mails()) == 4


def test_per_client_daily_cap(h: Harness) -> None:
    for i in range(5):
        h.create(address=f"person{i}@example.com", client="same-client")
    with pytest.raises(WatchRefused) as e:
        h.create(address="person9@example.com", client="same-client")
    assert e.value.reason_code == "client-daily-limit"
    assert len(h.mails()) == 5
    h.create(address="person9@example.com", client="other-client")


def test_missing_client_id_shares_one_bucket(h: Harness) -> None:
    for i in range(5):
        h.create(address=f"person{i}@example.com", client=None)
    with pytest.raises(WatchRefused) as e:
        h.create(address="person9@example.com", client=None)
    assert e.value.reason_code == "client-daily-limit"


def test_global_confirmation_cap(tmp_path: Path) -> None:
    h = make_harness(tmp_path, WatchCaps(global_confirm_daily=2))
    h.create(address="a@example.com", client="c1")
    h.create(address="b@example.com", client="c2")
    with pytest.raises(WatchRefused) as e:
        h.create(address="c@example.com", client="c3")
    assert e.value.reason_code == "service-daily-limit"
    assert len(h.mails()) == 2


def test_global_mail_cap_covers_alerts(tmp_path: Path) -> None:
    h = make_harness(tmp_path, WatchCaps(global_mail_daily=1))
    watch_id, _ = confirmed(h)
    with pytest.raises(WatchRefused) as e:
        h.create(address="b@example.com", client="c2")
    assert e.value.reason_code == "service-daily-limit"
    h.trip.verdict = "risky"
    h.clock.advance(hours=6)
    assert h.service.check(watch_id).outcome == "capped"
    assert len(h.mails()) == 1


def test_per_watch_alert_cap_and_retry_next_day(tmp_path: Path) -> None:
    h = make_harness(tmp_path, WatchCaps(per_watch_alerts_daily=1))
    watch_id, _ = confirmed(h)
    h.trip.verdict = "tight"
    h.clock.advance(hours=6)
    assert h.service.check(watch_id).outcome == "sent"
    h.trip.verdict = "risky"
    h.clock.advance(hours=1)
    assert h.service.check(watch_id).outcome == "capped"
    assert len(h.mails()) == 2
    assert h.scheduler.due(h.clock.now + timedelta(hours=1)) == [watch_id]  # still watched
    h.clock.advance(hours=12)  # a new UTC day; the unsent change is still pending
    assert h.service.check(watch_id).outcome == "sent"
    assert "Headline: risky" in h.mails()[-1]["text"]


# ---------------------------------------------------------------- stop, view and end of trip


def test_stop_needs_the_right_token(h: Harness) -> None:
    watch_id, stop = confirmed(h)
    with pytest.raises(WatchNotFound):
        h.service.stop(watch_id, "wrong")
    assert h.service.view(watch_id, stop).status == "active"
    h.service.stop(watch_id, stop)
    assert h.scheduler.due(T0 + timedelta(days=30)) == []
    with pytest.raises(WatchNotFound):
        h.service.view(watch_id, stop)
    with pytest.raises(WatchNotFound):
        h.service.stop(watch_id, stop)
    assert h.service.check(watch_id).outcome == "gone"


def test_view_never_carries_the_address_or_private_leg_fields(h: Harness) -> None:
    watch_id, stop = confirmed(h)
    view = h.service.view(watch_id, stop)
    body = json.dumps(to_json(view), ensure_ascii=False)
    assert NORMALISED.lower() not in body.lower()
    for private in ("Illustrative Express", "Lucknow", "1450", "farePaid", "fromName"):
        assert private not in body
    assert view.legs[0].classOrFare == "3A" and view.legs[1].number == "6E 2135"
    assert view.nextCheckAt is not None


def test_trip_over_deletes_watch_and_schedule(h: Harness) -> None:
    watch_id, stop = confirmed(h)
    h.clock.now = T0 + timedelta(hours=44) + END_GRACE
    assert h.service.check(watch_id).outcome == "ended"
    assert h.scheduler.due(T0 + timedelta(days=30)) == []
    with pytest.raises(WatchNotFound):
        h.service.view(watch_id, stop)


def test_last_check_before_the_end_is_booked_at_the_end(h: Harness) -> None:
    watch_id, _ = confirmed(h)
    h.clock.now = T0 + timedelta(hours=45, minutes=50)
    result = h.service.check(watch_id)
    assert result.nextCheckAt == (T0 + timedelta(hours=46)).isoformat()


# ---------------------------------------------------------------- privacy


def test_storage_holds_no_address_no_tokens_and_no_private_fields(h: Harness) -> None:
    watch_id, stop = confirmed(h)
    confirm = token_in(h.mails()[0]["text"], "confirm")
    h.trip.verdict = "risky"
    h.clock.advance(hours=6)
    h.service.check(watch_id)
    written = "\n".join(h.store.writes)
    for secret in (NORMALISED.lower(), "traveller.one", stop, confirm):
        assert secret.lower() not in written.lower()
    for private in ("Illustrative Express", "Lucknow", "New Delhi", "1450", "farePaid", "fromName", "toName"):
        assert private not in written
    assert hash_token(stop) in written and hash_token(confirm) in written
    assert "Headline" not in written  # no email body or assessment text is stored


def test_stored_ciphertext_decrypts_back(h: Harness) -> None:
    watch_id = h.create()
    record = h.store.get("watch", f"w:{watch_id}")
    assert record is not None
    assert AddressCipher(KEY).decrypt(record["address"], watch_id) == NORMALISED


def test_store_ttls(h: Harness) -> None:
    watch_id, _ = confirmed(h)
    ttls = [json.loads(w)[3] for w in h.store.writes if json.loads(w)[:2] == ["watch", f"w:{watch_id}"]]
    assert ttls[0] == 24 * 3600
    assert ttls[-1] == int(timedelta(hours=44 + 24).total_seconds())


def test_address_never_logged_or_in_errors(h: Harness, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    errors: list[str] = []
    watch_id, stop = confirmed(h)
    for _ in range(6):
        try:
            h.create(address=ADDRESS, client="c9")
        except WatchRefused as e:
            errors.append(str(e))
    assert errors == ["client-daily-limit"]
    h.trip.verdict = "risky"
    h.clock.advance(hours=6)
    h.service.check(watch_id)
    h.service.stop(watch_id, stop)
    assert errors
    assert caplog.records
    for text in [caplog.text, *errors]:
        assert "traveller.one" not in text.lower()
        assert "example.com" not in text.lower()


def test_mail_failure_on_create_leaves_nothing_behind(h: Harness) -> None:
    class Broken:
        def send(self, to: str, subject: str, text: str) -> None:
            raise RuntimeError("mail service down")

    h.service.mailer = Broken()
    with pytest.raises(RuntimeError):
        h.create()
    h.service.mailer = FileOutbox(h.outbox, clock=h.clock)
    for client in ("c1", "c2"):
        h.create(client=client)  # the failed one does not count as alive


# ---------------------------------------------------------------- Hindi


def test_hindi_emails(h: Harness) -> None:
    watch_id, _ = confirmed(h, lang="hi")
    first = h.mails()[0]
    assert re.search("[\u0900-\u097f]", first["subject"]) and re.search("[\u0900-\u097f]", first["text"])
    h.trip.bands = {"leg-1": ("dense", None)}
    h.clock.advance(hours=6)
    h.service.check(watch_id)
    alert = h.mails()[-1]
    assert "घना कोहरा" in alert["text"] and "मुख्य बात: safe" not in alert["text"]
    assert h.trip.calls[-1][2] == "hi"


# ---------------------------------------------------------------- schedulers


def test_local_scheduler_orders_due_and_replaces(tmp_path: Path) -> None:
    sched = LocalScheduler(SqliteStore(":memory:"))
    sched.schedule("late", T0 + timedelta(hours=3))
    sched.schedule("early", T0 + timedelta(hours=1))
    sched.schedule("middle", T0 + timedelta(hours=2))
    sched.schedule("future", T0 + timedelta(days=1))
    assert sched.due(T0) == []
    assert sched.due(T0 + timedelta(hours=3)) == ["early", "middle", "late"]
    sched.schedule("early", T0 + timedelta(hours=5))  # rescheduled, not duplicated
    sched.cancel("middle")
    sched.cancel("never-scheduled")
    assert sched.due(T0 + timedelta(hours=5)) == ["late", "early"]


class FakeAwsError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeSchedulerClient:
    def __init__(self, fail_create: str | None = None, fail_delete: str | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_create, self.fail_delete = fail_create, fail_delete

    def create_schedule(self, **kwargs: Any) -> None:
        self.calls.append(("create_schedule", kwargs))
        if self.fail_create:
            raise FakeAwsError(self.fail_create)

    def update_schedule(self, **kwargs: Any) -> None:
        self.calls.append(("update_schedule", kwargs))

    def delete_schedule(self, **kwargs: Any) -> None:
        self.calls.append(("delete_schedule", kwargs))
        if self.fail_delete:
            raise FakeAwsError(self.fail_delete)


ARN = "arn:aws:lambda:ap-south-1:000000000000:function:watcher"
ROLE = "arn:aws:iam::000000000000:role/scheduler-invoke"


def test_eventbridge_schedule_request_shape() -> None:
    client = FakeSchedulerClient()
    sched = EventBridgeScheduler("foglink-watch", ARN, ROLE, "ap-south-1", client=client)
    at = datetime(2026, 12, 19, 10, 30, 15, 999, tzinfo=UTC) + timedelta(hours=5, minutes=30)
    sched.schedule("Ab_c-1", at.astimezone(T0.tzinfo))
    ((name, request),) = client.calls
    assert name == "create_schedule"
    assert request == {
        "Name": "watch-Ab_c-1",
        "GroupName": "foglink-watch",
        "ScheduleExpression": "at(2026-12-19T16:00:15)",
        "ScheduleExpressionTimezone": "UTC",
        "FlexibleTimeWindow": {"Mode": "OFF"},
        "ActionAfterCompletion": "DELETE",
        "State": "ENABLED",
        "Target": {
            "Arn": ARN,
            "RoleArn": ROLE,
            "Input": '{"watchId": "Ab_c-1"}',
            "RetryPolicy": {"MaximumRetryAttempts": 2, "MaximumEventAgeInSeconds": 900},
        },
    }


def test_eventbridge_reschedule_updates_on_conflict() -> None:
    client = FakeSchedulerClient(fail_create="ConflictException")
    EventBridgeScheduler("g", ARN, ROLE, "ap-south-1", client=client).schedule("w1", T0)
    assert [c[0] for c in client.calls] == ["create_schedule", "update_schedule"]
    assert client.calls[1][1] == client.calls[0][1]


def test_eventbridge_other_errors_propagate() -> None:
    client = FakeSchedulerClient(fail_create="ValidationException")
    with pytest.raises(FakeAwsError):
        EventBridgeScheduler("g", ARN, ROLE, "ap-south-1", client=client).schedule("w1", T0)


def test_eventbridge_cancel_ignores_missing_schedule_only() -> None:
    client = FakeSchedulerClient(fail_delete="ResourceNotFoundException")
    EventBridgeScheduler("g", ARN, ROLE, "ap-south-1", client=client).cancel("w1")
    assert client.calls == [("delete_schedule", {"Name": "watch-w1", "GroupName": "g"})]
    client = FakeSchedulerClient(fail_delete="AccessDeniedException")
    with pytest.raises(FakeAwsError):
        EventBridgeScheduler("g", ARN, ROLE, "ap-south-1", client=client).cancel("w1")


def test_schedule_name_is_sanitised_and_bounded() -> None:
    assert schedule_name("a/b c") == "watch-a-b-c"
    assert len(schedule_name("x" * 100)) == 64
    assert re.fullmatch(r"[0-9A-Za-z_.-]{1,64}", schedule_name("é" * 70))


# ---------------------------------------------------------------- mailers


def test_file_outbox_writes_one_json_file_per_email(tmp_path: Path) -> None:
    outbox = FileOutbox(tmp_path / "out", clock=lambda: T0)
    outbox.send("a@example.com", "Subject", "Body ✓")
    outbox.send("b@example.com", "Subject 2", "Body 2")
    files = sorted((tmp_path / "out").glob("*.json"))
    assert len(files) == 2
    first = json.loads(files[0].read_text(encoding="utf-8"))
    assert first == {"to": "a@example.com", "subject": "Subject", "text": "Body ✓", "sent_at": T0.isoformat()}
    assert "example" not in files[0].name


class FakeSesClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def send_email(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


def test_ses_mailer_request_shape() -> None:
    client = FakeSesClient()
    SesMailer("alerts@foglink.example", "ap-south-1", "foglink-config", client=client).send("a@example.com", "S", "T")
    assert client.calls == [
        {
            "FromEmailAddress": "alerts@foglink.example",
            "Destination": {"ToAddresses": ["a@example.com"]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": "S", "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": "T", "Charset": "UTF-8"}},
                }
            },
            "ConfigurationSetName": "foglink-config",
        }
    ]
    client = FakeSesClient()
    SesMailer("alerts@foglink.example", "ap-south-1", client=client).send("a@example.com", "S", "T")
    assert "ConfigurationSetName" not in client.calls[0]


def test_email_catalogue_is_complete() -> None:
    assert missing_translations() == []


# ---------------------------------------------------------------- run_due, handler and wiring


def test_run_due_processes_due_watches_only(h: Harness) -> None:
    first, _ = confirmed(h, client="c1")
    h.clock.advance(hours=2)
    second, _ = confirmed(h, client="c2")
    h.trip.verdict = "risky"
    h.clock.advance(hours=4)  # first is due (T0 + 6 h), second not until T0 + 8 h
    results = run_due(h.service, h.scheduler, h.clock.now)
    assert [(r.watchId, r.outcome) for r in results] == [(first, "sent")]
    h.clock.advance(hours=2)  # first is due again hourly (T0 + 7 h), second at T0 + 8 h; earliest first
    results = run_due(h.service, h.scheduler, h.clock.now)
    assert [(r.watchId, r.outcome) for r in results] == [(first, "quiet"), (second, "sent")]


def test_run_due_keeps_going_after_one_failure(h: Harness, caplog: pytest.LogCaptureFixture) -> None:
    confirmed(h, client="c1")
    confirmed(h, client="c2")
    calls = {"n": 0}
    real = h.service.assess

    def flaky(legs: list[Leg], transfer: int | None, lang: Lang) -> TripAssessment:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("source down")
        return real(legs, transfer, lang)

    h.service.assess = flaky
    h.clock.advance(hours=6)
    results = run_due(h.service, h.scheduler, h.clock.now)
    assert [r.outcome for r in results] == ["failed", "quiet"]
    assert "RuntimeError" in caplog.text


def test_failed_assessment_still_books_the_next_check(h: Harness) -> None:
    watch_id, _ = confirmed(h)

    def broken(legs: list[Leg], transfer: int | None, lang: Lang) -> TripAssessment:
        raise RuntimeError("source down")

    h.service.assess = broken
    h.clock.advance(hours=6)
    result = h.service.check(watch_id)
    assert result.outcome == "failed"
    assert h.scheduler.due(h.clock.now + timedelta(hours=1)) == [watch_id]  # not lost on AWS either


def test_check_handler_reads_watch_id(h: Harness) -> None:
    watch_id, _ = confirmed(h)
    h.clock.advance(hours=6)
    answer = check_handler({"watchId": watch_id}, None, service_factory=lambda: h.service)
    assert answer == {"watchId": watch_id, "outcome": "quiet"}


@pytest.mark.parametrize("event", [{}, {"watchId": 5}, {"watchId": "bad id!"}, {"watchId": "x" * 100}, "text"])
def test_check_handler_ignores_bad_events(h: Harness, event: Any) -> None:
    assert check_handler(event, None, service_factory=lambda: h.service) == {"outcome": "ignored"}


def test_default_service_runs_locally_from_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import base64

    from foglink.watch.mail import FileOutbox as Outbox
    from foglink.watch.schedulers import LocalScheduler as Local

    monkeypatch.setenv("FOGLINK_LOCAL_DB", str(tmp_path / "core.db"))
    monkeypatch.setenv("FOGLINK_WATCH_DB", str(tmp_path / "watch.db"))
    monkeypatch.setenv("FOGLINK_OUTBOX_DIR", str(tmp_path / "outbox"))
    monkeypatch.setenv("FOGLINK_WATCH_KEY", base64.b64encode(b"a" * 32).decode())
    monkeypatch.setenv("FOGLINK_WATCH_HMAC_KEY", base64.b64encode(b"b" * 32).decode())
    default_service.cache_clear()
    try:
        service = default_service()
        assert isinstance(service.mailer, Outbox) and isinstance(service.scheduler, Local)
        assert service.base_url == "http://localhost:5173"
    finally:
        default_service.cache_clear()


def test_aws_refuses_to_run_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    from foglink.watch.wiring import _keys

    monkeypatch.setenv("FOGLINK_STORE", "dynamodb")
    monkeypatch.delenv("FOGLINK_WATCH_KEY", raising=False)
    monkeypatch.delenv("FOGLINK_WATCH_HMAC_KEY", raising=False)
    monkeypatch.delenv("FOGLINK_SSM_PREFIX", raising=False)
    with pytest.raises(RuntimeError, match="not configured"):
        _keys()
