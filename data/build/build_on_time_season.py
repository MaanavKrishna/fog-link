"""Write out/on_time_fog_season.json from out/on_time.json.

The flight picker should not show December 2025 alone: the DGCA report for that month shows one airline's
disruption (see the note on those records). For each airport and airline this file carries:
- fogSeason: the simple mean of the January 2026 and February 2026 DGCA figures, with both inputs. Only
  written when both months exist. Plain arithmetic, rounded to one decimal.
- latest: the most recent month available, as printed.
December 2025 stays in on_time.json with its note; it is not used here.
"""

from __future__ import annotations

from collections import defaultdict

from common import read_json, write_json

FOG_MONTHS = ("2026-01", "2026-02")


def build() -> list[dict]:
    recs = read_json("on_time.json")
    by = defaultdict(dict)
    for r in recs:
        by[(r["airport"], r["airline"])][r["month"]] = r
    out = []
    for (airport, airline), months in sorted(by.items()):
        latest_month = max(months)
        latest = {"month": latest_month, "onTimePct": months[latest_month]["onTimePct"]}
        if months[latest_month].get("note"):
            latest["note"] = months[latest_month]["note"]
        rec = {"airport": airport, "airline": airline, "latest": latest}
        if all(m in months for m in FOG_MONTHS):
            inputs = [{"month": m, "onTimePct": months[m]["onTimePct"]} for m in FOG_MONTHS]
            mean = round(sum(i["onTimePct"] for i in inputs) / len(inputs), 1)
            rec["fogSeason"] = {
                "onTimePct": mean,
                "method": "simple mean of the January 2026 and February 2026 DGCA monthly figures",
                "inputs": inputs,
            }
        notes = {months[m].get("note") for m in FOG_MONTHS if m in months} - {None}
        if notes:
            rec["note"] = " ".join(sorted(notes))
        out.append(rec)
    return out


if __name__ == "__main__":
    recs = build()
    print(write_json("on_time_fog_season.json", recs), len(recs), "records,",
          sum("fogSeason" in r for r in recs), "with a fog-season mean")
    for r in recs:
        if r["airport"] == "DEL":
            print(" ", r["airline"], r.get("fogSeason", {}).get("onTimePct"), r["latest"])
