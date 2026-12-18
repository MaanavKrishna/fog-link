"""Write out/airports.json: core airports, every airport with a scheduled flight from Delhi, and a few
airports with no Delhi flight that report weather at night near North Indian rail routes (REPORTING_ONLY).

Coordinates from OurAirports (public domain). CAT III status only from the official statement
(PIB, Ministry of Civil Aviation, 8 Feb 2024): Delhi, Lucknow, Jaipur, Amritsar, Bengaluru, Kolkata.
"""

from __future__ import annotations

import csv

from common import RAW, fetch, write_json
from parse_schedule import parse_all
from sources import ref

CORE = ["DEL", "LKO", "JAI", "ATQ", "IXC", "VNS", "PAT", "CCU", "GAU", "SXR", "BLR", "BOM", "HYD", "MAA"]
# No Delhi flight in the schedule, but reports reach the archive at night: checked 20 Nov to 18 Dec 2026
# (raw/iem_recent/) by the same rule build_stations.py uses for a fog airport (at least 4 reports a day and in
# at least half of the IST hours 00-11). Agra VIAG 0.81 of those hours, Jamshedpur VEJS 0.58, Lilabari VELR 0.58.
# Safdarjung (VIDD) also passes but has no IATA code and Delhi VIDP is 12 km away.
REPORTING_ONLY = ["AGR", "IXW", "IXI"]
CAT3 = {"DEL", "LKO", "JAI", "ATQ", "BLR", "CCU"}
# OurAirports rows that lack the IATA code used in the DGCA schedule, matched by name and ICAO.
BY_IDENT = {
    "NNS": "VIDF",  # Pithoragarh Airport (ICAO VIPG)
    "PXN": "VEPU",  # Purnea Airport; Wikidata Q7261339 (IATA PXN) gives the same point within 50 m
}
CITY_FIX = {"Bhubneshwar": "Bhubaneswar", "Hubali": "Hubballi", "Deogarh": "Deoghar",
            "Passighat": "Pasighat", "GOA MOPA": "Goa (Mopa)", "Bangalore": "Bengaluru",
            "Mangalore": "Mangaluru", "Trivandrum": "Thiruvananthapuram", "Vizag": "Visakhapatnam",
            "Belgaum": "Belagavi", "Trichy": "Tiruchirappalli", "Cuddapah": "Kadapa"}


def load_ourairports() -> tuple[dict, dict]:
    path = fetch("https://davidmegginson.github.io/ourairports-data/airports.csv",
                 RAW / "ourairports" / "airports.csv")
    by_iata, by_ident = {}, {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["iso_country"] != "IN":
                continue
            by_ident[row["ident"]] = row
            if row["iata_code"]:
                by_iata[row["iata_code"]] = row
    return by_iata, by_ident


def build() -> tuple[list[dict], list[str]]:
    sched = parse_all()
    heading_for = {code: st for st, code in sched["station_codes"].items()}
    from_del = sorted({f["destination"] for f in sched["flights"] if f["origin"] == "DEL"})
    wanted = CORE + [c for c in from_del if c not in CORE]
    wanted += [c for c in REPORTING_ONLY if c not in wanted]
    by_iata, by_ident = load_ourairports()
    # cache the CAT III statement so the manifest can hash it
    fetch("https://www.pib.gov.in/PressReleasePage.aspx?PRID=2004056", RAW / "cat3" / "pib_2004056.html")
    airports, missing = [], []
    for iata in wanted:
        row = by_iata.get(iata) or by_ident.get(BY_IDENT.get(iata, ""))
        if row is None:
            missing.append(iata)
            continue
        icao = row["icao_code"] or row["gps_code"] or row["ident"]
        if iata == "NNS":
            icao = "VIPG"
        heading = heading_for.get(iata)
        city = CITY_FIX.get(heading, heading) if heading else row["municipality"]
        cat3 = iata in CAT3
        note = ("Runway certified for CAT III (low visibility) operations, per the Ministry of Civil "
                "Aviation statement of 8 Feb 2024." if cat3 else
                "Not on the official CAT III list (Ministry of Civil Aviation, 8 Feb 2024); "
                "exact landing category not confirmed.")
        airports.append({
            "iata": iata, "icao": icao, "name": row["name"], "city": city,
            "lat": round(float(row["latitude_deg"]), 5), "lon": round(float(row["longitude_deg"]), 5),
            "cat3": cat3, "capabilityNote": note, "capabilitySource": ref("pib-cat3-2024-02-08"),
        })
    return airports, missing


if __name__ == "__main__":
    airports, missing = build()
    print(write_json("airports.json", airports), len(airports), "airports")
    print("left out (no OurAirports row):", missing)
