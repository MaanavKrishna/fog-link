"""Parse the DGCA "Approved Winter Schedule 2026 (Domestic)" per-airline PDFs.

Each PDF is an airport movement report: rows are grouped under a station (city) heading and each
row is either an arrival ("Arrival From", "Arrival Time") or a departure ("Departure To",
"Departure Time"). A flight therefore appears twice, once at each end. This module pairs the
departure row at the origin with the arrival row at the destination.
"""

from __future__ import annotations

import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from common import RAW, fetch

BASE = ("https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/airOperation/"
        "certification/scheduled/domestic/")
FILES = {
    # file name on the DGCA bucket: (IATA code, display name)
    "INTERGLOBE%20AVIATION%20LTD_2027.pdf": ("6E", "IndiGo"),
    "AirIndiaLtd_SS_2027.pdf": ("AI", "Air India"),
    "AirIndiaExpressLimited_SS_2027.pdf": ("IX", "Air India Express"),
    "AkasaAir_2027.pdf": ("QP", "Akasa Air"),
    "AllianceAir_SS_2027.pdf": ("9I", "Alliance Air"),
    "StarAir_2027.pdf": ("S5", "Star Air"),
    "SpiceJet_SS_2027.pdf": ("SG", "SpiceJet"),
}

ROW = re.compile(
    r"^\s*(?P<sl>\d+)\s+(?P<pfx>[A-Z0-9]{2})\s?(?P<num>\d{1,4}[A-Z]?)\s+(?P<op>[A-Z]{3})"
    r"(?P<ac>.*?)\s+(?P<freq>[1-7]{1,7})\s+(?P<code>[A-Z]{3})\s+(?P<time>\d\d:\d\d)\s+"
    r"(?P<d1>\d\d/\d\d/\d{4})\s+(?P<d2>\d\d/\d\d/\d{4})\s*$"
)
BOILER = ("Director General", "Aurbindo", "Tel No", "Airport Movement", "Published Date",
          "Approved Winter", "Departure", "Sl. No", "Time", "From", "Page")
HEADING = re.compile(r"^\s{20,}([A-Za-z][A-Za-z .()'&/-]+?)\s*$")


@dataclass
class Movement:
    airline: str
    station: str  # heading text, e.g. "Agartala"
    flight: str  # "6E 994"
    kind: str  # "arr" | "dep"
    other: str  # IATA of the other end
    time: str
    days: list[int]
    eff_from: date
    eff_to: date
    aircraft: str
    line: str = field(repr=False, default="")


def pdf_text(fname: str) -> str:
    pdf = fetch(BASE + fname, RAW / "dgca_sched" / fname.replace("%20", "_"))
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True,
                          capture_output=True, text=True).stdout


def parse_file(fname: str, airline: str) -> tuple[list[Movement], list[str]]:
    lines = pdf_text(fname).splitlines()
    out: list[Movement] = []
    rejects: list[str] = []
    station = None
    for i, line in enumerate(lines):
        m = ROW.match(line)
        if m:
            if station is None:
                rejects.append(line)
                continue
            gap_before = m.start("code") - m.end("freq")
            gap_after = m.start("d1") - m.end("time")
            kind = "dep" if gap_before > gap_after else "arr"
            ac = m.group("ac").strip()
            if not ac:  # Akasa splits "B737-8MAX" over the lines above and below the row
                above = lines[i - 1].strip() if i else ""
                below = lines[i + 1].strip() if i + 1 < len(lines) else ""
                if above and below and not ROW.match(lines[i - 1]) and len(above + below) < 16:
                    ac = above + below
            ac = re.sub(r"\s+", " ", ac)
            pfx = m.group("pfx")
            if pfx != airline:
                rejects.append(line)
                continue
            out.append(Movement(
                airline=airline, station=station, flight=f"{pfx} {m.group('num')}", kind=kind,
                other=m.group("code"), time=m.group("time"),
                days=sorted({int(c) for c in m.group("freq")}),
                eff_from=datetime.strptime(m.group("d1"), "%d/%m/%Y").date(),
                eff_to=datetime.strptime(m.group("d2"), "%d/%m/%Y").date(),
                aircraft=ac, line=line.strip()))
            continue
        h = HEADING.match(line)
        if h and not any(b in line for b in BOILER):
            station = h.group(1).strip()
        elif re.match(r"^\s*\d+\s+[A-Z0-9]{2}\s?\d", line):
            rejects.append(line)  # looked like a row but did not parse
    return out, rejects


def infer_station_codes(moves: list[Movement]) -> dict[str, str]:
    """Each heading's IATA code, by votes: a departure from heading H on flight F to D is matched
    by an arrival row at D on flight F whose "Arrival From" is H's code."""
    by_station_iata: dict[str, Counter] = defaultdict(Counter)
    arr_index = defaultdict(list)  # (flight, other) -> arrival rows
    for mv in moves:
        if mv.kind == "arr":
            arr_index[mv.flight].append(mv)
    deps_by_flight = defaultdict(list)
    for mv in moves:
        if mv.kind == "dep":
            deps_by_flight[mv.flight].append(mv)
    # A departure row at heading H says "to D"; the arrival rows of that flight at the heading
    # whose departures go elsewhere... simpler: arrivals of flight F "from X" at heading K, and
    # departures of flight F at heading H "to K-code". Vote X for H when a dep at H names the code
    # that arrivals at K are listed under. We do it in two passes.
    for flight, deps in deps_by_flight.items():
        arrs = arr_index.get(flight, [])
        for d in deps:
            for a in arrs:
                if a.station != d.station and overlaps(a, d):
                    # candidate: heading a.station has code d.other, heading d.station has code a.other
                    by_station_iata[a.station][d.other] += 1
                    by_station_iata[d.station][a.other] += 1
    # Multi-stop flights add noise votes. Assign greedily, strongest first, one code per heading.
    triples = sorted(((n, st, code) for st, c in by_station_iata.items() for code, n in c.items()),
                     reverse=True)
    codes: dict[str, str] = {}
    taken: set[str] = set()
    for _n, st, code in triples:
        if st not in codes and code not in taken:
            codes[st] = code
            taken.add(code)
    return codes


def overlaps(a: Movement, b: Movement) -> bool:
    return a.eff_from <= b.eff_to + _slack and b.eff_from <= a.eff_to + _slack


from datetime import timedelta  # noqa: E402

_slack = timedelta(days=1)


def _coords() -> dict[str, tuple[float, float]]:
    import csv
    path = fetch("https://davidmegginson.github.io/ourairports-data/airports.csv",
                 RAW / "ourairports" / "airports.csv")
    out = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["iso_country"] == "IN" and row["iata_code"]:
                out[row["iata_code"]] = (float(row["latitude_deg"]), float(row["longitude_deg"]))
    return out


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    from math import asin, cos, radians, sin, sqrt
    la1, lo1, la2, lo2 = map(radians, (*a, *b))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def plausible(origin: str, dest: str, minutes: int, coords: dict) -> bool:
    """Block time must fit the distance: faster than a jet at 850 km/h plus 10 min is impossible,
    slower than a turboprop at 350 km/h plus 75 min means the rows were mis-paired."""
    if origin not in coords or dest not in coords:
        return 15 <= minutes <= 8 * 60
    d = km(coords[origin], coords[dest])
    return d / 850 * 60 + 10 <= minutes <= d / 350 * 60 + 75


def to_min(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def parse_all() -> dict:
    """Return {"flights": [...], "station_codes": {...}, "stats": {...}} for every airline."""
    all_moves: list[Movement] = []
    rejects: dict[str, list[str]] = {}
    for fname, (iata, _name) in FILES.items():
        mv, rj = parse_file(fname, iata)
        all_moves += mv
        rejects[iata] = rj
    codes = infer_station_codes(all_moves)

    arrivals = defaultdict(list)  # (flight, station_code, from_code) -> rows
    arrivals_from = defaultdict(list)  # (flight, from_code) -> rows, any station
    for mv in all_moves:
        if mv.kind == "arr" and mv.station in codes:
            arrivals[(mv.flight, codes[mv.station], mv.other)].append(mv)
            arrivals_from[(mv.flight, mv.other)].append(mv)

    coords = _coords()
    implausible = []
    flights = []
    unmatched = []
    res_via = []
    split_days = []
    for d in all_moves:
        if d.kind != "dep" or d.station not in codes:
            continue
        origin = codes[d.station]
        cands = [a for a in arrivals.get((d.flight, d.other, origin), []) if overlaps(a, d)]
        via = False
        if not cands:
            # Some rows name the final stop of a multi-stop flight as "Departure To". The leg
            # actually lands at the station that lists an arrival of this flight from the origin.
            cands = [a for a in arrivals_from.get((d.flight, origin), [])
                     if overlaps(a, d) and codes[a.station] != origin]
            via = True
        good = []  # (rank key, arrival row, departure weekdays this row covers)
        for a in cands:
            dur = (to_min(a.time) - to_min(d.time)) % 1440
            if not plausible(origin, codes[a.station], dur, coords):
                implausible.append((d.line, a.line))
                continue
            ov = (min(a.eff_to, d.eff_to) - max(a.eff_from, d.eff_from)).days
            # arrival days are the departure days, shifted by one when the flight crosses midnight
            shift = 1 if to_min(a.time) < to_min(d.time) else 0
            exp_days = sorted(((x - 1 + shift) % 7) + 1 for x in d.days)
            covers = [x for x in d.days if ((x - 1 + shift) % 7) + 1 in a.days]
            if not covers:
                continue  # the arrival row runs on other weekdays: its time belongs to another flight
            good.append(((a.days == exp_days, a.aircraft == d.aircraft, ov, -dur), a, covers))
        if not good:
            unmatched.append(d)
            continue
        good.sort(key=lambda g: g[0], reverse=True)
        best = good[0][1]
        dest = codes[best.station]
        # The arrival time can differ by weekday (e.g. IX 2214 lands 00:30 on Tuesdays, 00:35 other
        # days). Give each departure weekday the time of the best-ranked arrival row covering it.
        time_for_day = {}
        for _key, a, covers in good:
            if codes[a.station] != dest:
                continue
            for x in covers:
                time_for_day.setdefault(x, a.time)
        by_time = defaultdict(list)
        for x in d.days:
            by_time[time_for_day.get(x, best.time)].append(x)
        name = {v[0]: v[1] for v in FILES.values()}[d.airline]
        if via:
            res_via.append((d.flight, origin, d.other, dest))
        if len(by_time) > 1:
            split_days.append((d.flight, origin, dest, dict(by_time)))
        for arr_time, days in by_time.items():
            flights.append({
                "flightNo": d.flight, "airline": d.airline, "airlineName": name,
                "origin": origin, "destination": dest, "depIST": d.time, "arrIST": arr_time,
                "days": sorted(days), "effectiveFrom": d.eff_from.isoformat(),
                "effectiveTo": d.eff_to.isoformat(),
                **({"aircraft": d.aircraft} if d.aircraft else {}),
            })
    # de-duplicate identical rows
    seen = set()
    uniq = []
    for f in flights:
        k = tuple((k, tuple(v) if isinstance(v, list) else v) for k, v in sorted(f.items()))
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    # DGCA often prints a one-date row and a season row for the same flight. Drop a row whose
    # dates and weekdays are wholly inside another row with the same flight, route and times.
    groups = defaultdict(list)
    for f in uniq:
        groups[(f["flightNo"], f["origin"], f["destination"], f["depIST"], f["arrIST"])].append(f)
    covered = 0
    final = []
    for rows in groups.values():
        for i, f in enumerate(rows):
            if any(j != i and g["effectiveFrom"] <= f["effectiveFrom"] and f["effectiveTo"] <= g["effectiveTo"]
                   and set(f["days"]) <= set(g["days"])
                   and (g["effectiveFrom"], g["effectiveTo"], g["days"]) != (f["effectiveFrom"], f["effectiveTo"], f["days"])
                   for j, g in enumerate(rows)):
                covered += 1
                continue
            final.append(f)
    uniq = final
    return {
        "covered_removed": covered,
        "flights": uniq,
        "moves": all_moves,
        "station_codes": codes,
        "rejects": rejects,
        "unmatched": unmatched,
        "dupes_removed": len(flights) - len(uniq),
        "via": res_via,
        "implausible": implausible,
        "split_days": split_days,
    }


if __name__ == "__main__":
    res = parse_all()
    mv = res["moves"]
    print("movements per airline:", Counter(m.airline for m in mv))
    print("rejected lines per airline:", {k: len(v) for k, v in res["rejects"].items()})
    for k, v in res["rejects"].items():
        for line in v[:3]:
            print("  reject", k, line.strip()[:120])
    print("headings without code:", sorted({m.station for m in mv} - set(res["station_codes"])))
    print("flights:", len(res["flights"]), "dupes removed:", res["dupes_removed"],
          "rows inside a longer row removed:", res["covered_removed"],
          "unmatched deps:", len(res["unmatched"]))
    print("legs re-pointed to the real next stop:", len(res["via"]), res["via"][:4])
    print("pairings rejected as implausible for the distance:", len(res["implausible"]))
    for dl, al in res["implausible"][:6]:
        print("  dep:", dl[:100], "\n  arr:", al[:100])
    print("departure rows split by arrival time per weekday:", len(res["split_days"]), res["split_days"][:3])
    print("flights per airline:", Counter(f["airline"] for f in res["flights"]))
    for d in res["unmatched"][:8]:
        print("  unmatched", d.airline, d.station, d.line[:110])
