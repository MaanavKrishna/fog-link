"""Download 20 Nov to 18 Dec 2026 (end exclusive 19 Dec, IST) for every airport in out/airports.json.

Used for the forward test of the fog model (December 2026 mornings the model has never seen, with the 168 h of
history each 18:00 forecast needs) and for measuring how often each airport reports. Same archive and
etiquette as fetch_iem.py: one request at a time, 12 s apart, every response cached in raw/iem_recent/.
"""

from __future__ import annotations

import sys
import time

from common import RAW, fetch, read_json

FIRST = ["VIDP", "VILK", "VIAR", "VIJP", "VEPT", "VEGY", "VEBN", "VECC"]
URL = ("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station={st}&data=metar"
       "&year1=2026&month1=11&day1=20&year2=2026&month2=12&day2=19&tz=Asia/Kolkata"
       "&format=onlycomma&latlon=no&missing=M&trace=T&direct=no&report_type=3&report_type=4")


def path_for(icao: str):
    return RAW / "iem_recent" / f"{icao}_2026-11-20_2026-12-18.csv"


def stations() -> list[str]:
    rest = sorted({a["icao"] for a in read_json("airports.json") if a.get("icao")} - set(FIRST))
    return FIRST + rest


def main(sts: list[str]) -> None:
    for st in sts:
        dest = path_for(st)
        if dest.exists() and dest.stat().st_size > 0:
            continue
        print(f"fetch {st}", flush=True)
        fetch(URL.format(st=st), dest)
        time.sleep(12)


if __name__ == "__main__":
    main(sys.argv[1:] or stations())
