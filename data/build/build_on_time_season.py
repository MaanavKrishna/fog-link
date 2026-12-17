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
    recs = [r for r in read_json("on_time.json") if r.get("kind") != "fog-season"]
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


def append_to_on_time(recs: list[dict]) -> int:
    """Contract v1.3: also carry the fog-season mean as rows in on_time.json
    (kind "fog-season", month "2026-01/2026-02", with months and inputs). Monthly rows are untouched."""
    rows = [r for r in read_json("on_time.json") if r.get("kind") != "fog-season"]
    added = 0
    for r in recs:
        if "fogSeason" not in r:
            continue
        fs = r["fogSeason"]
        row = {"airport": r["airport"], "airline": r["airline"], "month": "/".join(FOG_MONTHS),
               "onTimePct": fs["onTimePct"], "kind": "fog-season", "months": list(FOG_MONTHS),
               "inputs": fs["inputs"]}
        if r.get("note"):
            row["note"] = r["note"]
        rows.append(row)
        added += 1
    write_json("on_time.json", rows)
    return added


if __name__ == "__main__":
    recs = build()
    print("fog-season rows added to on_time.json:", append_to_on_time(recs))
    print(write_json("on_time_fog_season.json", recs), len(recs), "records,",
          sum("fogSeason" in r for r in recs), "with a fog-season mean")
    for r in recs:
        if r["airport"] == "DEL":
            print(" ", r["airline"], r.get("fogSeason", {}).get("onTimePct"), r["latest"])
