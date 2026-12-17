# Fog Link architecture

Fog Link has three parts: a Next.js web app (`web/`), a Python backend (`backend/`), and static data files built
offline (`data/`). On AWS the backend runs as three Lambda functions defined in `infra/`. On a laptop the same
backend runs as one local server with a SQLite file in place of DynamoDB.

## Request path and scheduled path

```mermaid
flowchart LR
    browser["Browser (web app)"]

    subgraph aws["AWS account"]
        api["HTTP API (API Gateway)<br/>throttle 10/s, burst 20"]
        apiFn["API function<br/>FastAPI via Mangum"]
        table[("DynamoDB cache<br/>caches, budgets, pulse history")]
        ssm["SSM Parameter Store<br/>two SecureString keys"]
        bedrock["Amazon Bedrock<br/>optional text model"]
        sched["EventBridge Scheduler"]
        weatherFn["Weather job<br/>every 5 min"]
        pulseFn["Pulse job<br/>every 1 min"]
        files["data/out/*.json<br/>packaged with the functions"]
        watchTable[("DynamoDB watch table<br/>KMS key, TTL after the trip")]
        watchGroup["Scheduler group FogLink-watch<br/>one at() schedule per watch"]
        watchFn["Watch check function"]
        assess["assess the trip<br/>(same engine as the API)"]
        ses["Amazon SES<br/>confirmation and alert emails"]
    end

    inbox["Traveller's inbox"]

    awc["aviationweather.gov"]
    rail["RailRadar"]
    adb["AeroDataBox"]
    adsb["adsb.fi"]

    browser -->|"GET, POST /api/..."| api --> apiFn
    apiFn <-->|"GetItem, PutItem, UpdateItem"| table
    apiFn -->|"keys, once per container"| ssm
    apiFn -->|"reports and forecasts on a cache miss"| awc
    apiFn -->|"live train status"| rail
    apiFn -->|"Delhi departures board"| adb
    apiFn -.->|"rephrase or fill gaps, only if configured"| bedrock
    apiFn --- files

    sched -->|"rate(5 minutes)"| weatherFn
    sched -->|"rate(1 minute)"| pulseFn
    weatherFn --> awc
    pulseFn --> adsb
    weatherFn --> table
    pulseFn --> table

    apiFn -->|"POST /api/watch: encrypted address, hashed tokens"| watchTable
    apiFn -->|"confirmation email"| ses
    apiFn -->|"after confirm: book next check"| watchGroup
    watchGroup -->|"at(time), deleted after it runs"| watchFn
    watchFn <--> watchTable
    watchFn --> assess
    assess -->|"if something changed"| ses
    watchFn -->|"book next check"| watchGroup
    ses --> inbox
```

"Watch my trip" (the lower part) exists only when the stack is deployed with `watchEnabled`. A traveller leaves an
address for one trip; after they confirm it, the trip is re-assessed at a cadence that tightens as departure nears,
and an email goes out only when the verdict, the fog outlook or a due action changes.

The scheduled jobs keep the cache warm. The weather job refreshes the airport reports and forecasts so API
requests read them from the table. The pulse job takes one adsb.fi snapshot a minute so the airport pulse (landings,
take-offs and holding counted per 15 minutes) fills even when nobody has the page open. Both jobs use the same code
and the same store as the API.
The pulse schedule is created switched off until adsb.fi confirms a public demo is fine (`pulseEnabled`).

## Data sources

| Source | Used for | Limit | How the code keeps to it | Credit line shown |
|---|---|---|---|---|
| aviationweather.gov | Airport reports and forecasts (fog now and next hours) | No key | Cached 5 minutes per airport; failures are cached too, so a failing source is not asked again on every request | Weather observations: NOAA/NWS Aviation Weather Center |
| adsb.fi | Airport pulse | 1 request/s; personal, non-commercial use with a citation | At most one poll a minute per airport and one request a second overall. Aircraft addresses are replaced by a salted hash before storage (pseudonymous keys); no callsign, registration or address is stored or returned. History and salt expire after 3 hours | Aircraft positions: adsb.fi (https://adsb.fi) |
| RailRadar | Live train status | 500 calls/month | Cached 10 minutes per train run; stops at 450 calls in a calendar month; errors count against the budget. Without a key the leg uses the timetable and says so | Train data: RailRadar (railradar.in), not affiliated with Indian Railways |
| AeroDataBox | Delhi departures board | 400 units/month | One board per 12-hour window at 2 units, cached 20 minutes; stops at 400 units a month; never called per flight | Flight data by AeroDataBox |
| Iowa Environmental Mesonet | Past airport reports, for the fog-by-hour history | Static, built offline | Fetched once by `data/build`, stored in `data/out/fog_climatology.json`; never called at run time | Iowa Environmental Mesonet of Iowa State University |
| DGCA files | Flight schedule, monthly on-time figures, flight passenger rules | Static, built offline | Parsed by `data/build` into `data/out`; never called at run time | Schedule: Directorate General of Civil Aviation, Approved Winter Schedule 2026 (Domestic), published 22/10/2026. Approved seasonal plan, not daily operations. / On-time performance: Directorate General of Civil Aviation, monthly domestic traffic reports / Flight rules: DGCA Civil Aviation Requirements Section 3 Series M Part IV, Rev. 4 dated 25 Jan 2023 |

Airport and station locations also come from static files built offline ("Airport locations: OurAirports (public
domain)", "Station locations: © OpenStreetMap contributors (ODbL)"). Every credit line is in
`data/out/sources.json`. Every outside call sends the user agent `foglink-student-project`. Budgets are counted in
the store per calendar month (UTC).

## Trust boundaries

- **Browser input is untrusted.** Request bodies are decoded into the same typed contract classes the responses
  use, and a bad field is rejected with its path (for example `$.legs[0].mode`). Trips are limited to 6 legs,
  times must be ISO 8601 and in order, and pasted ticket text to 5,000 characters. CORS allows only the configured
  web origins, and the HTTP API throttles the whole stage.
- **Outside APIs are untrusted data.** Responses are parsed, not trusted: a body that is not JSON, a failed call,
  or a spent budget becomes a "source unavailable" result, and the app falls back to schedule or history data and
  labels it. Schedule and history data are never shown as live.
- **The text model's output is untrusted.** It is optional and off unless a model id is configured. It may only
  rephrase the plain-language summary or fill gaps in a pasted ticket. A rephrased summary is thrown away unless
  it keeps exactly the same numbers; every ticket value it proposes must be valid and must appear in the message,
  and the result stays marked low confidence. Before the model sees a ticket, PNRs, phone numbers, emails and
  passenger lines are removed. It never decides a rule, score, verdict or deadline.
- **Secrets live in SSM only.** The two API keys are SecureString parameters created by hand, read once per Lambda
  container, never logged and never written to the store. Only the API function may read them. Locally they come
  from an ignored `.env` file.

- **Watch addresses are personal data and handled as such.** The address is encrypted in the app with AES-256-GCM
  (key in SSM, the watch id as authenticated data, so a ciphertext cannot be moved to another watch) and the watch
  table is encrypted again at rest with its own customer managed KMS key. Caps per address use an HMAC of the
  address (a second SSM key), never the address itself; the address is never logged, never part of a key or
  schedule name, and never in an error. Double opt-in: nothing but one confirmation email is sent until the link
  in it is used. Confirm and stop tokens are random and unguessable, stored only as SHA-256 hashes and compared in
  constant time. Unconfirmed watches expire after 24 hours and confirmed ones a day after the last arrival (DynamoDB
  TTL), and stored legs carry no names or fares. Only the API and the watch function can read the keys, the table,
  send mail (from one address, on one SES identity) or manage schedules (only `watch-*` in the watch group).

## Design decisions

**A pure engine.** Everything that produces a number or a verdict (fog bands, the forecast timeline, the exposure
score, connection verdicts, the rules engine, the planner, pulse counts) lives in `backend/src/foglink/engine/` and
uses only the Python standard library: no network, no disk, no AWS. The same code runs in the tests, on a laptop
and in Lambda, so what the tests check is what runs in production. Adapters fetch data; the engine only computes.

**Rules as data, triggers evaluated by code.** Passenger rules (train refunds, flight delay and cancellation rules)
are records in `data/out/rules.json`, each with its source, entitlement, deadline and a machine-readable trigger.
Plain code matches each trigger against live leg status only (a timetable is not evidence) and computes the
deadline from its anchor and offset. Changing a rule means editing data, and every rule shown can be traced to its
source.

**The text model has no authority.** It can make text easier to read and suggest ticket fields, and code checks
everything it returns. With no model configured, or when its answer fails the checks, the template text and the
plain parser are used. The app works the same without it.

**Local first.** The backend runs fully on a laptop with no keys and no cloud access: SQLite as the store and keys
from the environment. On AWS, environment variables select DynamoDB (`FOGLINK_STORE=dynamodb`) and SSM
(`FOGLINK_SSM_PREFIX`). The code path is the same; only the store and the key source change.
