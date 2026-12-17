"""Write out/schedule.json: every DGCA winter-schedule flight leg touching an airport in airports.json."""

from __future__ import annotations

from collections import Counter
from datetime import date

from common import read_json, write_json
from parse_schedule import parse_all


def departures_on(flights: list[dict], airport: str, day: date) -> list[dict]:
    iso = day.isoformat()
    return [f for f in flights if f["origin"] == airport and day.isoweekday() in f["days"]
            and f["effectiveFrom"] <= iso <= f["effectiveTo"]]


def main() -> None:
    res = parse_all()
    keep = {a["iata"] for a in read_json("airports.json")}
    flights = [f for f in res["flights"] if f["origin"] in keep or f["destination"] in keep]
    flights.sort(key=lambda f: (f["origin"], f["depIST"], f["flightNo"], f["effectiveFrom"]))
    write_json("schedule.json", flights)
    print("all legs parsed:", len(res["flights"]), "| kept:", len(flights))
    print("kept per airline:", dict(Counter(f["airline"] for f in flights)))
    unmatched_keep = [d for d in res["unmatched"]
                      if res["station_codes"].get(d.station) in keep or d.other in keep]
    print("departure rows with no matching arrival row (dropped):", len(res["unmatched"]),
          "| touching kept airports:", len(unmatched_keep))
    mon = departures_on(flights, "DEL", date(2026, 12, 21))
    early = [f for f in mon if "04:00" <= f["depIST"] <= "09:59"]
    print("DEL departures Mon 21 Dec 2026:", len(mon), "| 04:00-09:59:", len(early))


if __name__ == "__main__":
    main()
