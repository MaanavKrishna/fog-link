"""Night watch: re-assess a watched trip through the night and alert by web push (and email to a confirmed address)
when the leave-home time moves by more than a threshold, the best move changes, or a leg is cancelled.

On AWS each watch is one AWS Step Functions execution (Check -> Wait -> Check ... -> Ended), so every run is visible
in the console; the state machine calls `check_handler`. Locally `python -m foglink.v2.nightwatch check <id>` runs
one check. Rechecks are at most every 30 minutes, and only inside the trip window (from 12 hours before the first
departure to an hour after the latest estimated arrival).

Stored per watch: the trip (codes, numbers, times; no names), a hash of the access token, the push subscription,
and, when given, the email address encrypted with the watch key. Nothing is logged but ids and counts.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import logging
import os
import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx

from foglink.adapters.http import USER_AGENT
from foglink.engine.contract import to_json
from foglink.engine.decode import from_json
from foglink.engine.timeutil import parse_iso, to_ist_iso
from foglink.store.base import Store
from foglink.v2 import webpush
from foglink.v2.model import (
    Channels,
    Journey,
    JourneyAssessment,
    NightWatchCreated,
    NightWatchView,
    TimeRange,
    WatchAlert,
)
from foglink.v2.text import t
from foglink.v2.trips import WATCH_MAX_DAYS_AHEAD

log = logging.getLogger("foglink.nightwatch")

NAMESPACE = "nightwatch"
RECHECK_SECONDS = 30 * 60  # at most every 30 minutes
WINDOW_BEFORE_HOURS = 12  # start rechecking this long before the first departure
END_AFTER_MINUTES = 60  # stop this long after the latest estimated arrival
DEFAULT_THRESHOLD = 20
MAX_ALERTS = 20
PER_CLIENT_DAILY_WATCHES = 5
MAX_WAIT_SECONDS = 3 * 24 * 3600
RETRY_SECONDS = 10 * 60
MAX_FAILURES = 6  # about an hour of failed checks in a row ends the watch, with its status set
MAX_DAYS_AHEAD = WATCH_MAX_DAYS_AHEAD  # a watch starts at most this many days before the first departure


class WatchError(Exception):
    """A request the watch refuses; the message is safe to show."""


class WatchNotFound(Exception):
    pass


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _matches(token: str, stored: str) -> bool:
    return hmac.compare_digest(_hash(token), stored)


@dataclass
class NightWatch:
    store: Store
    assess: Callable[[Journey, str], JourneyAssessment]  # (journey, watch id)
    clock: Callable[[], datetime]
    starter: Callable[[str], str | None] = lambda watch_id: None  # returns an execution id, if any
    stopper: Callable[[str], None] = lambda execution: None
    push: Callable[[dict[str, str], dict[str, str]], int] | None = None  # (subscription, message) -> status
    mail: Callable[[str, str, str], None] | None = None  # (address, subject, text)
    cipher: Any = None  # AddressCipher, when email is configured
    public_base_url: str = "http://localhost:5173"

    # ---------- create, view, stop ----------

    def create(
        self,
        journey: Journey,
        push: dict[str, Any] | None,
        email: str | None,
        threshold: int,
        share_code: str,
        client: str | None,
    ) -> NightWatchCreated:
        if push is None and email is None:
            raise WatchError("give a push subscription, an email address, or both")
        if not 10 <= threshold <= 120:
            raise WatchError("thresholdMinutes must be 10 to 120")
        first_dep = _first_departure(journey)
        if first_dep is not None and first_dep - self.clock() > timedelta(days=MAX_DAYS_AHEAD):
            raise WatchError(f"a night watch can start at most {MAX_DAYS_AHEAD} days before the trip")
        if push is not None:
            if set(push) - {"endpoint", "keys", "expirationTime"} or not isinstance(push.get("keys"), dict):
                raise WatchError("push must be a PushSubscription (endpoint, keys)")
            if not webpush.allowed_endpoint(str(push.get("endpoint", ""))):
                raise WatchError("push endpoint is not a known browser push service")
            keys = push["keys"]
            if not isinstance(keys.get("p256dh"), str) or not isinstance(keys.get("auth"), str):
                raise WatchError("push keys must have p256dh and auth")
        if email is not None and (self.cipher is None or self.mail is None):
            raise WatchError("email alerts are not available yet; night watch alerts are push only")
        if client is not None:
            day = f"{self.clock():%Y-%m-%d}"
            if self.store.incr("nightwatch-cap", f"{day}:{client}", 1, 2 * 24 * 3600) > PER_CLIENT_DAILY_WATCHES:
                raise WatchError("daily watch limit reached")
        now = self.clock()
        watch_id = secrets.token_urlsafe(9)
        a = self.assess(journey, watch_id)
        ends = _ends_at(a, now)
        token = secrets.token_urlsafe(24)
        record: dict[str, Any] = {
            "id": watch_id,
            "tokenHash": _hash(token),
            "journey": to_json(journey),
            "threshold": threshold,
            "push": {"endpoint": push["endpoint"], "p256dh": push["keys"]["p256dh"], "auth": push["keys"]["auth"]}
            if push
            else None,
            "email": None,
            "emailConfirmed": False,
            "confirmHash": None,
            "status": "active" if email is None else "pending-email",
            "lastLeave": to_json(a.leaveHome.range) if a.leaveHome else None,
            "lastMove": a.recommendedMove.kind,
            "lastCancelled": sorted(e.legId for e in a.legs if e.state == "cancelled"),
            "lastLive": _live(a),
            "failures": 0,
            "lastCheckedAt": to_ist_iso(now),
            "nextCheckAt": None,
            "endsAt": to_ist_iso(ends),
            "alerts": [],
            "execution": None,
            "shareCode": share_code,
        }
        if email is not None:
            confirm = secrets.token_urlsafe(24)
            record["email"] = self.cipher.encrypt(email, watch_id)
            record["confirmHash"] = _hash(confirm)
            link = f"{self.public_base_url}/watch/night/confirm#id={watch_id}&token={confirm}"
            assert self.mail is not None
            self.mail(email, t(journey.lang, "nw.confirm_subject"), t(journey.lang, "nw.confirm_body", link=link))
        self._save(record, ends)
        record["execution"] = self.starter(watch_id)
        self._save(record, ends)
        return NightWatchCreated(watch_id, token, record["status"], share_code, record["endsAt"])

    def _save(self, record: dict[str, Any], ends: datetime) -> None:
        ttl = max(3600, int((ends - self.clock()).total_seconds()) + 24 * 3600)
        self.store.put(NAMESPACE, record["id"], record, ttl)

    def _load(self, watch_id: str) -> dict[str, Any]:
        if not watch_id or len(watch_id) > 40:
            raise WatchNotFound()
        record = self.store.get(NAMESPACE, watch_id)
        if record is None:
            raise WatchNotFound()
        return dict(record)

    def _authorised(self, watch_id: str, token: str) -> dict[str, Any]:
        record = self._load(watch_id)
        if not token or not _matches(token, record["tokenHash"]):
            raise WatchNotFound()
        return record

    def confirm_email(self, watch_id: str, token: str) -> NightWatchView:
        record = self._load(watch_id)
        if not record.get("confirmHash") or not token or not _matches(token, record["confirmHash"]):
            raise WatchNotFound()
        record["emailConfirmed"] = True
        record["confirmHash"] = None
        if record["status"] == "pending-email":
            record["status"] = "active"
        self._save(record, parse_iso(record["endsAt"]))
        return self._view(record)

    def view(self, watch_id: str, token: str) -> NightWatchView:
        return self._view(self._authorised(watch_id, token))

    def stop(self, watch_id: str, token: str) -> None:
        record = self._authorised(watch_id, token)
        record["status"] = "stopped"
        record["email"] = None  # the address is not kept once the watch stops
        record["push"] = None
        if record.get("execution"):
            try:
                self.stopper(record["execution"])
            except Exception as e:  # the next check sees "stopped" and ends the run anyway
                log.warning("stop execution failed: %s", type(e).__name__)
        self._save(record, parse_iso(record["endsAt"]))

    def _view(self, record: dict[str, Any]) -> NightWatchView:
        last = from_json(TimeRange, record["lastLeave"]) if record.get("lastLeave") else None
        return NightWatchView(
            id=record["id"],
            status=record["status"],
            thresholdMinutes=record["threshold"],
            lastLeaveHome=last,
            lastMove=record.get("lastMove"),
            lastCheckedAt=record.get("lastCheckedAt"),
            nextCheckAt=record.get("nextCheckAt"),
            endsAt=record["endsAt"],
            alerts=[from_json(WatchAlert, x) for x in record.get("alerts", [])],
            channels=Channels(
                push=record.get("push") is not None, email=bool(record.get("email") and record.get("emailConfirmed"))
            ),
        )

    # ---------- the check (one Step Functions iteration) ----------

    def check(self, watch_id: str) -> dict[str, Any]:
        """Re-assess, alert on a change, and say how long to wait before the next check."""
        try:
            record = self._load(watch_id)
        except WatchNotFound:
            return {"watchId": watch_id, "done": True, "waitSeconds": 0}
        now = self.clock()
        ends = parse_iso(record["endsAt"])
        if record["status"] in ("stopped", "ended") or now >= ends:
            if record["status"] not in ("stopped", "ended"):
                record["status"] = "ended"
                record["email"] = None
                record["push"] = None
                self._save(record, ends)
            return {"watchId": watch_id, "done": True, "waitSeconds": 0}

        journey = from_json(Journey, record["journey"], strict=True)
        first_dep = _first_departure(journey)
        window_start = first_dep - timedelta(hours=WINDOW_BEFORE_HOURS) if first_dep else now
        if now < window_start:
            wait = min(MAX_WAIT_SECONDS, max(RECHECK_SECONDS, int((window_start - now).total_seconds())))
            record["nextCheckAt"] = to_ist_iso(now + timedelta(seconds=wait))
            self._save(record, ends)
            return {"watchId": watch_id, "done": False, "waitSeconds": wait}

        # A failure (a source down, a bug) never ends the watch silently: count it, retry, and end the watch with
        # its status set once it keeps failing.
        if int(record.get("failures") or 0) >= MAX_FAILURES:  # e.g. checks that keep timing out before they finish
            record["status"] = "ended"
            record["email"] = None
            record["push"] = None
            self._save(record, ends)
            return {"watchId": watch_id, "done": True, "waitSeconds": 0}
        record["failures"] = int(record.get("failures") or 0) + 1
        self._save(record, ends)
        try:
            a = self.assess(journey, watch_id)
        except Exception as e:
            log.warning("night watch check failed: %s", type(e).__name__)
            if record["failures"] >= MAX_FAILURES:
                record["status"] = "ended"
                record["email"] = None
                record["push"] = None
                self._save(record, ends)
                return {"watchId": watch_id, "done": True, "waitSeconds": 0}
            record["nextCheckAt"] = to_ist_iso(now + timedelta(seconds=RETRY_SECONDS))
            self._save(record, ends)
            return {"watchId": watch_id, "done": False, "waitSeconds": RETRY_SECONDS}
        record["failures"] = 0
        live_now = _live(a)
        # Losing the live read (budget, source down) is not a change in the trip: no leave or move alert then, and
        # the baseline stays as it was so the next live read is compared with the last live one.
        lost_live = bool(record.get("lastLive")) and not live_now
        alerts = self._changes(record, a, journey, lost_live)
        for alert in alerts:
            self._notify(record, alert, journey)
        record["alerts"] = (record.get("alerts", []) + [to_json(x) for x in alerts])[-MAX_ALERTS:]
        # The baseline moves only when an alert went out, so slow drift (15 min a check) still adds up to an alert.
        if any(x.reasonCode == "running-late" for x in alerts) or record.get("lastLeave") is None:
            record["lastLeave"] = to_json(a.leaveHome.range) if a.leaveHome else record.get("lastLeave")
        if alerts or record.get("lastMove") is None:
            record["lastMove"] = a.recommendedMove.kind
        record["lastCancelled"] = sorted(e.legId for e in a.legs if e.state == "cancelled")
        if not lost_live:
            record["lastLive"] = live_now
        record["lastCheckedAt"] = to_ist_iso(now)
        new_end = _ends_at(a, now)
        if new_end > ends:
            ends = new_end
            record["endsAt"] = to_ist_iso(ends)
        record["nextCheckAt"] = to_ist_iso(now + timedelta(seconds=RECHECK_SECONDS))
        self._save(record, ends)
        return {"watchId": watch_id, "done": False, "waitSeconds": RECHECK_SECONDS}

    def _changes(
        self, record: dict[str, Any], a: JourneyAssessment, journey: Journey, lost_live: bool = False
    ) -> list[WatchAlert]:
        lang = journey.lang
        now = to_ist_iso(self.clock())
        out: list[WatchAlert] = []
        cancelled = sorted(e.legId for e in a.legs if e.state == "cancelled")
        if set(cancelled) - set(record.get("lastCancelled") or []):
            out.append(WatchAlert(now, "cancelled", t(lang, "nw.cancelled", move=a.recommendedMove.text)))
        if lost_live:
            return out
        if a.leaveHome and record.get("lastLeave"):
            before = parse_iso(record["lastLeave"]["latest"])
            after = parse_iso(a.leaveHome.range.latest)
            moved = round((after - before).total_seconds() / 60)
            if abs(moved) >= record["threshold"]:
                key = "nw.leave_later" if moved > 0 else "nw.leave_earlier"
                out.append(
                    WatchAlert(
                        now, "running-late", t(lang, key, time=a.leaveHome.range.latest[11:16], minutes=abs(moved))
                    )
                )
        if a.recommendedMove.kind != record.get("lastMove") and not out:
            out.append(WatchAlert(now, a.recommendedMove.reasonCode, t(lang, "nw.move", move=a.recommendedMove.text)))
        return out

    def _notify(self, record: dict[str, Any], alert: WatchAlert, journey: Journey) -> None:
        message = {"title": t(journey.lang, "nw.title"), "body": alert.text, "watchId": record["id"]}
        if record.get("shareCode"):
            message["share"] = record["shareCode"]
        if record.get("push") and self.push is not None:
            try:
                status = self.push(record["push"], message)
                if status in (404, 410):
                    record["push"] = None  # the browser dropped the subscription
                elif not 200 <= status < 300:
                    record["pushFailures"] = int(record.get("pushFailures") or 0) + 1
                    log.warning("push answered %s", status)
                    if record["pushFailures"] >= MAX_FAILURES:
                        record["push"] = None  # a push service that keeps refusing is given up, not retried forever
            except Exception as e:
                log.warning("push failed: %s", type(e).__name__)
        if record.get("email") and record.get("emailConfirmed") and self.mail is not None and self.cipher is not None:
            try:
                address = self.cipher.decrypt(record["email"], record["id"])
                self.mail(address, message["title"], alert.text)
            except Exception as e:
                log.warning("email failed: %s", type(e).__name__)


def _live(a: JourneyAssessment) -> bool:
    """Whether a train's estimate rests on a live delay from the live feed."""
    return any(i.kind == "live-delay" and i.label == "live" for leg in a.legs for i in leg.inputs)


def _first_departure(journey: Journey) -> datetime | None:
    for leg in journey.legs:
        value = getattr(leg, "scheduledDep", None)
        if value:
            return parse_iso(value)
        date_value = getattr(leg, "date", None)
        if date_value:
            return parse_iso(f"{date_value}T00:00:00+05:30")
    return None


def _ends_at(a: JourneyAssessment, now: datetime) -> datetime:
    arrivals = [parse_iso(e.arrive.latest) for e in a.legs if e.arrive]
    if not arrivals:
        return now + timedelta(hours=24)
    return max(arrivals) + timedelta(minutes=END_AFTER_MINUTES)


# ---------- wiring ----------


def step_functions_starter(arn: str) -> tuple[Callable[[str], str | None], Callable[[str], None]]:
    client = importlib.import_module("boto3").client("stepfunctions")

    def start(watch_id: str) -> str | None:
        response = client.start_execution(
            stateMachineArn=arn, name=f"watch-{watch_id}"[:80], input=json.dumps({"watchId": watch_id})
        )
        return str(response["executionArn"])

    def stop(execution: str) -> None:
        client.stop_execution(executionArn=execution, cause="stopped by the traveller")

    return start, stop


def push_sender(private_key: str | None, subject: str) -> Callable[[dict[str, str], dict[str, str]], int] | None:
    if not private_key:
        return None
    vapid = webpush.Vapid.from_raw(private_key, subject)
    client = httpx.Client(timeout=10, headers={"User-Agent": USER_AGENT})

    def send(sub: dict[str, str], message: dict[str, str]) -> int:
        return webpush.send(client, vapid, sub["endpoint"], sub["p256dh"], sub["auth"], message)

    return send


def vapid_public_key() -> str | None:
    from foglink.secrets import load_keys

    key = load_keys().get("FOGLINK_VAPID_PRIVATE_KEY")
    if not key:
        return None
    return webpush.Vapid.from_raw(key, "mailto:unused@example.invalid").public_key


def from_env() -> NightWatch:
    """Built the same way the API builds its services."""
    from foglink.api.v2 import deps_for
    from foglink.secrets import load_keys
    from foglink.service import services_from_env
    from foglink.v2.assess import assess

    services = services_from_env()
    keys = load_keys()
    starter: Callable[[str], str | None] = lambda watch_id: None  # noqa: E731
    stopper: Callable[[str], None] = lambda execution: None  # noqa: E731
    arn = os.environ.get("FOGLINK_NIGHTWATCH_ARN")
    if arn:
        starter, stopper = step_functions_starter(arn)
    # Email alerts stay off until the check function has mail settings and an SES grant (infra); the API refuses an
    # address rather than confirming one it could never write to.
    mail = cipher = None
    return NightWatch(
        store=services.store,
        assess=lambda j, watch_id: assess(j, deps_for(services, f"nightwatch:{watch_id}")),
        clock=services.clock,
        starter=starter,
        stopper=stopper,
        push=push_sender(
            keys.get("FOGLINK_VAPID_PRIVATE_KEY"),
            os.environ.get("FOGLINK_VAPID_SUBJECT", "mailto:alerts@example.invalid"),
        ),
        mail=mail,
        cipher=cipher,
        public_base_url=os.environ.get("FOGLINK_PUBLIC_BASE_URL", "http://localhost:5173"),
    )


_WATCH: NightWatch | None = None


def check_handler(event: Any, context: Any) -> dict[str, Any]:
    """Step Functions task: { watchId } -> { watchId, done, waitSeconds }."""
    global _WATCH
    if _WATCH is None:
        _WATCH = from_env()
    watch_id = str((event or {}).get("watchId", ""))
    result = _WATCH.check(watch_id)
    log.info(json.dumps({"job": "night-watch", "done": result["done"], "wait": result["waitSeconds"]}))
    return result


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "check":
        sys.exit("usage: python -m foglink.v2.nightwatch check <watchId>")
    print(json.dumps(from_env().check(sys.argv[2])))
