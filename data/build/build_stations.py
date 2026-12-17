"""Write out/stations.json: major North India railway stations from OpenStreetMap (ODbL).

Credit: "© OpenStreetMap contributors". Coordinates come from the OSM station node whose
railway:ref (or ref) equals the Indian Railways station code. A station with no such node is
left out rather than guessed. nearestAirportIata is the closest airport in out/airports.json.
"""

from __future__ import annotations

import json

from common import RAW, fetch, read_json, write_json
from parse_schedule import km

CODES = [
    "NDLS", "DLI", "NZM", "ANVT", "DEE", "GZB", "LKO", "LJN", "CNB", "PRYJ", "BSB", "DDU", "PNBE",
    "GAYA", "JP", "ASR", "CDG", "UMB", "LDH", "JAT", "SVDK", "JUC", "PTK", "AGC", "MTJ", "GWL",
    "VGLJ", "BE", "MB", "DDN", "HW", "GKP", "AY", "KOTA", "AII", "JU", "ALJN", "DBG", "MFP", "BJU",
    "SML",
]
OVERPASS = "https://overpass-api.de/api/interpreter"


def query() -> str:
    alt = "|".join(CODES)
    return ("[out:json][timeout:120];area[\"ISO3166-1\"=\"IN\"]->.in;("
            f"nwr[\"railway\"=\"station\"][\"railway:ref\"~\"^({alt})$\"](area.in);"
            f"nwr[\"railway\"=\"station\"][\"ref\"~\"^({alt})$\"](area.in););out center tags;")


def main() -> None:
    path = fetch(OVERPASS, RAW / "osm" / "stations_overpass_v2.json", method="POST",
                 data={"data": query()})
    elements = json.loads(path.read_text(encoding="utf-8"))["elements"]
    found: dict[str, dict] = {}
    for e in elements:
        tags = e.get("tags", {})
        code = tags.get("railway:ref") or tags.get("ref")
        lat = e.get("lat", e.get("center", {}).get("lat"))
        lon = e.get("lon", e.get("center", {}).get("lon"))
        if code not in CODES or lat is None or not tags.get("name"):
            continue
        if code in found:
            # a second node with the same code must sit at the same station (within 1 km)
            if km((found[code]["lat"], found[code]["lon"]), (lat, lon)) > 1:
                found[code]["conflict"] = True
            continue
        found[code] = {"code": code, "name": tags.get("name:en") or tags["name"], "lat": lat, "lon": lon}
    # Truly the nearest airport. It may have no fog history (e.g. Chandigarh); callers check
    # fog_climatology.json and fall back themselves rather than this file pretending.
    airports = read_json("airports.json")
    out, missing = [], []
    for code in CODES:
        st = found.get(code)
        if st is None or st.get("conflict"):
            missing.append(code)
            continue
        near = min(airports, key=lambda a: km((st["lat"], st["lon"]), (a["lat"], a["lon"])))
        out.append({"code": code, "name": st["name"], "lat": round(st["lat"], 5),
                    "lon": round(st["lon"], 5), "nearestAirportIata": near["iata"]})
    write_json("stations.json", out)
    print(len(out), "stations; left out:", missing)
    for s in out:
        print(f"  {s['code']:5} {s['name'][:34]:34} {s['lat']:9.4f} {s['lon']:9.4f} -> {s['nearestAirportIata']}")


if __name__ == "__main__":
    main()
