"""Download OSM railway stations and halts for North and East India, plus the datameet and Natural Earth files
that build_stations.py reads. Everything is cached in raw/; a cached file is never fetched again.

overpass-api.de answered 502 on 19 Dec 2026, so queries go to the public mirror maps.mail.ru (same OSM data).
Large state queries time out there, so: one query per state (kept where it finished), then 4-degree boxes over
21-37 N, 68-100 E, and 2-degree boxes where a 4-degree box timed out. One request at a time, 15 s apart.
Boxes with no ground in the listed states are skipped (see build_stations.py).
"""

from __future__ import annotations

import time

from common import RAW, USER_AGENT, fetch

MIRROR = "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
STATES = ["IN-DL", "IN-PB", "IN-HR", "IN-CH", "IN-RJ", "IN-UP", "IN-BR", "IN-JH", "IN-WB", "IN-UK", "IN-HP",
          "IN-JK", "IN-MP", "IN-AS"]
SKIP4 = {(21, 96), (33, 88)}  # Myanmar, Tibet
SKIP2 = {(31, 68), (29, 80)}  # Pakistan; Uttarakhand query plus Nepal
SEL = 'nwr["railway"~"^(station|halt)$"]'
DATAMEET = "https://raw.githubusercontent.com/datameet/railways/master/{}.json"
NATURAL_EARTH = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
                 "ne_10m_admin_1_states_provinces.geojson")


def _ok(p) -> bool:
    return p.exists() and p.read_bytes()[:1] == b"{"


def overpass(query: str, dest, tries: int = 4) -> bool:
    import requests

    for _ in range(tries):
        if _ok(dest):
            return True
        try:
            r = requests.post(MIRROR, data={"data": query}, headers={"User-Agent": USER_AGENT}, timeout=320)
            if r.status_code == 200 and r.content[:1] == b"{":
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(r.content)
        except requests.RequestException:
            pass
        time.sleep(15)
    return _ok(dest)


def box(la, lo, size):
    return f"[out:json][timeout:300];{SEL}({la},{lo},{la + size},{lo + size});out center tags;"


def main() -> None:
    for name in ("stations", "schedules"):
        fetch(DATAMEET.format(name), RAW / "datameet" / f"{name}.json")
    fetch(NATURAL_EARTH, RAW / "naturalearth" / "ne_10m_admin_1_states_provinces.geojson")
    first_run = not (RAW / "osm" / "tiles").exists()
    for iso in STATES if first_run else []:  # a state that times out is simply covered by the boxes below
        q = f'[out:json][timeout:300];area["ISO3166-2"="{iso}"]["admin_level"="4"]->.a;{SEL}(area.a);out center tags;'
        overpass(q, RAW / "osm" / f"state_{iso}.json", tries=1)
    for la in (21, 25, 29, 33):
        for lo in range(68, 100, 4):
            subs = [(a, b) for a in (la, la + 2) for b in (lo, lo + 2) if (a, b) not in SKIP2]
            if (la, lo) in SKIP4 or all(_ok(RAW / "osm" / "tiles" / f"t2_{a}_{b}.json") for a, b in subs):
                continue
            if overpass(box(la, lo, 4), RAW / "osm" / "tiles" / f"t_{la}_{lo}.json", tries=3):
                continue
            for sla in (la, la + 2):
                for slo in (lo, lo + 2):
                    if (sla, slo) not in SKIP2 and not overpass(box(sla, slo, 2),
                                                                RAW / "osm" / "tiles" / f"t2_{sla}_{slo}.json", 6):
                        raise SystemExit(f"box {sla},{slo} did not download; rerun later")


if __name__ == "__main__":
    main()
