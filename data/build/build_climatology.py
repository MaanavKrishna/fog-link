"""Write out/fog_climatology.json from the cached Iowa Environmental Mesonet reports.

Prevailing visibility is the 4-digit group after the wind group (and after an optional variable
wind-direction group); CAVOK means 9999. Hours and days are IST (the request asks for Asia/Kolkata).
Window: 10 Dec to 10 Feb of winters 2023-24, 2024-25, 2025-26 (63 days each).
"""

from __future__ import annotations

import csv
import re
import sys
from collections import defaultdict
from datetime import date, datetime

from common import read_json, write_json
from fetch_iem import WINTERS, path_for
from sources import ref

MIN_PER_HOUR = 60  # about one report per hour on a third of the 189 days

VIS = re.compile(r"\b(?:\d{3}|VRB)\d{2,3}(?:G\d{2,3})?(?:KT|MPS)(?: \d{3}V\d{3})? (\d{4}|CAVOK)\b")


def visibility(metar: str) -> int | None:
    m = VIS.search(metar)
    if not m:
        return None
    return 9999 if m.group(1) == "CAVOK" else int(m.group(1))


def in_window(d: date, y1: int) -> bool:
    return date(y1, 12, 10) <= d <= date(y1 + 1, 2, 10)


def climatology(icao: str) -> tuple[dict | None, dict]:
    hours = defaultdict(lambda: [0, 0, 0, 0])  # reports, <1000, <550, <200
    day_min: dict[date, int] = {}
    stats = {"rows": 0, "unparsed": 0, "outside": 0, "files": 0}
    for y1, _y2 in WINTERS:
        path = path_for(icao, y1)
        if not path.exists():
            continue
        stats["files"] += 1
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                stats["rows"] += 1
                t = datetime.strptime(row["valid"], "%Y-%m-%d %H:%M")
                if not in_window(t.date(), y1):
                    stats["outside"] += 1
                    continue
                v = visibility(row["metar"])
                if v is None:
                    stats["unparsed"] += 1
                    continue
                h = hours[t.hour]
                h[0] += 1
                h[1] += v < 1000
                h[2] += v < 550
                h[3] += v < 200
                day_min[t.date()] = min(v, day_min.get(t.date(), 99999))
    if stats["files"] < len(WINTERS) or not day_min:
        return None, stats
    total = sum(h[0] for h in hours.values())
    pct = lambda n, d: round(100 * n / d, 1) if d else 0.0  # noqa: E731
    per_winter = {}
    for y1, y2 in WINTERS:
        ds = [d for d in day_min if in_window(d, y1)]
        per_winter[f"{y1}-{str(y2)[2:]}"] = {
            "daysWithReports": len(ds),
            "anyBelow550": sum(day_min[d] < 550 for d in ds),
            "anyBelow200": sum(day_min[d] < 200 for d in ds),
        }
    stats["perWinter"] = per_winter
    clim = {
        "icao": icao,
        "window": "10 Dec to 10 Feb",
        "winters": [f"{y1}-{str(y2)[2:]}" for y1, y2 in WINTERS],
        "reports": total,
        "days": {
            "total": len(day_min),  # days with at least one report (an airport may open mid-window)
            "anyBelow550": sum(v < 550 for v in day_min.values()),
            "anyBelow200": sum(v < 200 for v in day_min.values()),
        },
        "byHour": [
            {"hourIST": hr, "reports": hours[hr][0], "pctBelow1000": pct(hours[hr][1], hours[hr][0]),
             "pctBelow550": pct(hours[hr][2], hours[hr][0]), "pctBelow200": pct(hours[hr][3], hours[hr][0])}
            for hr in range(24)
        ],
        "source": ref("iem"),
    }
    return clim, stats


def main(icaos: list[str]) -> None:
    out, skipped = {}, []
    for icao in icaos:
        clim, stats = climatology(icao)
        if clim is None:
            skipped.append(f"{icao} (no reports in the archive for this window)")
            continue
        # A percentage from a thin hour reads as "no fog". Every hour needs MIN_PER_HOUR reports.
        thin = [h["hourIST"] for h in clim["byHour"] if h["reports"] < MIN_PER_HOUR]
        if thin:
            skipped.append(f"{icao} ({len(thin)} hours under {MIN_PER_HOUR} reports)")
            continue
        out[icao] = clim
        print(f"{icao}: {clim['reports']} reports, unparsed {stats['unparsed']}, outside {stats['outside']}, "
              f"days<550 {stats['perWinter']}", flush=True)
    write_json("fog_climatology.json", out)
    # Machine-readable list for the app: airports with no fog history, and why.
    import json
    from common import RAW
    (RAW / "no_fog_history.json").write_text(json.dumps(
        [{"icao": s.split(" ")[0], "reason": s.split(" (", 1)[1].rstrip(")")} for s in skipped], indent=1))
    print(len(out), "airports written; skipped:", skipped)


if __name__ == "__main__":
    main(sys.argv[1:] or [a["icao"] for a in read_json("airports.json")])
