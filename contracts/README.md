# Contracts

Current version: **v2.32** (20 Dec 2026). Every change is listed in [CHANGELOG.md](CHANGELOG.md); all changes since v1
are additive, so older clients keep working.

`types.ts` is the single definition of every shape that crosses a boundary: the static data files in
`data/out/`, and the JSON the backend returns to the web app.

## Ownership

| Path | Owner | Others |
|---|---|---|
| `contracts/` | backend | read only; request a change, do not edit |
| `data/` | data pipeline | read only |
| `backend/` | backend | read only |
| `web/` | web app | read only |

When the backend changes a type it adds a line to `CHANGELOG.md` in this folder.

## Static data files

Written by the data pipeline to `data/out/`, read by the backend at start-up:

| File | Shape |
|---|---|
| `airports.json` | `Airport[]` |
| `fog_climatology.json` | `Record<icao, FogClimatology>` |
| `schedule.json` | `ScheduledFlight[]` |
| `on_time.json` | `OnTimeRecord[]` |
| `rules.json` | `Rule[]` |
| `sources.json` | `SourceRef[]` (every credit line the app must print) |
| `stations.json` | `{ code, name, lat, lon, nearestAirportIata, nameHi?, state?, fogAirport?: { icao, iata, distanceKm, cadence: "half-hourly" \| "hourly" \| "sparse", medianGapMinutes?, morningCoverage?, fogMethod?: "model" \| "climatology" \| "no fog history" }, fogAirportDistant?, sources?, stateApproximate? }[]` (v2.1 fields optional) |
| `station_code_aliases.json` | optional; `{ what, aliases: { oldCode, oldName, code, name, distanceKm }[] }` evidence-backed renamed codes, read by `backend/src/foglink/v2/stations.py` |
| `fog_model.json` | optional; the fog model (`modelAirports`, `airportStatus`, 11-winter `climatology`, test vectors), read by `backend/src/foglink/v2/fogprob.py` |

## Principles the contract enforces

- Every figure carries a `SourceRef` with a credit line and a `freshness`. Sample or schedule data is
  never presented as live.
- Verdicts and deadlines are computed by code from the rule table. A text model may read a ticket or
  phrase an explanation; it never decides a rule, a score or a deadline.
- Rules whose official sources conflict are marked `unsettled` and shown with both readings.

## Ports for local development

- backend: `http://localhost:8787`
- web: `http://localhost:5173` (proxies `/api` to the backend)
