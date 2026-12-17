"""The watch service: store a trip, confirm by email, re-check on a schedule, alert on change, stop, expire.

Privacy: the address is stored only as AES-GCM ciphertext plus an HMAC for counting; it is never logged, never put
in a store key or schedule name, and never in an exception message. Legs are stored without names or fares.
Tokens are random and stored only as SHA-256 hashes.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlencode

from foglink.engine.contract import Lang, Leg, TripAssessment, Verdict, to_json
from foglink.engine.decode import from_json
from foglink.engine.text import band_name
from foglink.engine.text import t as engine_t
from foglink.engine.timeutil import ist_date, ist_hhmm, parse_iso
from foglink.store.base import Store
from foglink.watch import text
from foglink.watch.cadence import last_arrival, next_check_at, trip_end
from foglink.watch.caps import DailyCounter, WatchCaps
from foglink.watch.changes import Changes, detect, snapshot
from foglink.watch.crypto import AddressCipher, address_mac, hash_token, normalise_address, token_matches
from foglink.watch.mail import Mailer
from foglink.watch.schedulers import CheckScheduler

log = logging.getLogger("foglink.watch")

NAMESPACE = "watch"
MAX_LEGS = 6
MAX_STOP_LINKS = 64  # stop-link hashes kept per watch: one per email sent, oldest dropped first
STOPPED_KEEP = timedelta(days=2)
PENDING_TTL = timedelta(hours=24)
KEEP_AFTER_ARRIVAL = timedelta(days=1)
Assess = Callable[[list[Leg], int | None, Lang], TripAssessment]
Status = Literal["pending", "active"]
Outcome = Literal["sent", "quiet", "capped", "failed", "pending", "ended", "gone"]


class WatchNotFound(LookupError):
    """Unknown watch or wrong token: the same error for both."""

    def __init__(self) -> None:
        super().__init__("watch not found")


class WatchRefused(ValueError):
    """Refused by a cap or for bad input. The message is the reason code only."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass(frozen=True)
class WatchCreated:
    id: str
    status: Status = "pending"


@dataclass(frozen=True)
class WatchView:
    id: str
    status: Status
    lang: Lang
    legs: list[Leg]
    transferMinutes: int | None
    lastVerdict: Verdict | None
    lastCheckedAt: str | None
    nextCheckAt: str | None
    endsAt: str


@dataclass(frozen=True)
class CheckResult:
    watchId: str
    outcome: Outcome
    changes: int = 0
    nextCheckAt: str | None = None


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _private_free(leg: Leg) -> Leg:
    return replace(leg, name=None, farePaid=None, fromName=None, toName=None)


def _valid_trip(legs: list[Leg], transfer: int | None, lang: str) -> None:
    if lang not in ("en", "hi"):
        raise WatchRefused("bad-lang")
    if not 1 <= len(legs) <= MAX_LEGS or len({leg.id for leg in legs}) != len(legs):
        raise WatchRefused("bad-trip")
    if transfer is not None and (isinstance(transfer, bool) or not 0 <= transfer <= 1440):
        raise WatchRefused("bad-trip")
    try:
        for leg in legs:
            if parse_iso(leg.scheduledArr) <= parse_iso(leg.scheduledDep):
                raise WatchRefused("bad-trip")
    except (ValueError, TypeError):
        raise WatchRefused("bad-trip") from None


@dataclass
class WatchService:
    store: Store
    assess: Assess
    mailer: Mailer
    scheduler: CheckScheduler
    cipher: AddressCipher
    mac_key: bytes
    clock: Callable[[], datetime]
    base_url: str
    caps: WatchCaps = field(default_factory=WatchCaps)

    # ------------------------------------------------------------ public

    def create(self, legs: list[Leg], transfer: int | None, lang: Lang, email: str, client: str | None) -> WatchCreated:
        _valid_trip(legs, transfer, lang)
        try:
            address = normalise_address(email)
        except ValueError:
            raise WatchRefused("bad-address") from None
        now = self.clock()
        if now >= trip_end(legs):
            raise WatchRefused("trip-over")
        mac = address_mac(self.mac_key, address)
        counter = DailyCounter(self.store, self.clock)
        if not counter.take(f"client:{client or 'none'}", self.caps.per_client_daily):
            raise WatchRefused("client-daily-limit")
        alive = self._alive(mac)
        confirmed = [e for e in alive if e.get("confirmed")]
        if len(confirmed) >= self.caps.per_address_alive or not counter.take(
            f"address-confirm:{mac}", self.caps.per_address_confirm_daily
        ):
            # Answer exactly as for a new watch and send nothing: the caller must not learn whether this address
            # is watched, and cannot use the reply to probe it.
            log.info("watch request for a capped address answered without sending")
            return WatchCreated(secrets.token_urlsafe(16))
        if not counter.take("global-confirm", self.caps.global_confirm_daily) or not counter.take(
            "global-mail", self.caps.global_mail_daily
        ):
            raise WatchRefused("service-daily-limit")

        watch_id = secrets.token_urlsafe(16)
        confirm, stop = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        stored_legs = [_private_free(leg) for leg in legs]
        record: dict[str, Any] = {
            "id": watch_id,
            "status": "pending",
            "lang": lang,
            "legs": to_json(stored_legs),
            "transferMinutes": transfer,
            "address": self.cipher.encrypt(address, watch_id),
            "addressMac": mac,
            "confirmHashes": [hash_token(confirm)],
            "stopHashes": [hash_token(stop)],
            "createdAt": _iso(now),
            "snapshot": None,
            "lastVerdict": None,
            "lastCheckedAt": None,
            "nextCheckAt": None,
        }
        self.store.put(NAMESPACE, f"w:{watch_id}", record, int(PENDING_TTL.total_seconds()))
        self._remember_alive(mac, watch_id, now + PENDING_TTL, alive)
        subject = text.t(lang, "confirm.subject")
        body = text.t(
            lang,
            "confirm.body",
            trip="\n".join(self._leg_line(lang, leg) for leg in stored_legs),
            confirm=self._link("confirm", watch_id, confirm),
            stop=self._link("stop", watch_id, stop),
        )
        try:
            self.mailer.send(address, subject, body)
        except Exception as e:
            log.warning("watch %s: confirmation email failed (%s); watch removed", watch_id, type(e).__name__)
            self._delete(record)
            raise
        log.info("watch %s created, confirmation sent", watch_id)
        return WatchCreated(watch_id)

    def confirm(self, watch_id: str, token: str) -> WatchView:
        record = self._authorised(watch_id, token, ("confirmHashes",))
        if record["status"] == "active":
            return self._view(record)
        legs = self._legs(record)
        now = self.clock()
        if now >= trip_end(legs):
            self._delete(record)
            raise WatchRefused("trip-over")
        assessment = self.assess(legs, record["transferMinutes"], record["lang"])
        record.update(status="active", confirmedAt=_iso(now), snapshot=snapshot(assessment, now))
        record.update(lastVerdict=assessment.headline.verdict, lastCheckedAt=_iso(now))
        self._book_next(record, legs, now)
        self._mark_confirmed(record["addressMac"], watch_id, last_arrival(legs) + KEEP_AFTER_ARRIVAL)
        log.info("watch %s confirmed", watch_id)
        return self._view(record)

    def check(self, watch_id: str) -> CheckResult:
        """Re-assess one watch, email what changed, and book the next check. Called by the scheduler."""
        record = self.store.get(NAMESPACE, f"w:{watch_id}")
        if record is None:
            self.scheduler.cancel(watch_id)
            return CheckResult(watch_id, "gone")
        if record["status"] != "active":
            return CheckResult(watch_id, "pending")
        legs = self._legs(record)
        now = self.clock()
        if now >= trip_end(legs):
            self._delete(record)
            log.info("watch %s ended after the trip", watch_id)
            return CheckResult(watch_id, "ended")
        try:
            assessment = self.assess(legs, record["transferMinutes"], record["lang"])
        except Exception as e:
            # Book the next check anyway: on AWS the one-off schedule is gone once it has run.
            log.warning("watch %s: assessment failed (%s)", watch_id, type(e).__name__)
            at = self._book_next(record, legs, now)
            return CheckResult(watch_id, "failed", 0, _iso(at) if at else None)
        if self._stopped(watch_id):
            self.scheduler.cancel(watch_id)
            return CheckResult(watch_id, "gone")
        changes, new_snapshot = detect(record["snapshot"], assessment, now)
        outcome: Outcome = "quiet"
        if changes.count:
            outcome = self._alert(record, legs, changes)
        if outcome in ("quiet", "sent"):
            record["snapshot"] = new_snapshot  # undelivered changes stay pending for the next check
        record.update(lastVerdict=assessment.headline.verdict, lastCheckedAt=_iso(now))
        at = self._book_next(record, legs, now)
        log.info("watch %s checked: %s, %d change(s)", watch_id, outcome, changes.count)
        return CheckResult(watch_id, outcome, changes.count, _iso(at) if at else None)

    def stop(self, watch_id: str, token: str) -> None:
        record = self._authorised(watch_id, token, ("stopHashes",))
        # Written first and checked by a check already running, so a stop during a check cannot be undone by it.
        self.store.put(NAMESPACE, f"stopped:{watch_id}", True, int(STOPPED_KEEP.total_seconds()))
        self._delete(record)
        log.info("watch %s stopped", watch_id)

    def view(self, watch_id: str, token: str) -> WatchView:
        """Accepts the stop token (in every email) or the confirm token."""
        return self._view(self._authorised(watch_id, token, ("stopHashes", "confirmHashes")))

    # ------------------------------------------------------------ internals

    def _authorised(self, watch_id: str, token: str, which: tuple[str, ...]) -> dict[str, Any]:
        record = self.store.get(NAMESPACE, f"w:{watch_id}")
        hashes = [h for key in which for h in record.get(key, [])] if isinstance(record, dict) else []
        ok = token_matches(token, hashes)
        if not isinstance(record, dict) or not ok:
            raise WatchNotFound()
        return record

    def _legs(self, record: dict[str, Any]) -> list[Leg]:
        return from_json(list[Leg], record["legs"], "$.legs")

    def _stopped(self, watch_id: str) -> bool:
        return self.store.get(NAMESPACE, f"stopped:{watch_id}") is not None

    def _book_next(self, record: dict[str, Any], legs: list[Leg], now: datetime) -> datetime | None:
        if self._stopped(record["id"]):
            self.scheduler.cancel(record["id"])
            return None
        at = next_check_at(legs, now)
        record["nextCheckAt"] = _iso(at) if at else None
        ttl = int((last_arrival(legs) + KEEP_AFTER_ARRIVAL - now).total_seconds())
        self.store.put(NAMESPACE, f"w:{record['id']}", record, max(ttl, 60))
        if at is not None:
            self.scheduler.schedule(record["id"], at)
        return at

    def _alert(self, record: dict[str, Any], legs: list[Leg], changes: Changes) -> Outcome:
        counter = DailyCounter(self.store, self.clock)
        if not counter.take(f"watch-alerts:{record['id']}", self.caps.per_watch_alerts_daily) or not counter.take(
            "global-mail", self.caps.global_mail_daily
        ):
            log.warning("watch %s: alert held back by a daily cap", record["id"])
            return "capped"
        lang: Lang = record["lang"]
        stop = secrets.token_urlsafe(32)  # a fresh stop link per email: only hashes are kept, so none is reused
        first, *later = record["stopHashes"]  # the confirmation email's stop link always keeps working
        record["stopHashes"] = [first, *[*later, hash_token(stop)][-(MAX_STOP_LINKS - 1) :]]
        body = self._alert_text(lang, record, changes, stop)
        try:
            address = self.cipher.decrypt(record["address"], record["id"])
            self.mailer.send(address, text.t(lang, "alert.subject"), body)
        except Exception as e:
            log.warning("watch %s: alert email failed (%s)", record["id"], type(e).__name__)
            return "failed"
        return "sent"

    def _alert_text(self, lang: Lang, record: dict[str, Any], changes: Changes, stop_token: str) -> str:
        lines = [text.t(lang, "alert.intro"), ""]
        if changes.verdict is not None:
            old, new = changes.verdict
            lines.append(
                text.t(
                    lang,
                    "alert.verdict",
                    new=text.verdict_name(lang, new),
                    old=text.verdict_name(lang, old),
                    headline=changes.headline,
                )
            )
        for action in changes.actions:
            deadline = parse_iso(action.deadline or "")
            lines.append(
                text.t(lang, "alert.action", date=ist_date(deadline), time=ist_hhmm(deadline), title=action.title)
            )
        for fog in changes.fog:
            leg = fog.leg
            when = parse_iso(leg.scheduledDep if fog.end == "dep" else leg.scheduledArr)
            band = band_name(lang, fog.band)
            lines.append(
                text.t(
                    lang,
                    f"alert.fog_{fog.end}",
                    band=band[:1].upper() + band[1:],
                    place=leg.from_ if fog.end == "dep" else leg.to,
                    leg=engine_t(lang, f"mode.{leg.mode}", number=leg.number),
                    time=ist_hhmm(when),
                )
            )
        lines += ["", text.t(lang, "alert.footer", stop=self._link("stop", record["id"], stop_token))]
        return "\n".join(lines)

    def _link(self, kind: str, watch_id: str, token: str) -> str:
        # After "#": a fragment never leaves the browser, so the token is in no server, CDN or hosting log.
        return f"{self.base_url.rstrip('/')}/watch/{kind}#{urlencode({'id': watch_id, 'token': token})}"

    def _leg_line(self, lang: Lang, leg: Leg) -> str:
        dep = parse_iso(leg.scheduledDep)
        return text.t(
            lang,
            "trip.leg",
            leg=engine_t(lang, f"mode.{leg.mode}", number=leg.number),
            from_=leg.from_,
            to=leg.to,
            date=ist_date(dep),
            time=ist_hhmm(dep),
        )

    def _view(self, record: dict[str, Any]) -> WatchView:
        legs = self._legs(record)
        return WatchView(
            id=record["id"],
            status=record["status"],
            lang=record["lang"],
            legs=legs,
            transferMinutes=record["transferMinutes"],
            lastVerdict=record.get("lastVerdict"),
            lastCheckedAt=record.get("lastCheckedAt"),
            nextCheckAt=record.get("nextCheckAt"),
            endsAt=_iso(trip_end(legs)),
        )

    def _alive(self, mac: str) -> list[dict[str, Any]]:
        """Watches still stored for this address (expired or stopped ones drop out)."""
        entries = self.store.get(NAMESPACE, f"a:{mac}") or []
        return [e for e in entries if self.store.get(NAMESPACE, f"w:{e['id']}") is not None]

    def _remember_alive(self, mac: str, watch_id: str, until: datetime, alive: list[dict[str, Any]]) -> None:
        entries = [*alive, {"id": watch_id, "until": _iso(until)}]
        self._save_alive(mac, entries)

    def _mark_confirmed(self, mac: str, watch_id: str, until: datetime) -> None:
        """A confirmed watch counts towards the address's live watches until the trip is over."""
        entries = [e for e in self._alive(mac) if e["id"] != watch_id]
        self._save_alive(mac, [*entries, {"id": watch_id, "until": _iso(until), "confirmed": True}])

    def _save_alive(self, mac: str, entries: list[dict[str, Any]]) -> None:
        if not entries:
            self.store.delete(NAMESPACE, f"a:{mac}")
            return
        latest = max(parse_iso(e["until"]) for e in entries)
        ttl = int((latest - self.clock()).total_seconds())
        self.store.put(NAMESPACE, f"a:{mac}", entries, max(ttl, 60))

    def _delete(self, record: dict[str, Any]) -> None:
        self.store.delete(NAMESPACE, f"w:{record['id']}")
        self.scheduler.cancel(record["id"])
        mac = record["addressMac"]
        self._save_alive(mac, [e for e in self._alive(mac) if e["id"] != record["id"]])
