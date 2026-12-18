"""Write out/stations.json: railway stations across North and East India, with the airport whose reports
stand in for fog there.

Sources (both openly licensed, credits in out/sources.json):
- OpenStreetMap (ODbL, "© OpenStreetMap contributors"): railway=station and railway=halt elements with an Indian
  Railways station code (railway:ref, else ref), their position, English name and Hindi name (name:hi). Fetched
  through a public Overpass mirror (maps.mail.ru; OSM data as of 18 Dec 2026), because overpass-api.de answered
  502 on 19 Dec 2026. Per state where the state query finished (Punjab, Haryana, Bihar, West Bengal,
  Uttarakhand, Himachal Pradesh, Assam, Uttar Pradesh, Madhya Pradesh), otherwise in 4-degree boxes over 21-37 N, 68-100 E (2-degree boxes
  where a 4-degree box timed out; raw/osm/tiles/). Boxes left out, holding no ground in the listed states:
  21-25 N 96-100 E (Myanmar), 33-37 N 88-92 E (Tibet), 31-33 N 68-70 E (Pakistan), 29-31 N 80-82 E (covered by
  the Uttarakhand query; the rest is Nepal).
- datameet/railways (CC0, last updated Aug 2016): station codes, names, states, positions, and every train stop
  in its timetable (schedules.json).

Which stations: every station with a code in Delhi, Punjab, Haryana, Chandigarh, Rajasthan, Uttar Pradesh, Bihar,
Jharkhand, West Bengal, Uttarakhand, Himachal Pradesh, Jammu and Kashmir, Madhya Pradesh or Assam that is a
stopping place: tagged railway=station or halt in OSM, or a stop of at least one train in datameet. Metro,
light rail, monorail and tram stations are left out.
- State: the OSM state query that returned it; else the state polygon it falls in (Natural Earth admin-1,
  1:10m, public domain; coarse at borders, so a station within about a kilometre of a state line can land in
  the neighbouring state); else the datameet state for its code; else the state of the nearest datameet station
  that has one, if within 25 km (marked stateApproximate); else the station is left out and counted.
- An OSM element is used only when its code is in datameet and the two positions agree within 10 km, or (code
  not in datameet, e.g. renamed since 2016 like PRYJ and DDU) it was returned by a state query or its tags name
  Indian Railways (network "IR" or "Indian Railways", or a zone code such as NR or ECR as operator).
- A datameet-only station within 0.5 km of a station taken from OSM is the same station under an older code,
  and left out, only with evidence: the OSM element's old_ref is that code, or the names match (also against
  OSM old_name / alt_name). Otherwise it is kept as its own station. The pairs go to
  out/station_code_aliases.json.
- An OSM element more than 10 km from the datameet position of its code is used (OSM position) when the names
  match, else dropped.
- Signal cabins, panels and block huts (by name) are left out: they are not passenger stops.
- Position: OSM where used, else datameet. Hindi name: OSM name:hi only (datameet has none).

Fog airport: the nearest airport in out/airports.json whose reports reach the archive at least 4 times a day on
average from 20 Nov to 18 Dec 2026 (raw/iem_recent/) and cover at least half of the IST hours 00 to 11 (fog
hours; several airports report only in the daytime). Cadence: "sparse" when fewer than 90% of those morning
hours have a report, otherwise from the median gap between reports: half-hourly (up to 35 min), hourly (up to
75 min), sparse (longer). morningCoverage is that share. fogAirportDistant is true beyond
75 km. nearestAirportIata stays the nearest airport of any kind, as before.
"""

from __future__ import annotations

import csv
import re
import json
import statistics
from collections import Counter
from datetime import datetime
from math import cos, radians

from common import OUT, RAW, read_json, write_json
from parse_schedule import km

STATES = {
    "IN-DL": "Delhi", "IN-PB": "Punjab", "IN-HR": "Haryana", "IN-CH": "Chandigarh", "IN-RJ": "Rajasthan",
    "IN-UP": "Uttar Pradesh", "IN-BR": "Bihar", "IN-JH": "Jharkhand", "IN-WB": "West Bengal",
    "IN-UK": "Uttarakhand", "IN-HP": "Himachal Pradesh", "IN-JK": "Jammu and Kashmir", "IN-MP": "Madhya Pradesh",
    "IN-AS": "Assam",
}
DATAMEET_STATE = {"Delhi NCT": "Delhi"}  # datameet spelling -> ours; others match already
TARGET = set(STATES.values())
NOT_RAIL = {"subway", "light_rail", "monorail", "tram", "funicular", "miniature"}
IR_ZONES = {"NR", "NCR", "NER", "NWR", "NFR", "ER", "ECR", "ECOR", "SER", "SECR", "WR", "WCR", "CR", "SR", "SCR",
            "SWR", "KR"}  # Indian Railways zone codes used as OSM operator
NOT_STOP = re.compile(r"\b(cabin|panel|block hut)\b", re.IGNORECASE)
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
CODE = re.compile(r"[A-Z]{1,5}")  # Indian Railways station codes
DISTANT_KM = 75
MIN_REPORTS_PER_DAY = 4
MIN_MORNING_COVERAGE = 0.5  # reports in at least half of the IST hours 00-11


def _num(e, k):
    return e.get(k, e.get("center", {}).get(k))


def osm_elements() -> list[tuple[dict, str | None]]:
    """(element, state from a state query or None)."""
    seen, out = set(), []
    for iso, name in STATES.items():
        p = RAW / "osm" / f"state_{iso}.json"
        if p.exists() and p.read_bytes()[:1] == b"{":
            for e in json.loads(p.read_text())["elements"]:
                key = (e["type"], e["id"])
                if key not in seen:
                    seen.add(key)
                    out.append((e, name))
    for p in sorted((RAW / "osm" / "tiles").glob("t*.json")):
        if p.read_bytes()[:1] != b"{":
            raise SystemExit(f"tile not downloaded: {p}")
        for e in json.loads(p.read_text())["elements"]:
            key = (e["type"], e["id"])
            if key not in seen:
                seen.add(key)
                out.append((e, None))
    return out


def datameet():
    feats = json.loads((RAW / "datameet" / "stations.json").read_text())["features"]
    st = {}
    for f in feats:
        p = f["properties"]
        g = f.get("geometry")
        state = DATAMEET_STATE.get(p.get("state") or "", p.get("state") or None)
        st[p["code"]] = {"code": p["code"], "name": p.get("name"), "state": state,
                         "lat": g["coordinates"][1] if g else None, "lon": g["coordinates"][0] if g else None}
    stops = {r["station_code"] for r in json.loads((RAW / "datameet" / "schedules.json").read_text())}
    return st, stops


def cadence() -> dict[str, dict]:
    from fetch_iem_recent import path_for
    out = {}
    for a in read_json("airports.json"):
        p = path_for(a["icao"])
        if not p.exists():
            continue
        times = set()
        with open(p, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                times.add(datetime.strptime(r["valid"], "%Y-%m-%d %H:%M"))
        ts = sorted(times)
        per_day = len(ts) / 29.0
        # share of IST hours 00-11 (the fog hours) over the 29 days with at least one report
        morning = {(t.date(), t.hour) for t in ts if t.hour <= 11}
        coverage = len(morning) / (29 * 12)
        rec = {"reportsPerDay": round(per_day, 1), "morningCoverage": round(coverage, 3)}
        if per_day < MIN_REPORTS_PER_DAY or coverage < MIN_MORNING_COVERAGE or len(ts) < 2:
            out[a["icao"]] = {"reporting": False, **rec}
            continue
        gap = statistics.median((b - a_).total_seconds() / 60 for a_, b in zip(ts, ts[1:]))
        kind = ("sparse" if coverage < 0.9 else "half-hourly" if gap <= 35 else "hourly" if gap <= 75 else "sparse")
        out[a["icao"]] = {"reporting": True, **rec, "medianGapMinutes": round(gap), "cadence": kind}
    return out


_DROP = {"jn", "junction", "halt", "road", "rd", "railway", "station", "cantt", "cantonment", "ph", "h", "jct", "mg",
         "ng", "bg", "town", "the"}


def _norm(name: str) -> str:
    toks = re.findall(r"[a-z]+", (name or "").lower())
    return "".join(t for t in toks if t not in _DROP)


def similar(a: str, b: str) -> bool:
    """Same station name, allowing spelling variants (Daliganj / Dali Ganj, Narkatiaganj / Narkatyaganj)."""
    from difflib import SequenceMatcher
    x, y = _norm(a), _norm(b)
    if not x or not y:
        return False
    return x in y or y in x or SequenceMatcher(None, x, y).ratio() >= 0.75


class States:
    """Point in state polygon (Natural Earth admin-1, 1:10m, public domain)."""

    def __init__(self):
        d = json.loads((RAW / "naturalearth" / "ne_10m_admin_1_states_provinces.geojson").read_text())
        self.polys = []  # (state, bbox, rings of one polygon)
        for f in d["features"]:
            if f["properties"].get("adm0_a3") != "IND":
                continue
            g = f["geometry"]
            polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            for rings in polys:
                xs = [x for x, _ in rings[0]]
                ys = [y for _, y in rings[0]]
                self.polys.append((f["properties"]["name"], (min(xs), min(ys), max(xs), max(ys)), rings))

    @staticmethod
    def _inside(x, y, ring):
        inside = False
        j = len(ring) - 1
        for i in range(len(ring)):
            xi, yi = ring[i]
            xj, yj = ring[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
        return inside

    def find(self, lat, lon):
        for name, (x0, y0, x1, y1), rings in self.polys:
            if x0 <= lon <= x1 and y0 <= lat <= y1 and self._inside(lon, lat, rings[0]) \
                    and not any(self._inside(lon, lat, h) for h in rings[1:]):
                return name
        return None


class Nearest:
    """Nearest point by great-circle distance, with a coarse grid to keep it quick."""

    def __init__(self, pts: list[tuple[float, float, object]]):
        self.pts = pts

    def find(self, lat, lon, within_km=None):
        best, bd = None, 1e9
        for la, lo, v in self.pts:
            if abs(la - lat) > 1.5 or abs(lo - lon) * cos(radians(lat)) > 1.5:
                continue
            d = km((lat, lon), (la, lo))
            if d < bd:
                best, bd = v, d
        if best is None or (within_km is not None and bd > within_km):
            return None, None
        return best, bd


def main() -> None:
    dm, stops = datameet()
    states = States()
    stateful = Nearest([(s["lat"], s["lon"], s["state"]) for s in dm.values() if s["lat"] and s["state"]])
    stats = Counter()
    chosen: dict[str, dict] = {}
    for e, qstate in osm_elements():
        t = e.get("tags", {})
        code = (t.get("railway:ref") or t.get("ref") or "").strip().upper()
        lat, lon = _num(e, "lat"), _num(e, "lon")
        if not CODE.fullmatch(code) or lat is None or not t.get("name"):
            stats["osm: no code, name or position"] += 1
            continue
        if NOT_STOP.search(t["name"]):
            stats["osm: signal cabin, panel or block hut (not a passenger stop)"] += 1
            continue
        if t.get("station") in NOT_RAIL or t.get("subway") == "yes" or t.get("light_rail") == "yes":
            stats["osm: metro or tram"] += 1
            continue
        d = dm.get(code)
        ir = ("indian railways" in (t.get("operator", "") + t.get("network", "")).lower()
              or t.get("network", "").upper() == "IR" or t.get("operator", "").upper() in IR_ZONES)
        if d and d["lat"] is not None and km((lat, lon), (d["lat"], d["lon"])) > 10:
            if not similar(t["name"], d["name"]):
                stats["osm: code in datameet, more than 10 km apart, different name"] += 1
                continue
            stats["osm: more than 10 km from datameet, same name: OSM position used"] += 1
        if not d and not (qstate or ir):
            stats["osm: code not in datameet, no state query, not tagged Indian Railways"] += 1
            continue
        state, how = qstate, "osm"
        if state is None:
            state, how = states.find(lat, lon), "boundary"
        if state is None and d and d["state"]:
            state, how = d["state"], "datameet"
        if state is None:
            state, _ = stateful.find(lat, lon, within_km=25)
            how = "nearest"
        if state not in TARGET:
            stats["osm: outside the listed states (or state unknown)"] += 1
            continue
        hi = t.get("name:hi")
        hi = hi if hi and DEVANAGARI.search(hi) else None  # a few name:hi tags hold Assamese script or Latin
        rec = {"code": code, "name": t.get("name:en") or t["name"], "nameHi": hi, "state": state,
               "oldRef": t.get("old_ref") or t.get("old_railway:ref"),
               "oldNames": [t[k] for k in ("old_name", "alt_name", "old_name:en") if t.get(k)],
               "stateFrom": how, "lat": lat, "lon": lon, "sources": ["osm"] + (["datameet"] if d else [])}
        if code in chosen:  # keep the element nearest the datameet position, else the first
            prev = chosen[code]
            if d and d["lat"] is not None and km((lat, lon), (d["lat"], d["lon"])) < \
                    km((prev["lat"], prev["lon"]), (d["lat"], d["lon"])):
                rec["nameHi"] = rec["nameHi"] or prev["nameHi"]
                chosen[code] = rec
            else:
                prev["nameHi"] = prev["nameHi"] or rec["nameHi"]
            stats["osm: duplicate element for a code"] += 1
            continue
        chosen[code] = rec
    stats["from osm"] = len(chosen)
    aliases: list[dict] = []
    osm_pts = Nearest([(r["lat"], r["lon"], c) for c, r in chosen.items()])
    for code, d in dm.items():
        if code in chosen:
            continue
        if not CODE.fullmatch(code):
            stats["datameet: not a station code"] += 1
            continue
        if d["lat"] is None:
            stats["datameet: no position"] += 1
            continue
        if code not in stops:
            stats["datameet: not a stop of any train in its timetable"] += 1
            continue
        if NOT_STOP.search(d["name"] or ""):
            stats["datameet: signal cabin, panel or block hut (not a passenger stop)"] += 1
            continue
        same, dist = osm_pts.find(d["lat"], d["lon"], within_km=0.5)
        if same:
            o = chosen[same]
            evidence = (code == (o["oldRef"] or "").upper() or similar(d["name"], o["name"])
                        or any(similar(d["name"], n) for n in o["oldNames"]))
            if not evidence:  # a different station; datameet's position here is likely rough
                same = None
                stats["datameet: within 0.5 km of an OSM station with another name (kept)"] += 1
        if same:  # the same station under a newer code (e.g. MGS -> DDU; OSM old_ref or a matching name)
            aliases.append({"oldCode": code, "oldName": (d["name"] or code).title(), "code": same,
                            "name": chosen[same]["name"], "distanceKm": round(dist, 2)})
            stats["datameet: same place as an OSM station with another code (renamed)"] += 1
            continue
        state, how = states.find(d["lat"], d["lon"]), "boundary"
        if not state:
            state, how = d["state"], "datameet"
        if not state:
            state, _ = stateful.find(d["lat"], d["lon"], within_km=25)
            how = "nearest"
        if state not in TARGET:
            continue
        chosen[code] = {"code": code, "name": (d["name"] or code).title(), "nameHi": None, "state": state,
                        "oldRef": None, "oldNames": [],
                        "stateFrom": how, "lat": d["lat"], "lon": d["lon"], "sources": ["datameet"]}
        stats["from datameet only"] += 1

    airports = read_json("airports.json")
    cad = cadence()
    reporting = [a for a in airports if cad.get(a["icao"], {}).get("reporting")]
    status = json.loads((OUT / "fog_model.json").read_text())["airportStatus"]
    out = []
    for code in sorted(chosen):
        s = chosen[code]
        near = min(airports, key=lambda a: km((s["lat"], s["lon"]), (a["lat"], a["lon"])))
        fa = min(reporting, key=lambda a: km((s["lat"], s["lon"]), (a["lat"], a["lon"])))
        dkm = round(km((s["lat"], s["lon"]), (fa["lat"], fa["lon"])), 1)
        c = cad[fa["icao"]]
        row = {"code": code, "name": s["name"]}
        if s["nameHi"]:
            row["nameHi"] = s["nameHi"]
        row.update({"state": s["state"], "lat": round(s["lat"], 5), "lon": round(s["lon"], 5),
                    "nearestAirportIata": near["iata"],
                    "fogAirport": {"icao": fa["icao"], "iata": fa["iata"], "distanceKm": dkm,
                                   "cadence": c["cadence"], "medianGapMinutes": c["medianGapMinutes"],
                                   "morningCoverage": c["morningCoverage"],
                                   "fogMethod": status.get(fa["icao"], {}).get("method", "no fog history")},
                    "fogAirportDistant": dkm > DISTANT_KM, "sources": s["sources"]})
        if s["stateFrom"] == "nearest":
            row["stateApproximate"] = True
        out.append(row)
    write_json("stations.json", out)
    write_json("station_code_aliases.json", {
        "what": ("2016 datameet station codes left out as the same station as a current OSM station with another "
                 "code: within 0.5 km, and the OSM element's old_ref is that code or the names match. Renames whose "
                 "names differ and that OSM does not tag (for example Allahabad to Prayagraj) are not detected."),
        "aliases": sorted((a for a in aliases if a["code"] in {r["code"] for r in out}), key=lambda a: a["oldCode"])})
    (RAW / "stations_build_log.json").write_text(json.dumps(
        {"counts": dict(stats), "cadence": cad}, indent=1, ensure_ascii=False))
    by_state = Counter(r["state"] for r in out)
    print(len(out), "stations;", dict(by_state))
    print("with Hindi name:", sum(1 for r in out if "nameHi" in r), "| distant fog airport:",
          sum(r["fogAirportDistant"] for r in out), "| state approximate:", sum("stateApproximate" in r for r in out))
    print(dict(stats))
    print("reporting airports:", {k: (v.get("cadence"), v["reportsPerDay"]) for k, v in cad.items()})


if __name__ == "__main__":
    main()
