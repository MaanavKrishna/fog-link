"""Download half-hourly airport reports from the Iowa Environmental Mesonet archive.

One request at a time, at least 10 s apart, each response cached in raw/iem/.
Usage: uv run python build/fetch_iem.py VIDP VILK ...   (no args = every airport in out/airports.json)
"""

from __future__ import annotations

import sys
import time

from common import RAW, fetch, read_json

WINTERS = [(2023, 2024), (2024, 2025), (2025, 2026)]
URL = ("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station={st}&data=metar"
       "&year1={y1}&month1=12&day1=10&year2={y2}&month2=2&day2=11&tz=Asia/Kolkata"
       "&format=onlycomma&latlon=no&missing=M&trace=T&direct=no&report_type=3&report_type=4")


def path_for(icao: str, y1: int) -> "Path":
    return RAW / "iem" / f"{icao}_{y1}-{y1 + 1 - 2000:02d}.csv"


def main(stations: list[str]) -> None:
    for st in stations:
        for y1, y2 in WINTERS:
            dest = path_for(st, y1)
            if dest.exists() and dest.stat().st_size > 0:
                continue
            print(f"fetch {st} {y1}-{y2}", flush=True)
            fetch(URL.format(st=st, y1=y1, y2=y2), dest)
            time.sleep(12)


if __name__ == "__main__":
    args = sys.argv[1:] or [a["icao"] for a in read_json("airports.json")]
    main(args)
