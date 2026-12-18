"""Station and train search for the leg editor. Typing must never spend the assessment allowance:

- stations: answered from our own stations.json (codes, English and Hindi names, old-code aliases). No outside call.
- trains: answered from trains already known here (every schedule or search answer RailRadar gave is remembered in
  a small index). Only an exact 5-digit number we do not know is looked up, against its own small search allowance
  (namespace "railradar-search"), apart from the assessment allowance.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from foglink.adapters.http import Budget, BudgetExhausted, SourceUnavailable, env_int
from foglink.adapters.railradar_v2 import RailRadarData
from foglink.engine.contract import Station
from foglink.store.base import Store
from foglink.v2.model import StationHit, TrainHit

MAX_HITS = 10
TRAIN_INDEX = ("train-index", "all")
TRAIN_INDEX_MAX = 3000
TRAIN_INDEX_TTL = 60 * 24 * 3600
# The search allowance: its own counters, so typing can never block an assessment. Its monthly total adds to the
# assessment's (450 + 50 = the plan's 500 calls); raise both with CDK context after a plan upgrade.
SEARCH_MONTHLY = env_int("FOGLINK_RAILRADAR_SEARCH_MONTHLY", 50)
SEARCH_DAILY = env_int("FOGLINK_RAILRADAR_SEARCH_DAILY", 15)
SEARCH_PER_CLIENT = env_int("FOGLINK_RAILRADAR_SEARCH_PER_CLIENT", 3)
TRAIN_RE = re.compile(r"^\d{5}$")


def _fold(text: str) -> str:
    """Case- and accent-free, Devanagari kept (nukta dropped so "ज़" matches "ज")."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    # Accents go from Latin letters; Devanagari vowel signs stay, only the nukta goes.
    return "".join(
        c for c in decomposed if not (unicodedata.combining(c) and (ord(c) < 0x0900 or c == "\u093c"))
    ).strip()


@dataclass(frozen=True)
class _Entry:
    code: str
    name: str
    name_hi: str | None
    folded: str
    folded_hi: str
    words: tuple[str, ...]


class StationIndex:
    """Built once per station list (about 5,500 rows, a few milliseconds)."""

    def __init__(self, stations: Mapping[str, Station], aliases: Mapping[str, str]) -> None:
        self.entries = [
            _Entry(
                s.code,
                s.name,
                s.nameHi,
                _fold(s.name),
                _fold(s.nameHi or ""),
                tuple(_fold(w) for w in re.split(r"[\s\-()/.]+", s.name) + re.split(r"\s+", s.nameHi or "") if w),
            )
            for s in stations.values()
        ]
        self.by_code = {e.code: e for e in self.entries}
        self.aliases = dict(aliases)

    def search(self, query: str, lang: str = "en") -> list[StationHit]:
        q = _fold(" ".join(query.split()))
        if not q:
            return []
        upper = query.strip().upper()
        ranked: list[tuple[int, int, str, _Entry]] = []
        target = self.aliases.get(upper)
        if target is not None and target in self.by_code:
            # An old code (ALD, MGS) finds only its current station, saying the code changed.
            e = self.by_code[target]
            note = f"{upper} अब {e.code} है" if lang == "hi" else f"{upper} is now {e.code}"
            return [StationHit(e.code, e.name, "schedule", nameHi=e.name_hi, note=note)]
        for e in self.entries:
            if e.code == upper:
                rank = 0
            elif target is not None and e.code == target:
                rank = 1  # an old code (ALD, MGS): its current station
            elif e.folded.startswith(q) or (e.folded_hi and e.folded_hi.startswith(q)):
                rank = 2
            elif e.code.startswith(upper) and len(upper) >= 2:
                rank = 3
            elif any(w.startswith(q) for w in e.words):
                rank = 4
            elif q in e.folded or (e.folded_hi and q in e.folded_hi):
                rank = 5
            else:
                continue
            # Junctions and Hindi-named stations first (no size data: names are the best signal we have), then short.
            big = 0 if ("junction" in e.folded or e.name_hi) else 1
            ranked.append((rank, big, e.name, e))
        ranked.sort(key=lambda r: (r[0], r[1], len(r[2]), r[2]))
        return [StationHit(e.code, e.name, "schedule", nameHi=e.name_hi) for *_, e in ranked[:MAX_HITS]]


def remember_trains(store: Store, rows: list[dict[str, Any]]) -> None:
    """Add trains RailRadar told us about (number, name, source, destination) to the search index."""
    index: dict[str, list[str | None]] = dict(store.get(*TRAIN_INDEX) or {})
    changed = False
    for r in rows:
        number = str(r.get("number", ""))
        if TRAIN_RE.fullmatch(number) and number not in index:
            index[number] = [str(r.get("name", "")), r.get("from"), r.get("to")]
            changed = True
    if changed:
        if len(index) > TRAIN_INDEX_MAX:
            index = dict(list(index.items())[-TRAIN_INDEX_MAX:])
        store.put(*TRAIN_INDEX, index, TRAIN_INDEX_TTL)


def search_trains(rail: RailRadarData, store: Store, query: str, client: str | None) -> list[TrainHit]:
    q = " ".join(query.split())
    if len(q) < 2:
        return []
    index: dict[str, list[Any]] = store.get(*TRAIN_INDEX) or {}
    folded = _fold(q)
    hits = [
        TrainHit(number, str(v[0]), "schedule", from_=v[1], to=v[2])
        for number, v in index.items()
        if number.startswith(q) or folded in _fold(str(v[0]))
    ]
    hits.sort(key=lambda h: (h.number != q, h.number))
    if hits or not TRAIN_RE.fullmatch(q) or not rail.configured:
        return hits[:MAX_HITS]
    # An exact number we do not know: one lookup, on the search allowance only.
    try:
        Budget(store, "railradar-search", SEARCH_MONTHLY, SEARCH_DAILY, SEARCH_PER_CLIENT).spend(1, client)
        rows = rail._http("/lookup/search/trains", {"q": q, "limit": "5"})
    except (BudgetExhausted, SourceUnavailable):
        return []
    found = [
        {
            "number": str(r.get("number", "")),
            "name": str(r.get("name", "")),
            "from": r.get("source"),
            "to": r.get("dest"),
        }
        for r in rows or []
    ]
    remember_trains(store, found)
    return [TrainHit(f["number"], f["name"], "live", from_=f["from"], to=f["to"]) for f in found][:MAX_HITS]
