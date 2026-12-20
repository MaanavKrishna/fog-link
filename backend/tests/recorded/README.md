# Recorded responses

Served by `RecordedTransport` at `<host><path>.json`, so adapters run in tests with no network.

`api.railradar.in/` holds short recorded RailRadar responses kept only so the tests run offline. Data: RailRadar
(railradar.in), not affiliated with Indian Railways. A few rows in `v1/journeys/overlay.json` are made up for tests
and say so in its `_note`.

| File | Origin |
|---|---|
| `aviationweather.gov/api/data/metar.json`, `taf.json` | Real responses fetched 17 Dec 2026 about 12:45 UTC for VIDP, VILK, VIAR, VEBN, VEPT, VICG, VIJP. Public domain (NOAA/NWS). |
| `iem_vidp_2025-12-28_to_2026-01-08.csv` | Real Delhi reports from the Iowa Environmental Mesonet archive (public domain), including the dense fog of 28-29 Dec 2025. |
| `opendata.adsb.fi/...` | A real adsb.fi response near Delhi, 17 Dec 2026, reduced to motion fields; aircraft addresses replaced with made-up keys and callsigns and registrations removed. |
| `api.railradar.in/v1/trains/12002/live.json` | Assembled from the example values in RailRadar's published OpenAPI spec (`LiveTrainData`, `LiveRouteStop`, `HaltContext`, `Meta`). Not a real call: no key yet. |
| `api.railradar.in/v1/trains/12230*.json`, `trains/between/NDLS/LKO.json`, `stations/LKO/live.json`, `lookup/search/*.json` | Real responses recorded 19 Dec 2026 00:14 IST with `scripts/record_railradar.py` (7 calls of the monthly quota): Lucknow Mail 12230 running 47 min late near Hapur. RailRadar (railradar.in), not affiliated with Indian Railways. |
| `aerodatabox.p.rapidapi.com/...` | Written by hand to the field names in AeroDataBox's OpenAPI spec (`AirportFidsContract`, `FlightAirportMovementContract`); the spec has no example. Flight numbers and times are test values, not real statuses. |
