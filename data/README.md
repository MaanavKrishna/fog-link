# data/

Builds the static data files in `out/` that the backend reads at start-up. Shapes follow
`contracts/types.ts`.

## Run

```bash
cd data
uv sync
uv run python build/build_all.py        # every file; downloads are cached in raw/ (git-ignored)
uv run pytest                           # validates every output file
```

Single steps: `uv run python build/<script>.py` (run from `data/build/` or with that folder on the path).
Needs `pdftotext` (poppler) on the PATH. All outside requests send the user agent `foglink-student-project`.

| File | Built by | Shape |
|---|---|---|
| `out/airports.json` | `build_airports.py` | `Airport[]` |
| `out/fog_climatology.json` | `fetch_iem.py`, `build_climatology.py` | `Record<icao, FogClimatology>` |
| `out/schedule.json` | `parse_schedule.py`, `build_schedule.py` | `ScheduledFlight[]` |
| `out/on_time.json` | `build_on_time.py` | `OnTimeRecord[]` |
| `out/rules.json` | `build_rules.py` | `Rule[]` |
| `out/sources.json` | `sources.py` | `SourceRef[]` |
| `out/stations.json` | `build_stations.py` | `{ code, name, lat, lon, nearestAirportIata }[]` |

## Sources, licences and credit lines

| Source | Used for | Licence | Credit line |
|---|---|---|---|
| Iowa Environmental Mesonet (mesonet.agron.iastate.edu) | Past airport reports, fog by hour | Public domain | "Iowa Environmental Mesonet of Iowa State University" |
| DGCA Approved Winter Schedule 2026 (Domestic), published 22/10/2026 | `schedule.json` | DGCA site policy: may be reproduced free of charge, source must be prominently acknowledged | "Schedule: Directorate General of Civil Aviation, Approved Winter Schedule 2026 (Domestic), published 22/10/2026. Approved seasonal plan, not daily operations." |
| DGCA monthly domestic traffic reports | `on_time.json` | Same DGCA policy | "On-time performance: Directorate General of Civil Aviation, monthly domestic traffic reports" |
| DGCA CAR Section 3 Series M Part IV, Rev. 4 dated 25 Jan 2023 | Flight rules | Same DGCA policy | "Flight rules: DGCA Civil Aviation Requirements Section 3 Series M Part IV, Rev. 4 dated 25 Jan 2023" |
| IRCTC "Refund Rules and TDR Filing" (file dated 19 Jan 2026) | Train rules | Official public document, quoted briefly | "Train rules: IRCTC, Refund Rules and TDR Filing (file dated 19 Jan 2026)" |
| PIB, Ministry of Railways, 24 Mar 2026 (PRID 2244597) | Revised cut-offs and TDR removal (the unsettled readings) | Government press release | see `sources.json` |
| PIB, Ministry of Civil Aviation, 8 Feb 2024 (PRID 2004056) | The six CAT III airports | Government press release | see `sources.json` |
| OurAirports | Airport names and coordinates | Public domain | "Airport locations: OurAirports (public domain)" |
| OpenStreetMap via Overpass API | Station coordinates | ODbL | "Station locations: © OpenStreetMap contributors (ODbL)" |

`sources.json` also lists the live sources the backend uses (NOAA/NWS Aviation Weather Center, RailRadar,
AeroDataBox, adsb.fi, Virtual Radar Server standing data, Strands Agents) with their credit lines.

## What each file does and does not say

- **airports.json**: the 14 core airports plus every airport with a scheduled flight from Delhi (87).
  `cat3` is true only for the six airports in the 8 Feb 2024 statement. Every other airport says
  "not on the official CAT III list; exact landing category not confirmed". City names come from the
  DGCA schedule headings with spelling fixed.
- **fog_climatology.json**: share of half-hourly reports with prevailing visibility below 1000 / 550 /
  200 m by IST hour, 10 Dec to 10 Feb of winters 2023-24, 2024-25, 2025-26, and days with any report
  below 550 / 200 m. General visibility, not runway visual range. Delhi matches an independent parse
  exactly (9,032 reports; 08:00 40.6% below 550 m, 18.8% below 200 m; days below 550 m 38, 25, 31).
  `days.total` is the number of days with at least one report (Lucknow 174, Varanasi 188). An airport is
  left out when any IST hour has fewer than 60 reports, because a thin hour would read as "no fog"
  (Chandigarh, Srinagar, Aizawl, Ayodhya and many smaller airports report only part of the day or have
  gaps in the archive).
- **schedule.json**: one row per flight leg (origin to next stop). Approved seasonal plan, not daily
  operations; never show it as live.
- **on_time.json**: monthly, all-day, airline-reported. Not a fog-morning probability.
- **rules.json**: 15 rules. Quotes are checked word for word against the source documents by the tests.
  Unsettled rules carry both readings in `caveat`; the stricter one is used for the deadline.

## Gotchas

- **IEM rate limit.** One request at a time, 12 s apart, every response cached in `raw/iem/`. A full
  rebuild of 87 airports x 3 winters takes about an hour the first time.
- **Visibility parse.** Prevailing visibility is the 4-digit group right after the wind group (and an
  optional `dddVddd` group). `CAVOK` = 9999. Reports without that group are skipped and counted.
- **DGCA PDFs are airport movement reports, not flight lists.** Each flight appears twice: as a departure
  at the origin heading and as an arrival at the destination heading. Arrival versus departure is told
  apart by column position (gap before the station code versus gap after the time). Station headings are
  city names; their IATA codes are inferred from the paired rows, one code per heading.
- **"Departure To" is sometimes the final stop** of a multi-stop flight (e.g. 6E 6441 AMD to DIB lands at
  GAU first). The leg is then re-pointed to the station that lists the arrival from the origin (80 legs).
- **Some DGCA rows cannot be paired** (no arrival row at all, or a block time impossible for the distance,
  e.g. DEL to PNQ in 50 min, or an arrival row that runs on other weekdays). Those departures are dropped,
  not guessed: 389 of 6,862 departure rows.
- **Overlapping rows.** DGCA often prints a one-date row and a season row for the same flight. A row whose
  dates and weekdays sit wholly inside another row with the same flight, route and times is dropped.
- **Day numbers: 1 = Monday.** About 1.3% of single-date rows name a weekday one off from the date; that is
  in the source and is kept as printed.
- **Akasa PDF** splits the aircraft type over the lines above and below each row.
- **On-time reports**: before Dec 2025 there is no all-airline figure, and Lucknow appears only from Jan
  2026. "AI" means Air India Group (includes Air India Express). Oct 2026 SpiceJet at Lucknow is printed
  as 0.0 and carries a note.
- **Purnia (PXN)** has a Delhi flight but no OurAirports row, so it is not in `airports.json`.
- **Nearest airport** for a station is the closest airport in `airports.json`, which only holds airports
  with Delhi flights (so Agra Cantonment maps to Gwalior). That airport may have no fog history (e.g.
  Chandigarh); check `fog_climatology.json` before using it for a fog band.
