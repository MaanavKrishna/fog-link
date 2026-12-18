"""Track record: every train arrival estimate we give is logged (what we said, when), and later compared with what
happened. Actual times come only from live data RailRadar already returned for some request (an observed arrival),
so keeping score costs no extra calls. Misses are kept and shown.
"""

from __future__ import annotations

import hashlib
import statistics
from datetime import datetime, timedelta
from typing import Any

from foglink.engine.timeutil import IST, parse_iso, to_ist_iso
from foglink.store.base import Store
from foglink.v2.model import TimeRange, TrackRecord, TrackRecordEntry

NAMESPACE = "track"
INDEX = "track-index"
KEEP_DAYS = 30
TTL_SECONDS = KEEP_DAYS * 24 * 3600
MAX_PER_SUBJECT = 8  # estimates kept per train stop and run (the first, then at most one per half hour)
MIN_GAP_MINUTES = 30
MAX_SUBJECTS_PER_DAY = 400
SUMMARY_DAYS = 14


def _subject_key(number: str, code: str, scheduled: str) -> str:
    return hashlib.sha256(f"{number}:{code}:{scheduled}".encode()).hexdigest()[:24]


def log_estimate(store: Store, number: str, code: str, scheduled: str, said: TimeRange, now: datetime) -> None:
    key = _subject_key(number, code, scheduled)
    item = store.get(NAMESPACE, key) or {
        "subject": f"{number} at {code}",
        "scheduled": scheduled,
        "said": [],
        "actual": None,
    }
    said_list = item["said"]
    if said_list:
        last = parse_iso(said_list[-1]["saidAt"])
        if now - last < timedelta(minutes=MIN_GAP_MINUTES) or len(said_list) >= MAX_PER_SUBJECT:
            return
    if item.get("actual"):
        return  # already happened: no more estimates for it
    said_list.append(
        {"saidAt": to_ist_iso(now), "earliest": said.earliest, "likely": said.likely, "latest": said.latest}
    )
    store.put(NAMESPACE, key, item, TTL_SECONDS)
    day = scheduled[:10]
    index = store.get(INDEX, day) or []
    if key not in index and len(index) < MAX_SUBJECTS_PER_DAY:
        store.put(INDEX, day, [*index, key], TTL_SECONDS)


def settle(store: Store, number: str, code: str, scheduled: str, actual: datetime) -> None:
    key = _subject_key(number, code, scheduled)
    item = store.get(NAMESPACE, key)
    if item is None or item.get("actual"):
        return
    item["actual"] = to_ist_iso(actual)
    store.put(NAMESPACE, key, item, TTL_SECONDS)


def _entries(item: dict[str, Any], key: str) -> list[TrackRecordEntry]:
    out = []
    actual = item.get("actual")
    for i, s in enumerate(item.get("said") or []):
        rng = TimeRange(s["earliest"], s["likely"], s["latest"], "estimate")
        outcome = "pending"
        error = None
        if isinstance(actual, str):
            a = parse_iso(actual)
            error = round((a - parse_iso(rng.likely)).total_seconds() / 60)
            if a < parse_iso(rng.earliest):
                outcome = "early"
            elif a > parse_iso(rng.latest):
                outcome = "late"
            else:
                outcome = "within"
        out.append(
            TrackRecordEntry(
                id=f"{key}-{i}",
                kind="train-arrival",
                subject=str(item["subject"]),
                saidAt=s["saidAt"],
                said=rng,
                actual=actual if isinstance(actual, str) else None,
                outcome=outcome,  # type: ignore[arg-type]
                errorMinutes=error,
            )
        )
    return out


NOTE: dict[str, str] = {
    "en": "Train arrival ranges we gave, compared with the arrival RailRadar later observed. "
    "An estimate is a miss when the train arrived outside the range.",
    "hi": "हमारे दिए ट्रेन पहुँचने के दायरे, बाद में RailRadar पर दर्ज असल पहुँच से मिलाए गए। "
    "अगर ट्रेन दायरे के बाहर पहुँची तो अनुमान चूक माना जाता है।",
}


def summary(store: Store, now: datetime, lang: str = "en") -> TrackRecord:
    today = now.astimezone(IST).date()
    entries: list[TrackRecordEntry] = []
    for back in range(SUMMARY_DAYS):
        day = (today - timedelta(days=back)).isoformat()
        for key in store.get(INDEX, day) or []:
            item = store.get(NAMESPACE, key)
            if item is not None:
                entries.extend(_entries(item, key))
    settled = [e for e in entries if e.outcome != "pending"]
    within = [e for e in settled if e.outcome == "within"]
    misses = [e for e in settled if e.outcome in ("early", "late")]
    errors = [abs(e.errorMinutes) for e in settled if e.errorMinutes is not None]
    entries.sort(key=lambda e: e.saidAt, reverse=True)
    misses.sort(key=lambda e: e.saidAt, reverse=True)
    return TrackRecord(
        since=(today - timedelta(days=SUMMARY_DAYS - 1)).isoformat(),
        total=len(entries),
        settled=len(settled),
        within=len(within),
        misses=len(misses),
        medianErrorMinutes=statistics.median(errors) if errors else None,
        recent=entries[:20],
        recentMisses=misses[:20],
        note=NOTE.get(lang, NOTE["en"]),
    )
