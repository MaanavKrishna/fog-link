# Fog Link backend

Python 3.12, FastAPI, managed with `uv`. Serves the API in `../contracts/types.ts` under `/api`.

```bash
uv sync
uv run foglink                          # http://localhost:8787/api, docs at /api/docs
uv run --env-file ../.env foglink       # same, with keys from the repository's .env
uv run pytest                           # all tests, no network
uv run ruff check src tests && uv run mypy
uv run python scripts/capture_fixtures.py   # with the server running: refresh fixtures/*.json
```

Port 8787. CORS allows `http://localhost:5173`. Runs fully on a laptop with no keys and no cloud access.

## Layout

| Path | What | I/O |
|---|---|---|
| `src/foglink/engine/` | Fog bands, METAR/TAF parser and hourly timeline, exposure score, connection verdict, rules engine, planner, pulse counts, trip assessment. Standard library only. | none |
| `src/foglink/adapters/` | aviationweather.gov, adsb.fi, RailRadar, AeroDataBox, ticket text parser, explanation writer, optional text model. | HTTP |
| `src/foglink/store/` | Key-value store: SQLite under `.local/` or DynamoDB. Caches, API budgets, pulse history. | disk / AWS |
| `src/foglink/data.py` | Loads `../data/out/*.json` into contract types. | disk |
| `src/foglink/service.py` | Wires data, adapters and engine. | |
| `src/foglink/api/` | FastAPI app (`app.py`), local entry (`main.py`), Lambda entry (`lambda_handler.py`, Mangum, unused locally). | |
| `fixtures/` | Real responses captured from the running server, for the web app. | |
| `tests/recorded/` | Recorded outside responses served by `RecordedTransport`; see its README for where each came from. | |
| `tests/data/` | Trimmed copies of `data/out` files, used by tests and as stand-ins for any file not yet in `data/out`. | |

`engine/contract.py` mirrors `contracts/types.ts` field for field, in camelCase, so the JSON is the contract with no
mapping layer. `opt()` marks a TypeScript `?` field (left out when unset); `X | None` is a nullable field (sent as
`null`). `Leg.from_` is sent as `from`. Request bodies are decoded with the same types (`engine/decode.py`), and a bad
field is reported by its path, for example `$.legs[0].mode`.

## Environment

| Variable | Default | Use |
|---|---|---|
| `RAILRADAR_API_KEY` | empty | Live train status. Empty: timetable only, `freshness: "schedule"` with a note. |
| `AERODATABOX_RAPIDAPI_KEY` | empty | Delhi departures board. Empty: schedule only, with a note. |
| `BEDROCK_MODEL_ID`, `AWS_REGION` | empty, `ap-south-1` | Optional text model for ticket reading and rephrasing explanations. Needs `uv sync --extra aws`. |
| `FOGLINK_STORE` | `local` | `local` (SQLite) or `dynamodb`. |
| `FOGLINK_TABLE` | `foglink` | DynamoDB table: partition key `pk` (string), TTL attribute `expires_at`. |
| `FOGLINK_LOCAL_DB` | `backend/.local/foglink.db` | SQLite path. |
| `FOGLINK_DATA_DIR` | `../data/out` | Static data files. |
| `PORT` | `8787` | Local port. |
| `FOGLINK_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated origins allowed to call the API. |

## How the numbers are made

All of this is plain code. A text model never sets a rule, score, verdict or deadline.

**Fog band** (contract thresholds): clear at 1000 m or more, mist 550 to 999 m, fog 200 to 549 m, dense below 200 m.

**Forecast timeline.** The latest report is the current hour if it is under 90 minutes old (`freshness: "live"`);
other hours come from the airport forecast (`"forecast"`). Hours outside the forecast are left out, not guessed.
`9999` and `CAVOK` are stored as 10000 m. `BECMG`: inside its window the lower of the old and new visibility is
shown, because the change can happen at any moment in it. `FM` replaces conditions from its time. `TEMPO` and `PROB`
groups do not change the prevailing value; a worse one is attached to the hour as `variation`. Forecast hours follow
the forecast's UTC hours, so they start at :30 IST.

**Fog exposure** (0 to 100, higher is worse). An exposure score, not a probability. For each end of a leg:

1. history: percent of past reports below 550 m in that IST hour at that airport (three winters, 10 Dec to 10 Feb);
2. forecast, when the time is inside the airport forecast: clear 0, mist 30, fog 70, dense 100
   (a TEMPO/PROB dip in that hour counts);
3. the average of 1 and 2 when both exist, else whichever exists;
4. flights only: an airport certified for CAT III landings multiplies its end by 0.8;
5. the leg's score is the worse end. With nothing known the score is 0 and the reasons say "unknown, not safe".

Railway stations use their nearest airport's data and say so. The weights in steps 2 to 4 are ranking choices, not
measured effects. Every step adds a line to `reasons` with the numbers used.

**Connection verdict.** buffer = next leg's scheduled departure minus this leg's expected arrival (live time only when
the status is live, otherwise scheduled). spare = buffer minus transfer minutes. Risky below 0, Tight from 0 to 44,
Safe from 45. Default transfer allowances (this app's choices, overridable with `transferMinutes`): train to train
same station 30, across stations 90; train to flight 150; flight to flight same airport 120, across airports 180;
flight to train 90. The arithmetic includes how late the first leg can run before the connection breaks.

**Rules.** Each rule's `trigger` (contract v1.1) is matched against live leg statuses only (a timetable is not
evidence): departure delay from the boarding station over 180 min for trains; for flights the DGCA meal threshold
by block time (2 h up to 2.5 h, 3 h up to 5 h, 4 h beyond), over 360 min, and the hotel threshold of para 3.4.3
(over 24 h, or over 6 h for departures between 20:00 and 03:00); cancellations; a risky connection into a linked
train or an onward flight. Deadlines: `before` = anchor minus offset, `within` = anchor plus offset. "Actual"
anchors use the live time and fall back to the scheduled time, and the action says when it did. Unsettled rules carry their caveat into the action.
Urgency: now within 3 h, soon within 24 h, later beyond, info when undated or passed.

**Planner.** Scheduled flights on that route and weekday, ranked by exposure then departure time. `fog-safest` is
the lowest score when strictly lower than the next and based on history or forecast; `avoid` is a score of 40 or more and at least 20 above the safest; `earliest` is the earliest
departure if untagged. The on-time figure is DGCA's monthly figure for the origin airport, same calendar month in the
latest year, with its month; Air India Express uses the Air India Group figure.

**Airport pulse** (estimate). adsb.fi positions within 25 nm, polled at most once a minute per airport and once a
second overall. Landing: airborne to ground, or low (below 2,500 ft), descending, within 8 nm and then gone. Take-off:
ground to airborne, or newly seen low and climbing within 8 nm. Holding: 4,000 to 20,000 ft, roughly level, turning.
Counted per 15-minute IST quarter. Aircraft addresses are replaced by a salted hash before storage; no callsign,
registration or address is stored or returned. The pulse fills as `/api/pulse` is called (the web app polls it);
on AWS a scheduled call would keep it filled.

## Outside sources and limits

| Source | Limit kept | Credit line |
|---|---|---|
| aviationweather.gov | one call per endpoint per airport set per 5 min (cache) | Weather observations: NOAA/NWS Aviation Weather Center |
| adsb.fi | 1 request/s, one poll a minute per airport | Aircraft positions: adsb.fi (https://adsb.fi) |
| RailRadar | 10 min cache per train run; stops at 450 of the 500 monthly calls; errors count | Train data: RailRadar (railradar.in), not affiliated with Indian Railways |
| AeroDataBox | one board per 12-hour window, cached 20 min, 2 units each; stops at 400 units/month; never per flight | Flight data by AeroDataBox |

Every call sends the user agent `foglink-student-project`. Hashed aircraft keys are pseudonymous: the salt lives in
the store and expires with the 3-hour history. Budgets are counted in the store per calendar month (UTC).

## Gotchas

- Data files are read once per process. Restart the server after `data/out` changes.
- `/api/health` `dataFiles` says whether each file came from `data/out` or a stand-in.
- A train's live status is looked up by the boarding date. For a run that started the day before, RailRadar answers
  `TRAIN_NOT_RUNNING` and the leg falls back to the timetable with that note.
- AeroDataBox has live data in India only at Delhi, Mumbai and Bengaluru; elsewhere the board is schedule data and
  is labelled so.
- If aviationweather.gov is down, `/api/fog` answers 502, while `/api/trip/assess` still scores from history and
  returns an empty `fog` list.
- adsb.fi terms are personal, non-commercial use with a citation; a public demo needs their one-line OK.
- Failed outside calls are cached like successes (same time), so a refusing source is not asked, or charged, again
  on every request.
- Budgets and the once-a-minute pulse poll are enforced per store key but not atomically: several Lambda instances
  at once could overshoot by a call or two. Fine at demo traffic; a DynamoDB condition expression would close it.
- `fixtures/*.json` are real responses captured at one moment; their `freshness: "live"` describes the capture,
  not now. The web app labels them as sample when it falls back to them.
- Before a text model sees a pasted ticket, PNRs, phone numbers, emails and passenger lines are removed.

## Not verified

- RailRadar and AeroDataBox have not been called with a key. Their adapters are built and tested against their
  published OpenAPI specs: RailRadar's recorded response is assembled from the spec's example values, AeroDataBox's
  is written by hand to the spec's field names (the spec has no example).
- The Bedrock and Strands text-model clients have never made a call (no AWS credentials yet).
- Ticket formats in the tests are illustrative, written for the tests, not checked against real messages.
