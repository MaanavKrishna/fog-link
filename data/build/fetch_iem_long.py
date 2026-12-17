"""Download 1 Nov to 28/29 Feb reports for winters 2015-16 to 2025-26 (fog model training data).

Same archive and etiquette as fetch_iem.py: one request at a time, 12 s apart, every response cached in
raw/iem_long/. Order: the seven North India/Kolkata airports first, then every other airport in
out/fog_climatology.json.
"""

from __future__ import annotations

import sys
import time

from common import RAW, fetch, read_json

FIRST = ["VIDP", "VILK", "VIAR", "VIJP", "VEBN", "VEPT", "VECC"]
WINTERS = list(range(2015, 2026))  # y1 of each winter, 2015-16 .. 2025-26
URL = ("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station={st}&data=metar"
       "&year1={y1}&month1=11&day1=1&year2={y2}&month2=3&day2=1&tz=Asia/Kolkata"
       "&format=onlycomma&latlon=no&missing=M&trace=T&direct=no&report_type=3&report_type=4")


def path_for(icao: str, y1: int):
    return RAW / "iem_long" / f"{icao}_{y1}-{y1 + 1 - 2000:02d}.csv"


def stations() -> list[str]:
    rest = sorted(set(read_json("fog_climatology.json")) - set(FIRST))
    return FIRST + rest


def main(sts: list[str]) -> None:
    for st in sts:
        for y1 in WINTERS:
            dest = path_for(st, y1)
            if dest.exists() and dest.stat().st_size > 0:
                continue
            print(f"fetch {st} {y1}-{y1 + 1}", flush=True)
            fetch(URL.format(st=st, y1=y1, y2=y1 + 1), dest)
            time.sleep(12)


if __name__ == "__main__":
    main(sys.argv[1:] or stations())
