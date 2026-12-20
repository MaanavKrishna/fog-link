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


ACTED_ON_MINUTES = 30  # the scored estimate is the last one given at least this long before the scheduled arrival


def _acted_on(said: list[dict[str, Any]], scheduled: str) -> tuple[int, dict[str, Any]] | None:
    """One run is one check. The estimate scored is the one a traveller would have acted on: the last given at least
    ACTED_ON_MINUTES before the scheduled arrival; when none was that early, the first one given."""
    if not said:
        return None
    cutoff = parse_iso(scheduled) - timedelta(minutes=ACTED_ON_MINUTES)
    early = [(i, s) for i, s in enumerate(said) if parse_iso(s["saidAt"]) <= cutoff]
    if early:
        return max(early, key=lambda x: parse_iso(x[1]["saidAt"]))
    return min(enumerate(said), key=lambda x: parse_iso(x[1]["saidAt"]))


def _minutes(a: datetime, b: datetime) -> int:
    return round((a - b).total_seconds() / 60)


UNCHECKED_AFTER_HOURS = 24  # no observed arrival this long after the scheduled time: "could not be checked"


def _entries(item: dict[str, Any], key: str, now: datetime | None = None) -> list[TrackRecordEntry]:
    said = list(item.get("said") or [])
    scheduled = str(item.get("scheduled") or "")
    picked = _acted_on(said, scheduled) if scheduled else None
    if picked is None:
        return []
    i, s = picked
    actual = item.get("actual")
    rng = TimeRange(s["earliest"], s["likely"], s["latest"], "estimate")
    outcome = "pending"
    error = outside = late = None
    if isinstance(actual, str):
        a = parse_iso(actual)
        error = _minutes(a, parse_iso(rng.likely))
        late = _minutes(a, parse_iso(scheduled))
        if a < parse_iso(rng.earliest):
            outcome, outside = "early", _minutes(parse_iso(rng.earliest), a)
        elif a > parse_iso(rng.latest):
            outcome, outside = "late", _minutes(a, parse_iso(rng.latest))
        else:
            outcome, outside = "within", 0
    elif now is not None and now - parse_iso(scheduled) > timedelta(hours=UNCHECKED_AFTER_HOURS):
        # RailRadar's live run is gone by now and no request saw the arrival: say so rather than wait forever.
        outcome = "unchecked"
    return [
        TrackRecordEntry(
            id=f"{key}-{i}",
            kind="train-arrival",
            subject=str(item["subject"]),
            saidAt=s["saidAt"],
            said=rng,
            actual=actual if isinstance(actual, str) else None,
            outcome=outcome,  # type: ignore[arg-type]
            errorMinutes=error,
            outsideMinutes=outside,
            lateVsScheduleMinutes=late,
            estimatesGiven=len(said),
        )
    ]


NOTE: dict[str, str] = {
    "en": "Train arrival ranges we gave, compared with the arrival RailRadar later observed. One run is one check: "
    "we score the last range given at least 30 minutes before the scheduled arrival. A miss is an arrival outside "
    "the range. A run with no observed arrival 24 hours after its scheduled time could not be checked. On 20 Dec "
    "2026 the latest-arrival bound was widened using each train's recorded runs, after the first checked answer "
    "missed by 31 min.",
    "hi": "हमारे दिए ट्रेन पहुँचने के दायरे, बाद में RailRadar पर दर्ज असल पहुँच से मिलाए गए। एक यात्रा एक जाँच है: "
    "तय पहुँच से कम से कम 30 मिनट पहले दिया गया आख़िरी दायरा गिना जाता है। दायरे के बाहर पहुँचना चूक है। "
    "तय समय के 24 घंटे बाद तक असल पहुँच दर्ज न हो तो जाँच नहीं हो सकी। 20 दिसंबर 2026 को, पहले जाँचे गए "
    "उत्तर के 31 मिनट से चूकने के बाद, हर ट्रेन की दर्ज यात्राओं से पहुँच की आख़िरी सीमा बढ़ाई गई।",
}


def summary(store: Store, now: datetime, lang: str = "en") -> TrackRecord:
    today = now.astimezone(IST).date()
    entries: list[TrackRecordEntry] = []
    for back in range(SUMMARY_DAYS):
        day = (today - timedelta(days=back)).isoformat()
        for key in store.get(INDEX, day) or []:
            item = store.get(NAMESPACE, key)
            if item is not None:
                entries.extend(_entries(item, key, now))
    settled = [e for e in entries if e.outcome not in ("pending", "unchecked")]
    within = [e for e in settled if e.outcome == "within"]
    misses = [e for e in settled if e.outcome in ("early", "late")]
    errors = [abs(e.errorMinutes) for e in settled if e.errorMinutes is not None]
    outside = [e.outsideMinutes for e in misses if e.outsideMinutes is not None]
    entries.sort(key=lambda e: e.saidAt, reverse=True)
    misses.sort(key=lambda e: e.saidAt, reverse=True)
    return TrackRecord(
        since=(today - timedelta(days=SUMMARY_DAYS - 1)).isoformat(),
        total=len(entries),
        settled=len(settled),
        within=len(within),
        misses=len(misses),
        medianErrorMinutes=statistics.median(errors) if errors else None,
        medianOutsideMinutes=statistics.median(outside) if outside else None,
        recent=entries[:20],
        recentMisses=misses[:20],
        note=NOTE.get(lang, NOTE["en"]),
    )
