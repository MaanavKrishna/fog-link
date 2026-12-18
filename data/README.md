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
| `out/on_time_fog_season.json` | `build_on_time_season.py` | `{ airport, airline, fogSeason?, latest, note? }[]` (see below) |
| `out/rules.json` | `build_rules.py` | `Rule[]` |
| `out/sources.json` | `sources.py` | `SourceRef[]` |
| `out/stations.json` | `fetch_iem_recent.py`, `build_stations.py` | `{ code, name, nameHi?, state, lat, lon, nearestAirportIata, fogAirport, fogAirportDistant, sources, stateApproximate? }[]` (see below) |
| `out/fog_model.json` | `fogmodel_*.py` | fog probability model, per-airport method, 11-winter climatology (see below) |
| `out/track_record_fog.json` | `fetch_iem_recent.py`, `fogmodel_forward.py` | forward test, 1 to 18 Dec 2026 (`FORWARD_TEST.md`) |
| `out/fog_blend_weights.json` | `fogmodel_blend.py` | weight on the live report by lead time |
| `out/station_code_aliases.json` | `build_stations.py` | `{ what, aliases: { oldCode, oldName, code, name, distanceKm }[] }` |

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
| OpenStreetMap via Overpass API (mirror maps.mail.ru) | Station codes, coordinates, Hindi names | ODbL | "Station locations and Hindi names: © OpenStreetMap contributors (ODbL)" |
| datameet/railways (Aug 2016) | Station codes, positions and stops where OSM lacks them | CC0 (README of the repository) | "Station codes, positions and stops (2016): datameet/railways, released under CC0" |
| Natural Earth admin-1, 1:10m | Which state a station is in | Public domain | "State boundaries: Natural Earth (public domain)" |

`sources.json` also lists the live sources the backend uses (NOAA/NWS Aviation Weather Center, RailRadar,
AeroDataBox, adsb.fi) with their credit lines. Virtual Radar Server standing data and the Strands Agents SDK were
removed on 19 Dec 2026: nothing deployed uses them.

## What each file does and does not say

- **airports.json**: the 14 core airports plus every airport with a scheduled flight from Delhi (88).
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
- **on_time_fog_season.json**: for the flight picker, so December 2025 (one airline's disruption) is never
  shown alone. Per airport and airline: `fogSeason.onTimePct` is the simple mean of the January 2026 and
  February 2026 DGCA figures, with both inputs in `fogSeason.inputs` (only when both months exist);
  `latest` is the newest month as printed. Delhi IndiGo: 65.4 = (60.1 + 70.7) / 2. The same means are
  also rows in `on_time.json` (contract v1.3): `kind: "fog-season"`, `month: "2026-01/2026-02"`, `months`,
  `inputs`. Monthly rows omit `kind`.
- **rules.json**: 15 rules. Each has `hi` (Hindi, Devanagari) for situation, entitlement, action and caveat;
  `quote` stays in English. A test checks every number and the terms IRCTC, TDR, DGCA, PNR, RAC, GST survive
  translation. The Hindi has not been reviewed by a native speaker. Quotes are checked word for word against the source documents by the tests.
  Unsettled rules carry both readings in `caveat`; the stricter one is used for the deadline.

## Airports with no fog history

`fog_climatology.json` has 31 airports: Delhi (DEL), Lucknow (LKO), Jaipur (JAI), Amritsar (ATQ), Varanasi (VNS), Patna (PAT), Kolkata (CCU), Guwahati (GAU), Bengaluru (BLR), Mumbai (BOM), Hyderabad (HYD), Chennai (MAA), Ahmedabad (AMD), Bhubaneswar (BBI), Kozhikode (CCJ), Coimbatore (CJB), Kannur (CNN), Kochi (COK), Dibrugarh (DIB), Gaya (GAY), Goa (GOI), Goa (Mopa) (GOX), Indore (IDR), Mangaluru (IXE), Madurai (IXM), Ranchi (IXR), Port Blair (IXZ), Nagpur (NAG), Surat (STV), Thiruvananthapuram (TRV), Tiruchirappalli (TRZ).

The other 60 airports in `airports.json` have no entry. The app must say "no fog history" for them, never
show 0%. Reason per airport (from the Iowa Environmental Mesonet archive, 10 Dec to 10 Feb, three winters):
"hours under 60 reports" means the airport reports only part of the day or has gaps, so some hours would read
as "no fog" from too few reports; "no reports" means the archive has nothing for that station.
`manifest.json` carries the same list as `noFogHistory`.

| City | IATA | ICAO | Reason |
|---|---|---|---|
| Agartala | IXA | VEAT | 7 hours under 60 reports |
| Agra | AGR | VIAG | 24 hours under 60 reports |
| Aizawl | AJL | VELP | 12 hours under 60 reports |
| Aurangabad | IXU | VAAU | 4 hours under 60 reports |
| Ayodhya | AYJ | VEAY | 12 hours under 60 reports |
| Bagdogra | IXB | VEBD | 24 hours under 60 reports |
| Bareilly | BEK | VIBY | 23 hours under 60 reports |
| Belagavi | IXG | VOBM | 8 hours under 60 reports |
| Bhopal | BHO | VABP | 1 hours under 60 reports |
| Bhuj | BHJ | VABJ | 24 hours under 60 reports |
| Bikaner | BKB | VIBK | no reports in the archive for this window |
| Bilaspur | PAB | VEBU | 10 hours under 60 reports |
| Chandigarh | IXC | VICG | 23 hours under 60 reports |
| Daman | NMB | VADN | no reports in the archive for this window |
| Darbhanga | DBR | VEDH | no reports in the archive for this window |
| Dehradun | DED | VIDN | 8 hours under 60 reports |
| Deoghar | DGH | VEDO | 13 hours under 60 reports |
| Dharamsala | DHM | VIGG | 13 hours under 60 reports |
| Dimapur | DMU | VEMR | 15 hours under 60 reports |
| Durgapur | RDP | VEDG | 10 hours under 60 reports |
| Gorakhpur | GOP | VEGK | 23 hours under 60 reports |
| Gwalior | GWL | VIGR | 21 hours under 60 reports |
| Halwara | HWR | VIHX | no reports in the archive for this window |
| Hisar | HSS | VIHR | no reports in the archive for this window |
| Hollongi | HGI | VEHO | 15 hours under 60 reports |
| Hubballi | HBX | VOHB | 8 hours under 60 reports |
| Imphal | IMF | VEIM | 8 hours under 60 reports |
| Jabalpur | JLR | VAJB | 10 hours under 60 reports |
| Jaisalmer | JSA | VIJR | 18 hours under 60 reports |
| Jammu | IXJ | VIJU | 13 hours under 60 reports |
| Jamshedpur | IXW | VEJS | 11 hours under 60 reports |
| Jharsuguda | JRG | VEJH | 9 hours under 60 reports |
| Jodhpur | JDH | VIJO | 9 hours under 60 reports |
| Jorhat | JRH | VEJT | 22 hours under 60 reports |
| Kanpur | KNU | VECX | 23 hours under 60 reports |
| Khajuraho | HJR | VEKO | 19 hours under 60 reports |
| Kishangarh | KQH | VIKG | 16 hours under 60 reports |
| Kullu | KUU | VIBR | 17 hours under 60 reports |
| Leh | IXL | VILH | 21 hours under 60 reports |
| Lilabari | IXI | VELR | 10 hours under 60 reports |
| Nashik | ISK | VAOZ | 23 hours under 60 reports |
| Navi Mumbai | NMI | VANM | no reports in the archive for this window |
| Pantnagar | PGH | VIPT | 15 hours under 60 reports |
| Pithoragarh | NNS | VIPG | no reports in the archive for this window |
| Prayagraj | IXD | VEAB | 24 hours under 60 reports |
| Pune | PNQ | VAPO | 23 hours under 60 reports |
| Purnia | PXN | VEPU | no reports in the archive for this window |
| Raipur | RPR | VERP | 7 hours under 60 reports |
| Rajahmundry | RJA | VORY | 6 hours under 60 reports |
| Rajkot | HSR | VAHS | 1 hours under 60 reports |
| Rewa | REW | VERW | 20 hours under 60 reports |
| Shillong | SHL | VEBI | 15 hours under 60 reports |
| Shimla | SLV | VISM | 16 hours under 60 reports |
| Shirdi | SAG | VASD | 12 hours under 60 reports |
| Srinagar | SXR | VISR | 14 hours under 60 reports |
| Tirupati | TIR | VOTP | 7 hours under 60 reports |
| Udaipur | UDR | VAUD | 7 hours under 60 reports |
| Vadodara | BDQ | VABO | 5 hours under 60 reports |
| Vijayawada | VGA | VOBZ | 6 hours under 60 reports |
| Visakhapatnam | VTZ | VOVI | no reports in the archive for this window |

## Train timetable: not included

Checked on 17 Dec 2026. No train timetable is in `out/`, because no source is current, licensed and
downloadable without an account:

- **Open Government Data platform (data.gov.in)**, resource "Indian Railways Time Table for trains available
  for reservation as on 01.11.2017" (catalog "Indian Railways Train Time Table", Ministry of Railways). The
  site footer reads: content "licensed under the Government Open Data License-India". Fields: train number,
  name, sequence, station code and name, arrival, departure, distance, source and destination. But:
  - The data is a snapshot as on 1 Nov 2017 (file `Train_details_22122017.csv`, resource created 24 Jan 2018,
    page updated 2 Jun 2025). Timings and train numbers have changed in later timetables, so showing it for
    December 2026 would mislead.
  - The download form asks for usage type and purpose (name, mobile and e-mail optional) behind a captcha,
    and the platform's API needs a registered key. Neither was used.
- No newer timetable resource was found on data.gov.in. Scraped copies (NTES, IRCTC, third-party sites,
  Kaggle mirrors) are not licensed for reuse here and were not used.

The honest path for train legs is the traveller's own ticket: the scheduled departure and arrival on a
pasted ticket are the traveller's data.

## Stations (19 Dec 2026)

`out/stations.json` has 5,485 stopping places with an Indian Railways code in Delhi, Punjab, Haryana,
Chandigarh, Rajasthan, Uttar Pradesh, Bihar, Jharkhand, West Bengal, Uttarakhand, Himachal Pradesh, Jammu and
Kashmir, Madhya Pradesh and Assam. The selection rules are in the docstring of `build/build_stations.py`; counts of what
was dropped and why are in `raw/stations_build_log.json`. Things to know:

- **fogAirport** is the nearest airport that reports at least 4 times a day and in at least half of the IST
  hours 00 to 11, measured from the IEM archive, 20 Nov to 18 Dec 2026. Cadence is "sparse" when fewer than 90%
  of those morning hours have a report. The archive can miss reports that aviationweather.gov serves live
  (Varanasi and Raipur are half-hourly there per the plan, sparse here), so cadence is a measured lower bound.
- **Distance**: 3,407 of 5,485 stations (62%) are more than 75 km from their fog airport
  (`fogAirportDistant`); the median is 95 km. Fog at a far airport is a regional hint, not a reading at
  the station.
- **Hindi names**: only 837 stations have one (OSM `name:hi`, Devanagari only). Datameet has none.
- **State**: from the OSM state query, else the Natural Earth state polygon, else datameet. It agrees with
  datameet's own state for 2,458 of 2,534 stations that have one; the 76 differences are all near state lines,
  and either source can be the wrong one (Baswa, BU, is in Rajasthan, datameet says Haryana). Chandigarh
  station (CDG) comes out as Haryana: the OSM Haryana query returns it. 1 row has `stateApproximate`.
- **Renamed stations**: a 2016 datameet code is dropped in favour of a current OSM station within 0.5 km only
  with evidence (the OSM element's `old_ref` is that code, or the names match, also against OSM `old_name` /
  `alt_name`): 51 pairs, listed in `out/station_code_aliases.json` (for example MGS to DDU, HBJ to RKMP, JHS to
  VGLJ, MHOW to DADN). Renames that OSM does not tag and whose names differ are not detected, so a few 2016 rows
  remain beside their current station: ALD (Allahabad Jn, now PRYJ), FD (Faizabad Jn, at AYC Ayodhya Cantt),
  BIH (Bairagarh, at SHRN), CHKB (Chakki Bank, at PTKC). Their `sources` is `["datameet"]` only.
- **Datameet positions can be rough**: when an OSM element sits more than 10 km from datameet's position for
  the same code, OSM's position is used if the names match (60 stations), else the OSM element is dropped (14).
- **Overpass**: overpass-api.de answered 502 on 19 Dec 2026, so the queries went to the public mirror
  maps.mail.ru (same OSM data, as of 18 Dec 2026). Queries for Delhi, Chandigarh, Rajasthan, Jharkhand and
  Jammu and Kashmir timed out, so those areas came in map boxes (`raw/osm/tiles/`). `build/fetch_osm_stations.py`
  repeats the downloads; once the boxes exist a rerun reads only the cache.
- **Not covered**: 392 OSM stations whose code is not in datameet and that carry no Indian Railways tag, and
  datameet stations with no position (215), are left out.

## Fog probability model: shipped only where it earned it

`out/fog_model.json` holds a per-airport, per-hour fog probability model (visibility below 550 m, IST hours 00 to
11, issued 18:00 IST the evening before), trained on winters 2015-16 to 2024-25 and scored once on the held-out
winter 2025-26. The configuration as a whole failed the ship gate fixed before scoring (Jaipur's bootstrap
interval reaches below zero), so the model is used only at airports that pass the per-airport part of that gate:
Delhi, Lucknow, Amritsar, Patna and Gaya. Every other airport uses the 11-winter hour-of-day climatology in the same
file; `airportStatus` says which method each airport uses and why. Picking airports after seeing the held-out
result is a selection step, so their held-out numbers are optimistic; the December 2026 forward test
(`out/track_record_fog.json`) is the unbiased check. Full tables: `FOG_MODEL_RESULT.md`; raw metrics:
`evaluation/fog_model_results.json`.

Evaluating it needs no library: `build/fog_model_reference.py` (standard library only) parses raw report text,
builds the features from the 168 h before issue, and applies the trees and calibration. `testVectors` in the file
carry raw reports, the expected feature vector and the expected probability; `tests/test_fog_model.py` checks
them end to end.

Reproduce (about 1 h download at 12 s between requests, then about 12 min of training):

```bash
cd data/build
uv run python fetch_iem_long.py                     # cached in raw/iem_long/
ls ../raw/iem_long | sed 's/_.*//' | sort -u | xargs uv run python fogmodel_data.py
uv run python -W ignore fogmodel_train.py          # scores the held-out winter; writes raw/fogmodel/
uv run python fogmodel_report.py                    # FOG_MODEL_RESULT.md, evaluation/fog_model_results.json
uv run python -W ignore fogmodel_export.py           # out/fog_model.json
```

## Independent audit (17 Dec 2026)

A reviewer who did not write the pipeline checked the outputs against the primary sources with its own
parsers:

- **Schedule:** 40 random rows checked against the PDF text: 0 field errors. 10 extra overnight rows: 1 error
  (IX 2214 lands 00:30 on Tuesdays, 00:35 on other days), now fixed. Arrival times are split by weekday
  where the arrival rows differ (45 departure rows).
- **On-time:** every Delhi and Lucknow record for Dec 2025, Jan 2026 and Oct 2026 (27): 0 errors.
- **Fog:** Lucknow and Kolkata recomputed from scratch: every count and percentage identical.
- **Rules:** quotes verbatim, deadlines correct. Three entitlements were tightened to match the source: the
  zonal railway decides late-train refunds; the 25% and 50% charges have the flat charge as a floor;
  hotels are owed "when necessary".
- **Coordinates:** 29 of 30 within 2 km of Wikidata. Rewa (REW) has two Wikidata items; ours matches
  the one with ICAO VA1G exactly, and the other is rounded to the arc-minute.
- **URLs:** all resolve except adsb.fi (403 to automated requests) and the Overpass endpoint (an API, not a
  page). The Strands repository moved, and its URL was updated (the entry was removed on 19 Dec 2026).
- **Lucknow** has only 695 reports in winter 2024-25, so its figures lean on the other two winters.

## Gotchas

- **manifest.json** holds each file's row count, build time, SHA-256 and source documents (with dates and
  hashes), plus `noFogHistory`. The tests fail if an output changes without rebuilding the manifest;
  `build_all.py` runs `build_manifest.py` last.
- **Delhi arrivals run 10 to 25 a day below departures** in `schedule.json` (494 against 503 on Mon 21 Dec).
  Arrival rows at Delhi whose departure row cannot be paired are dropped in the same way.
- **Mumbai shows 0% below 550 m at every hour.** Real, not a parse gap: the lowest visibility in its 9,000+
  reports is 600 m.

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
- **Delhi departures on Mon 21 Dec 2026**: 510 departure rows in the PDF, 503 in `schedule.json`. The 7
  dropped (none can be paired with certainty from the PDF text):

  | Flight | Delhi dep | To | Why dropped |
  |---|---|---|---|
  | 6E 2402 | 06:00 | NAG | arrival row says 07:00: 60 min for 853 km is impossible |
  | 6E 6437 | 16:25 | PNQ | no arrival row for this flight from DEL anywhere |
  | 6E 329 | 18:30 | BOM | arrival rows say 19:35 (65 min for 1,137 km) or 00:45 from 1 Jan (6 h 15) |
  | IX 1230 | 05:05 | PNQ | arrival row says 05:55: 50 min for 1,155 km is impossible |
  | IX 1080 | 05:30 | BHO | only arrival from DEL is at NMI, on days 2357; departure runs days 146 |
  | IX 1091 | 05:45 | IDR | arrival row says 13:00: 7 h 15 for 662 km |
  | IX 1683 | 07:40 | ATQ | arrival row 08:40 runs days 2346; departure runs days 157, no shared day |
- **Overlapping rows.** DGCA often prints a one-date row and a season row for the same flight. A row whose
  dates and weekdays sit wholly inside another row with the same flight, route and times is dropped.
- **Day numbers: 1 = Monday.** About 1.3% of single-date rows name a weekday one off from the date; that is
  in the source and is kept as printed.
- **Akasa PDF** splits the aircraft type over the lines above and below each row.
- **On-time reports**: before Dec 2025 there is no all-airline figure, and Lucknow appears only from Jan
  2026. "AI" means Air India Group (includes Air India Express). Oct 2026 SpiceJet at Lucknow is printed
  as 0.0 and carries a note.
- **Airports with no Delhi flight**: Agra (AGR, VIAG), Jamshedpur (IXW, VEJS) and Lilabari (IXI, VELR) are
  in `airports.json` because they report weather at night near rail routes (checked 20 Nov to 18 Dec 2026 by
  the fog-airport rule in Stations below). Their coordinates agree with Wikidata within 1.05 km.
- **Purnia (PXN)**: OurAirports lists it as VEPU without an IATA code. It is matched by ICAO, and the point
  agrees with Wikidata Q7261339 (IATA PXN) within 50 m. Pithoragarh (NNS) is matched the same way (VIPG).
- **Nearest airport** (`nearestAirportIata`) for a station is the closest airport in `airports.json`, which
  only holds airports with Delhi flights. Use `fogAirport` for fog instead: the nearest airport that actually
  reports at night and early morning (see Stations below).
