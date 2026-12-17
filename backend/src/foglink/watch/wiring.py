"""Where the watch service gets its store, keys, mailer and scheduler, from the environment.

Locally (the default) everything runs on the laptop: a SQLite store under backend/.local, a file outbox instead of
email, the local scheduler (`python -m foglink.watch run-due`), and keys generated once into backend/.local. On AWS:
FOGLINK_STORE=dynamodb with FOGLINK_WATCH_TABLE, FOGLINK_MAIL_MODE=ses, FOGLINK_WATCH_SCHEDULER=eventbridge, and the
two keys from SSM (FOGLINK_SSM_PREFIX), where a missing key is an error rather than a generated one.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
from functools import lru_cache
from pathlib import Path

from foglink.data import BACKEND_DIR
from foglink.engine.timeutil import utc_now
from foglink.secrets import load_keys
from foglink.store.base import Store
from foglink.store.dynamo import DynamoStore
from foglink.store.local import SqliteStore
from foglink.watch.crypto import AddressCipher
from foglink.watch.mail import FileOutbox, Mailer, SesMailer
from foglink.watch.schedulers import CheckScheduler, EventBridgeScheduler, LocalScheduler
from foglink.watch.service import WatchService

LOCAL_DIR = BACKEND_DIR / ".local"
DEFAULT_BASE_URL = "http://localhost:5173"
WATCH_CLIENT = "watch-checks"


def watch_available() -> bool:
    """Whether emails can be sent: a file outbox on a local run, or SES with a sender on AWS."""
    mode = os.environ.get("FOGLINK_MAIL_MODE", "outbox")
    if mode == "ses":
        return bool(os.environ.get("FOGLINK_MAIL_SENDER"))
    return mode == "outbox" and os.environ.get("FOGLINK_STORE", "local") == "local"


def _store() -> Store:
    if os.environ.get("FOGLINK_STORE", "local") == "dynamodb":
        return DynamoStore(os.environ["FOGLINK_WATCH_TABLE"])
    return SqliteStore(os.environ.get("FOGLINK_WATCH_DB", str(LOCAL_DIR / "watch.db")))


def _local_keys(path: Path) -> dict[str, str]:
    """Generated once for local runs and kept beside the local database (never committed: .local is ignored)."""
    if path.exists():
        data: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
        return data
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {name: base64.b64encode(secrets.token_bytes(32)).decode() for name in ("aes", "hmac")}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # private from the first byte
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data))
    return data


def _keys() -> tuple[bytes, bytes]:
    keys = load_keys()
    aes, mac = keys.get("FOGLINK_WATCH_KEY"), keys.get("FOGLINK_WATCH_HMAC_KEY")
    if not aes or not mac:
        if os.environ.get("FOGLINK_STORE", "local") == "dynamodb":
            raise RuntimeError("watch keys are not configured")
        local = _local_keys(LOCAL_DIR / "watch-keys.json")
        aes, mac = local["aes"], local["hmac"]
    return base64.b64decode(aes), base64.b64decode(mac)


def _mailer() -> Mailer:
    if os.environ.get("FOGLINK_MAIL_MODE", "outbox") == "ses":
        return SesMailer(
            os.environ["FOGLINK_MAIL_SENDER"],
            os.environ.get("AWS_REGION", "ap-south-1"),
            configuration_set=os.environ.get("FOGLINK_MAIL_CONFIGURATION_SET") or None,
        )
    return FileOutbox(Path(os.environ.get("FOGLINK_OUTBOX_DIR", str(LOCAL_DIR / "outbox"))))


def _scheduler(store: Store) -> CheckScheduler:
    if os.environ.get("FOGLINK_WATCH_SCHEDULER", "local") == "eventbridge":
        return EventBridgeScheduler(
            os.environ["FOGLINK_WATCH_SCHEDULE_GROUP"],
            os.environ["FOGLINK_WATCH_TARGET_ARN"],
            os.environ["FOGLINK_WATCH_ROLE_ARN"],
            os.environ.get("AWS_REGION", "ap-south-1"),
        )
    return LocalScheduler(store)


@lru_cache(maxsize=1)
def default_service() -> WatchService:
    """One per process (or Lambda container)."""
    from foglink.service import services_from_env  # the trip service, built the same way the API builds it

    trips = services_from_env()
    store = _store()
    aes, mac = _keys()
    return WatchService(
        store=store,
        # All watch checks share one client allowance of the capped live sources, so watches can never use up the
        # day's RailRadar or AeroDataBox allowance that travellers using the site rely on.
        assess=lambda legs, transfer, lang: trips.assess(legs, transfer, lang, client=WATCH_CLIENT),
        mailer=_mailer(),
        scheduler=_scheduler(store),
        cipher=AddressCipher(aes),
        mac_key=mac,
        clock=utc_now,
        base_url=os.environ.get("FOGLINK_PUBLIC_BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
    )
