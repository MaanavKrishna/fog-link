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

The app uses the **v2 engine** (`/api/v2`, section "v2" below; how the pieces fit: [docs/architecture.md](../docs/architecture.md)).
The v1 endpoints (`/api/trip/assess`, `/api/plan`, `/api/fog`, `/api/watch`, ...) stay for compatibility; the sections
"How the numbers are made" and "Watch my trip" describe them. The only v2 use of a text model is reading free text
(`v2/textread.py`): it reads legs, code validates them, and the rule parser answers on any doubt.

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
| `BEDROCK_MODEL_ID`, `AWS_REGION` | empty, `ap-south-1` | Text model for reading free text (v2 `textread.py`), e.g. `apac.amazon.nova-lite-v1:0` (Amazon Nova Lite on Amazon Bedrock). Empty: rules only. |
| `BEDROCK_CHAT_MODEL_ID` | empty | Text model for the trip conversation (`POST /api/v2/chat`), e.g. `apac.amazon.nova-pro-v1:0`; falls back to `BEDROCK_MODEL_ID`, then to answers built by code. |
| `FOGLINK_V1_TEXT_MODEL` | empty | `1` lets the v1 ticket reader and explanation wording use `BEDROCK_MODEL_ID`. Off by default and in the deployed stack. |
| `FOGLINK_STORE` | `local` | `local` (SQLite) or `dynamodb`. |
| `FOGLINK_TABLE` | `foglink` | DynamoDB table: partition key `pk` (string), TTL attribute `expires_at`. |
| `FOGLINK_LOCAL_DB` | `backend/.local/foglink.db` | SQLite path. |
| `FOGLINK_DATA_DIR` | `../data/out` | Static data files. |
| `PORT` | `8787` | Local port. |
| `FOGLINK_SSM_PREFIX` | empty | On AWS: read the two API keys from SSM Parameter Store under this prefix. |
| `FOGLINK_SSM_PARAMETERS` | the two source keys | On AWS: comma-separated parameter names to read (set by infra to exactly what the role may read). A missing or unreadable parameter is logged once and left unset; that source then runs without a key. |
| `FOGLINK_PULSE_AIRPORTS` | `DEL` | Airports whose pulse is polled and served. |
| `FOGLINK_WEATHER_AIRPORTS` | nine North India airports | Airports the scheduled weather job keeps warm. |
| `FOGLINK_RATE_LIMITS` | `1` | `0` turns off per-client rate limits (local load tests only). |
| `FOGLINK_DOCS` | `1` | `0` hides `/api/docs` and the OpenAPI file. |
| `FOGLINK_PREVIEW_SECRET` | empty | Server-side secret the web server sends as `x-foglink-preview` for link previews (own rate bucket). |
| `FOGLINK_WATCH_KEY`, `FOGLINK_WATCH_HMAC_KEY` | generated locally | Watch: AES key (base64, 32 bytes) and HMAC key. From SSM on AWS. |
| `FOGLINK_MAIL_MODE`, `FOGLINK_MAIL_SENDER`, `FOGLINK_OUTBOX_DIR` | `outbox` | Watch email: file outbox locally, `ses` on AWS. |
| `FOGLINK_WATCH_SCHEDULER` and `FOGLINK_WATCH_*` | `local` | Watch checks: local scheduler, or EventBridge Scheduler on AWS. |
| `FOGLINK_PUBLIC_BASE_URL` | `http://localhost:5173` | Host of the confirm and stop links in emails. |
| `FOGLINK_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000` | Comma-separated origins allowed to call the API. |

## How the numbers are made (v1 trip check)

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

**What-if and slider thresholds.** `assumeDelayMinutes` makes a leg arrive that many minutes after its schedule for
the connection out of it. Each connection also carries `delayThresholds`: with s minutes to spare on schedule, a delay
d leaves s - d, so it turns Tight at d = s - 44 and Risky at d = s + 1 (0 when already so). The interface can move a
slider with no request per step.

**Alternatives.** Only for a Tight or Risky connection: later flights the same day and the next morning (to 12:00) on
the onward route that would be Safe given the current expected arrival (at least the 45-minute margin to spare),
ranked by fog exposure then time, each with its spare minutes. Trains the same way when a timetable is present; no
current, licensed timetable exists (see data/README.md), so in practice train legs come from the traveller's ticket.

**Lookup.** `GET /api/lookup` fills a flight leg from the DGCA schedule rows for that number and date (one leg per
sector). Train lookups answer `found: false` with a note while no licensed timetable is available.

**On-time figure.** The fog-season figure: the mean of the January and February 2026 DGCA figures for that airline at
the origin airport, with both inputs in `reasons`; December 2025 is shown as a note only, because DGCA's report for
it shows disruption at one airline. Air India Express uses the Air India Group figure and says so.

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

## v2: whole trip and leave-home time (`/api/v2`, `src/foglink/v2/`)

Shapes are in `contracts/types.ts` after "v2 (19 Dec 2026)". Plain code decides every number; no text model is used.

- **Estimate** (`v2/estimate.py`): arrival at the user's stop = schedule + live delay now + usual further loss
  between the train's current stop and that stop (RailRadar delay history), as a range. Fog observed, forecast or
  usual near the remaining stops widens the latest time. All widening numbers are named estimates and are returned in
  `JourneyAssessment.constants`.
- **Leave home**: latest leave = earliest plausible departure − home minutes − platform margin (20 min; airport 90
  min, our assumption). Never later than that.
- **Route fog** (`v2/routefog.py`): per stop, nearest reporting airport and distance; `airport-far` past 80 km,
  `airport-reports-rarely` when its last report is over 3 h old.
- **Moves** (`v2/moves.py`): ordered table: cancelled train, refund before departure (3+ h late, IRCTC clause 6;
  headline only when a handover would be missed), flight over 6 h, alternative train, wait at home, tell receiver.
- **Ways in**: `v2/parse.py` (English, Hindi, Hinglish; names, PNR, booking references, phones, emails removed first,
  counts only), Amazon Textract for uploads (bytes, never stored), Amazon Transcribe for voice (clip in the private
  media bucket, deleted with transcript and job once read), Amazon Polly Kajal for the spoken summary (cached by
  text hash; `GET /api/v2/speak/:key` speaks only a summary this server generated).
- **Night watch** (`v2/nightwatch.py`): one Step Functions execution per watch, recheck every 30 min inside the
  trip window; Web Push (`v2/webpush.py`, RFC 8291 + VAPID, push hosts allow-listed) and email to a confirmed address.
- **Track record** (`v2/track.py`): every train arrival range is logged and settled from arrivals RailRadar later
  observed in data already fetched (no extra calls).
- RailRadar caches: live 10 min, delay history 12 h, station board 15 min, schedule and search 7 days; same budget as
  v1 (450/month, 40/day), 12 per client per day. `scripts/record_railradar.py` records fixtures (each path = 1 call).
- Environment: `FOGLINK_MEDIA_BUCKET`, `FOGLINK_NIGHTWATCH_ARN`, `FOGLINK_VAPID_SUBJECT`, SSM `vapid-private-key`.
- Local: without a media bucket, speech is cached in `.local/`; voice needs the bucket. Without a state machine,
  run a check with `uv run python -m foglink.v2.nightwatch check <id>`.

## Watch my trip (v1 email watch, off by default)

`POST /api/watch` `{ trip: { legs, transferMinutes? }, email, lang? }` stores the trip and emails a confirmation link;
nothing else is sent until the address owner confirms (`POST /api/watch/{id}/confirm` `{ token }`). The trip is then
re-assessed on a cadence that tightens as departure approaches (every 6 h while more than 24 h away, hourly within
24 h, every 15 min within 6 h or while a leg is under way) and an email goes out when the headline verdict changes, an
action's deadline comes within its warning window, or fog or dense fog appears at a leg's departure or arrival. Every
email has a stop link; `GET` and `DELETE /api/watch/{id}` take the token in the `X-Watch-Token` header. The watch ends
2 h after the last scheduled arrival.

Privacy and abuse controls: the address is encrypted with AES-GCM (key `FOGLINK_WATCH_KEY`, the watch id as associated
data) and capped by an HMAC of the lowercased address (key `FOGLINK_WATCH_HMAC_KEY`); it is never logged, never in a
key, schedule name or response. Only legs are stored (no names or fares), with a TTL a day after the trip (24 h for an
unconfirmed watch). Tokens are random 32-byte values stored as SHA-256 hashes. Caps, counted before sending and
failing closed: 3 live watches and 3 confirmation emails a day per address, 5 watches a day per client, 10 alerts a
day per watch, 50 confirmation emails and 300 emails a day in total.

Watches are only for trips that start within 14 days, use real train or flight numbers, have legs in order and last
at most 4 days; the confirmation email shows only codes, numbers and times. A request for an address that is already
at its cap gets the same 202 answer and no email, so the answer reveals nothing about the address. A stop wins over a
check that is running at the same moment. Watch checks share one small allowance of the paid live sources, so they
cannot use up what travellers on the site need.

Known limits: one actor with many addresses (for example a large IPv6 block) can still fill the global cap of 50
confirmation emails a day, which stops new watches for everyone until the next UTC day; a challenge on the web form
(for example a CAPTCHA) is the remedy for a public launch. On AWS, if a check fails outside the assessment (a database
or scheduler error) and the scheduler's two retries also fail, that one-off schedule is gone and the watch stops being
checked; an alarm on watcher errors is in the stack.

Locally it runs with no AWS: emails are written to `backend/.local/outbox/*.json`, checks are run with
`uv run python -m foglink.watch run-due`, and keys are generated once into `backend/.local/watch-keys.json`. On AWS:
SES (`FOGLINK_MAIL_MODE=ses`, `FOGLINK_MAIL_SENDER`), one EventBridge Scheduler `at()` schedule per watch
(`FOGLINK_WATCH_SCHEDULER=eventbridge`, `FOGLINK_WATCH_SCHEDULE_GROUP`, `FOGLINK_WATCH_TARGET_ARN`,
`FOGLINK_WATCH_ROLE_ARN`), its own table (`FOGLINK_WATCH_TABLE`) and keys from SSM. Links point at
`FOGLINK_PUBLIC_BASE_URL` (default `http://localhost:5173`), whose `/watch/confirm` and `/watch/stop` pages call the API.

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
Per client and minute, by route group (`api/guard.py`), counted under a salted, daily-rotated hash of the address
(one IPv4 address or one IPv6 /64 is one client; never a global count, so one visitor over a limit does not affect
anyone else):

| Group | Routes | Per minute |
|---|---|---|
| read | everything not below: plan, fog, lookup, pulse, airports, examples, rules, sources, health, climatology | 240 |
| assess | `POST /api/trip/assess` (can reach RailRadar or AeroDataBox; their quotas are also held by cache and budgets) | 120 |
| text | `POST /api/ticket/parse`, `POST /api/explain` (text model) | 20 |
| watch | `/api/watch` and below | 20 |
| all groups together | | 300 |
| preview | link previews with the server's secret header; no total | 300 |

Plan, fog and lookup are reads: static data plus airport weather cached 5 minutes per airport. The 300 total is
5 requests/s, a fifth of the stage-wide API Gateway throttle (25/s, burst 50) on AWS.

**Text model, v2 reader.** With `BEDROCK_MODEL_ID` set, `v2/textread.py` sends the text (personal details already
removed, at most 4,000 characters) to the model and validates every field of its JSON; any doubt, timeout or a used-up
token allowance (1,000,000 a day and 12,000,000 a month shared, 20,000 per visitor, counted like the RailRadar allowance) gives the rule parser's
reading. `readBy` says which reader answered. Input text is never logged.

**Trip conversation.** `POST /api/v2/chat` (`v2/chat.py`) with `BEDROCK_CHAT_MODEL_ID` (Amazon Ergo through the global
inference profile), falling back to `BEDROCK_CHAT_FALLBACK_MODEL_ID` (Nova Pro), then to replies built by code. Code
reads the question and runs every check; the model writes the reply from a code-written brief of all trips plus this
turn's new facts, and its reply is kept only when grounded in them and keeping every number of the must-say sentences.
Privacy: the global profile can route a request to a region outside Asia-Pacific; names, PNRs, booking references,
phone numbers and emails are removed before any text leaves the function. Code answers the common taps at once
(options, re-checks, rules, fog, time at a change, which trip is riskier, refusals); the model answers open questions
and "why / should I / what would you" questions. A reply whose numbers, times, train or flight numbers or station codes
are not in the brief or this turn's facts is replaced by the code-built one (`readBy: "rules"`). Ergo gets 7 s; on a
timeout the code reply is sent at once, and Nova Pro is tried only when Ergo errors. Constants: 12 turns of 600
characters; 80,000 tokens per visitor per day (an Ergo turn uses about 2,000) inside the shared 1,000,000 daily cap (12,000,000 a month)
(UTC day). When a cap is reached the reply says `capReached: "visitor"` or `"daily"`.

**Text model (v1).** Off unless both `FOGLINK_V1_TEXT_MODEL=1` and `BEDROCK_MODEL_ID` are set; the deployed stack does
not set the switch, so `/api/ticket/parse` and `/api/explain` answer from rules only. Pasted text is data. Only lines with journey facts (times,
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
- The learned fog probability model did not pass its held-out gate (see `data/FOG_MODEL_RESULT.md`), so the API has
  no probability field and no model endpoint. `engine/fogmodel.py` (evaluator), `engine/fogfeatures.py` (features)
  and `record_history` in `adapters/aviationweather.py` (rolling report history) stay as tested, unused modules;
  the weather job does not fetch history. aviationweather.gov returns at most 400 rows and about 7 days back.

## Not verified

Checked on the deployed stack (19 Dec 2026): RailRadar with a key (schedule, live run, delay history, station board),
the weather job for 91 airports, the report backfill, Polly in both voices, Textract on a one-page PDF ticket,
Transcribe on a real Hindi clip, a night-watch execution (check, then wait), stopping a watch, receiver share,
station search. Still not checked:

- Web Push delivered to a real browser, and a night watch running to its end.
- AeroDataBox with a key: its adapter follows the published spec, and its recorded responses are written by hand
  to the spec's field names (the spec has no example).
- The v1 text-model client (Bedrock Converse): never called; not deployed.
- Ticket layouts in the tests are realistic but invented; real tickets vary.
