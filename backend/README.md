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
| `FOGLINK_SSM_PREFIX` | empty | On AWS: read the two API keys from SSM Parameter Store under this prefix. |
| `FOGLINK_PULSE_AIRPORTS` | `DEL` | Airports whose pulse is polled and served. |
| `FOGLINK_WEATHER_AIRPORTS` | nine North India airports | Airports the scheduled weather job keeps warm. |
| `FOGLINK_RATE_LIMITS` | `1` | `0` turns off per-client rate limits (local load tests only). |
| `FOGLINK_DOCS` | `1` | `0` hides `/api/docs` and the OpenAPI file. |
| `FOGLINK_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000` | Comma-separated origins allowed to call the API. |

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

## Security and privacy

**Input.** Every request body is decoded strictly against the contract types: unknown fields are refused, and each
field is checked by `api/requests.py` (station and airport codes `^[A-Z0-9]{2,5}$`, leg ids, train and flight numbers,
text lengths, fares, times in order, a leg at most 96 h, dates from 3 days ago to 400 days ahead, at most 6 legs,
ticket text at most 5,000 characters). Bodies over 64 KB (512 KB for `/explain`) are refused before parsing. Errors
name the field and echo at most 40 characters; unexpected errors are logged by type and path only and answered with
a fixed message.

**Outside calls.** Only validated values reach a URL: a train number must be five digits before RailRadar is asked;
AeroDataBox is asked only for the Delhi, Mumbai and Bengaluru boards (the only live feeds in India) and only for a
well-formed flight number; adsb.fi is polled only for the airports in `FOGLINK_PULSE_AIRPORTS`; weather only for
airports in the data file. Every call has a 3 s connect and 8 s read timeout and no retries, and sends the user agent
`foglink-student-project`.

**Quota and cost.** Each capped source has a daily and a monthly allowance counted in the shared store, plus a
small daily share per client so one caller cannot use up the day for everyone: RailRadar 40/day and 450/month of
its 500, 6 lookups per client per day; AeroDataBox 40 units/day and 400/month, 6 units per client per day; the text
model 200 calls/day, 2,000/month, 20 per client per day. Counters are increased before the call, so concurrent
instances cannot overshoot, and when an allowance is used up the app answers with schedule data and says so. A
caller can still vary the train number or date to reach a new cache entry, which is why the per-client share exists.
Per client, the endpoints that can reach a capped source allow 20 requests a minute and the rest 120, counted under a
salted, daily-rotated hash of the address (an IPv6 /64 counts as one client). API Gateway adds a stage-wide throttle
on AWS.

**Text model.** Off unless `BEDROCK_MODEL_ID` is set. Pasted text is data. Only lines with journey facts (times,
dates, train or flight numbers, routes) are sent, with booking references, phone numbers, emails and names replaced
by placeholders. The model's answer is cut to 4,000 characters and parsed as JSON; it may only fill fields the parser
left empty, only with values written in the message, and the result is always marked for the traveller to check.
Text the traveller pasted can therefore supply a missing time that appears in that same text, but cannot change a
value already read, add a leg, or touch a rule, score, verdict or deadline. For explanations the model may reword
only an assessment the server itself computed (`POST /explain` with `trip`); an assessment sent back by a client is
explained from the template and never reaches the model. A rewording is used only if every template line that states
a number survives word for word, the numbers keep their order, and no verdict word is added (safe, tight, risky,
cancelled, guaranteed and their Hindi forms); otherwise the template is returned. `tests/test_security.py` covers
these cases.

**Privacy.** A pasted ticket is processed in memory and never stored, cached or logged; the response carries journey
facts only (codes, numbers, times, class). The only place it can leave the process is the optional text-model call,
after the redaction above. Logs carry no request bodies, addresses or ticket text. Aircraft are stored under salted
hashes that expire with the 3-hour history.

**Errors.** The outermost middleware catches anything unexpected, logs its type and path only, and answers with a
fixed message, so no traceback, request body or value reaches the server or CloudWatch logs.

**Responses.** CORS allows only the origins in `FOGLINK_CORS_ORIGINS` (a `*` is refused at start-up). Every response
carries `nosniff`, `no-referrer`, `DENY` framing, a `default-src 'none'` content security policy, HSTS and
`no-store`. `FOGLINK_DOCS=0` turns off `/api/docs`.

**Licences in code.** The AeroDataBox board is cached for 20 minutes (their terms allow up to 7 days) and only mapped
fields (times, status, gate) are returned, never the raw payload. RailRadar data is shown with its credit line and
"not affiliated with Indian Railways". adsb.fi is cited with a link.

**Dependencies.** `uv.lock` pins every version. Audit with
`uv export --frozen --no-dev --no-emit-project --no-hashes > /tmp/req.txt && uvx pip-audit -r /tmp/req.txt --no-deps`;
on 17 Dec 2026 it reported "No known vulnerabilities found" for the 57 locked runtime packages.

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
