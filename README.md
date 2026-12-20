<p align="center">
  <img src="docs/img/logo.svg" alt="Fog Link mark: a lamp cut by bands of fog" width="84">
</p>

<h1 align="center">Fog Link</h1>

<p align="center"><strong>Will your trip go to plan?</strong></p>

<p align="center">
  On a foggy winter night in North India, trains run hours late, some are cancelled, connections break,<br>
  and people find out on the platform. Fog Link takes your whole plan in whatever form you have it and<br>
  checks every leg: will it run, how late, will your changes hold, when to leave, and what to do if it goes wrong.
</p>

<p align="center">
  <a href="https://dacitsi7v1fok.cloudfront.net"><strong>Live app</strong></a>
  &nbsp;·&nbsp;
  <a href="https://dacitsi7v1fok.cloudfront.net/how/">How it works</a>
  &nbsp;·&nbsp;
  <a href="#architecture">Architecture</a>
  &nbsp;·&nbsp;
  <a href="#run-it-locally">Run it locally</a>
</p>

<p align="center">
  <a href="https://dacitsi7v1fok.cloudfront.net">
    <img src="docs/img/answer-desktop.jpg" alt="The answer page: the trip verdict in one sentence, one line per question on the left, the journey board in the middle and the conversation on the right" width="100%">
  </a>
</p>

Try it: https://dacitsi7v1fok.cloudfront.net. It answers in English or Hindi, reads the answer aloud, and
keeps watching through the night. There is no sign-in.

Built for Winter Hacks (17 to 20 December 2026), on AWS.

## Contents

- [Who it is for](#who-it-is-for)
- [What it does, in one example](#what-it-does-in-one-example)
- [Everything it does](#everything-it-does)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Honest numbers](#honest-numbers)
- [Run it locally](#run-it-locally)
- [Deploy](#deploy)
- [Repository layout](#repository-layout)
- [Data and credits](#data-and-credits)
- [Limits](#limits)
- [Privacy](#privacy)
- [Licence](#licence)

## Who it is for

Anyone travelling by train or flight across North and East India between December and February: the person
planning a nine-day trip weeks ahead, the person at home the evening before deciding whether to go, and the
person waiting at the other end, who gets their own answer from a shared link.

Why this season: on Northern Railway, across the winters of 2021-22 to 2025-26, 12.1% of Mail/Express
trains lost punctuality and 2.7% were cancelled because of fog (Lok Sabha Starred Question 165, answered
11 February 2026).

## What it does, in one example

The start page has a sample called "Nine days, two flights and two trains". It is a pasted itinerary:
Chennai to Chandigarh by two flights and a train on 9 January, a train on the 15th, two flights on the 17th. Everything below is what the live app says about it.

**1. It reads the plan and asks before checking.** "3 trips, 6 legs. Is this right?" Each trip is checked
on its own.

**2. It leads with a verdict on the trip**, one sentence with its evidence:

> One serious risk on this trip: 11905 was cancelled on 3 of its last 14 recorded runs.

**3. It answers the questions a traveller has**, one line each:

| Question | Answer for trip 1 |
|---|---|
| Will it run? | High risk: see the verdict |
| How late? | 11905: usually about 25 min late at Chandigarh Railway Station; worst recorded 256 min |
| Will my changes hold? | Bengaluru is tight: 15 min to spare. Agra is safe: 4 h 20 min |
| When do I arrive? | Chandigarh Railway Station between 3:13 am and 4:58 am, Sun 10 Jan |
| When do I leave? | Leave home by 6:55 am |
| Fog? | Fog is unusual on this route at these hours |

Every line carries a label (history, estimate, timetable, live), and the journey board names the weakest
link: the change at Bengaluru, "missed if 6E 6815 is over 15 min late".

**4. It suggests a better option and states both sides.** For the tight change it finds an earlier
flight, 6E 6081 at 7:10 am:

> The change at Bengaluru becomes safe: 2 h 10 min to spare (2 h 55 min between flights), from 15 min to
> spare. Leave home 1 h 45 min earlier.

Better: change time. Worse: leave earlier. "Seats and fares not checked."

**5. You can talk it through.** Ask "What if 11905 is cancelled?" and the reply gives the refund rule with
its source (IRCTC refund rules), then says "No better option found", lists the trains from Agra
towards Chandigarh that evening, and says what would open up a choice: leaving Agra earlier or the next morning.
Each reply is marked as written by the model or by the checker.

**6. One tap switches the plan.** "Check this instead" re-checks the whole trip with the suggested option
and can switch the plan to it.

<p align="center">
  <img src="docs/img/options-desktop.jpg" alt="Lower on the answer page: the recommended move, the better option with what gets better and worse, the recorded runs of train 11905, and the conversation" width="100%">
</p>

| The answer on a phone | The same answer in Hindi | Talking it through |
|:---:|:---:|:---:|
| <img src="docs/img/answer-phone.jpg" width="260" alt="The trip verdict on a phone, then one line per question"> | <img src="docs/img/answer-phone-hi.jpg" width="260" alt="The same answer page in Hindi"> | <img src="docs/img/chat-phone.jpg" width="260" alt="The conversation on a phone: the refund rule with its source and the trains that were checked"> |

| Start: paste, upload, speak or search | Confirm: what the app understood |
|:---:|:---:|
| <img src="docs/img/start-desktop.jpg" width="430" alt="The start page with the plan box, three samples and tonight's fog"> | <img src="docs/img/confirm-desktop.jpg" width="430" alt="The confirm screen: three trips and six legs read from a pasted itinerary"> |

## Everything it does

- **Takes the plan any way you have it.** Upload a ticket photo or PDF, paste a booking message or a whole
  itinerary, hold to speak in Hindi or English, or search for a train. Casual text works too ("kal subah
  12230 se Moradabad se Lucknow, 10 baje exam hai"). A plan with several trips over several days is split
  into trips and each is checked on its own.
- **Says how often, as counts.** "Late on 47 of 90 recorded runs", "fog on about 3 mornings in 10". Never
  a bare percentage and never a made-up score. Flights get fog odds at both ends and whether the airport
  can land aircraft in very low visibility; they do not get a delay percentage, because no official source
  publishes one.
- **Shows the whole journey as a board**, door to door. Every time is a range. Each change is marked safe,
  tight or missed, with the minutes of lateness it can absorb, and the weakest link is named.
- **Recommends one move**, chosen by a small rule table: leave as planned, wait at home, leave by a time,
  fix a change that will not hold, claim a refund while it is still open, or rebook. It adds what to check
  before setting out and what you are owed if it fails. The rules come from the railway's refund rules and
  the aviation regulator's passenger charter, with the source printed beside each.
- **Suggests better options, with both sides stated.** For a risky leg or a tight change it looks for a
  steadier train, a route with one change, or an earlier or later flight, and says what is better and what
  is worse. When nothing better exists it says so and lists what it checked. Seats and fares are not
  checked.
- **Lets you talk it through.** "Ask about this trip" answers questions in English, Hindi or a mix of the
  two: what if my first flight is late, is there a safer train, how long do I have in Agra, what am I owed
  if it is cancelled.
- **Shows fog along the route**, stop by stop, from the nearest airport that has reported in the last three
  hours, with the distance stated. When no airport within 120 km is reporting, it says so.
- **Speaks the answer** in Hindi and Indian English.
- **Keeps watching.** One tap starts a night watch that rechecks the trip and sends a browser notification
  when the answer changes.
- **Gives the person meeting you their own page**: when to leave to be there, the arrival range, and the
  trip's main risk.
- **Says nothing rather than guess.** If a leg cannot be read, it says which one and why, with a one-tap
  fix when you named the wrong station of the right city.
- **Publishes its own track record**, misses included (see [Honest numbers](#honest-numbers)).

Other pages: fog tonight across the cities, tonight's late trains at any station, what to do when a trip
breaks, and [how it works](https://dacitsi7v1fok.cloudfront.net/how/).

## How it works

<p align="center">
  <a href="https://dacitsi7v1fok.cloudfront.net/how/">
    <img src="docs/img/how-desktop.jpg" alt="The How it works page: six steps, Reads, Looks up, Decides, Suggests, Talks, Tells" width="100%">
  </a>
</p>

| Step | What happens | Who does it |
|---|---|---|
| **Reads** | A ticket photo or PDF, a Hindi or English voice note, or pasted text, even a whole itinerary, becomes a list of legs | Amazon Textract, Amazon Transcribe, Amazon Nova Lite on Amazon Bedrock, then code checks every field |
| **Looks up** | Each train's recorded runs and live position, flight schedules, airport fog, and the official rules | Code, from the sources in [Data and credits](#data-and-credits) |
| **Decides** | The verdict, how late, whether changes hold, when to leave and one move | Plain code, never a model |
| **Suggests** | For a risky leg or a tight change, a steadier way, with what gets better and worse | Plain code |
| **Talks** | Questions about the trip in English, Hindi or a mix | Code answers common questions; Amazon Ergo, with Amazon Nova Pro as fallback, words open ones; code checks every reply |
| **Tells** | The answer page, a spoken answer, a link for whoever meets you, and a watch for changes | Amazon Polly, AWS Step Functions, web push |

### Models read and talk. Plain code decides.

Every verdict, time, risk level, deadline and recommendation is computed by ordinary code with named
constants. A text model is used in two places only, and both are fenced in by code.

- **Reading the plan.** Free text is read by a text model (Amazon Nova Lite on Amazon Bedrock) into a list
  of legs. Names, PNR numbers, phone numbers and email addresses are removed before the text reaches the
  model. Code then checks every field: number formats, real dates, station and airport codes against the
  data, and a time is kept only if the text itself writes it. If the model fails, is slow, returns
  something invalid or the daily allowance is used up, a rule-based reader answers instead. The confirm
  screen says which reader was used and always asks before checking.
- **The conversation.** Common questions (options, a re-check, the refund rule, fog, time at a change,
  which day is riskier) are answered by code at once. Open questions go to a text model (Amazon Ergo on
  Amazon Bedrock, with Amazon Nova Pro as a fallback) that is given a brief of the trip written by code and
  may use only the facts in it.
- **The check on every model reply.** Every number, time, train or flight number and place in the reply
  must come from that brief, and required facts must survive unchanged. Otherwise the code-written answer
  is sent instead. Option cards, re-checks and plan switches are always code. Each reply says whether the
  model or the checker wrote it.

### How each answer is computed

- **Will it run, and how late** come from each train's recorded runs at your stop: how many were on time,
  the mean and worst lateness, and how many were cancelled or diverted. On the night, the train's live
  delay replaces the history.
- **Train time at your stop** = the live delay now, plus how much that train usually loses between where
  it is and your stop, as a range. The range widens when fog is observed or forecast on the remaining
  route, and when that train's recorded runs vary widely at the stop. The constants are named, returned
  with every answer and labelled as estimates.
- **Changes** compare the latest plausible arrival with the earliest plausible departure, less the time to
  get across (stated, including between an airport and a station in the same city).
- **Risk levels** (low, medium, high) are fixed thresholds on those counts, listed on the How it works
  page.
- **Leave-home time** = the earliest plausible departure, minus your travel time, minus a platform margin.
  It never tells you to arrive after the train could leave.
- **Better options** come from the timetable between the same stations, one-change routes through the
  nearest big junction, each train's recorded runs, and the published flight schedule. A replacement must
  fit the plan around it: it cannot leave before you can be at the station, and a change must hold through
  the first train's usual lateness.
- **Fog odds for a morning hour** come from a gradient-boosted model at five airports (Delhi, Lucknow,
  Amritsar, Patna, Gaya) and from eleven winters of hour-by-hour history everywhere else. An official
  forecast or a live report of fog replaces the odds. The page always says which method is in use.
- **Every number carries a label**: live, forecast, history, estimate, timetable or sample. Sample data is
  never shown as live.

## Architecture

Everything runs on AWS in Mumbai (ap-south-1), defined in code with the AWS CDK and deployed as one stack.

```mermaid
flowchart LR
  browser([Browser])

  subgraph g1 [Site]
    cf[Amazon CloudFront<br/>HTTPS, security headers,<br/>router function]
    site[(Amazon S3<br/>private site bucket)]
  end

  subgraph g2 [Request path]
    apigw[Amazon API Gateway<br/>HTTP API, throttled]
    api[AWS Lambda<br/>API function]
  end

  subgraph g3 [Reading, talking, speaking]
    bedrock[Amazon Bedrock<br/>Nova Lite reads<br/>Ergo and Nova Pro talk]
    textract[Amazon Textract<br/>ticket photos, PDFs]
    transcribe[Amazon Transcribe<br/>Hindi, English voice]
    polly[Amazon Polly<br/>spoken answer]
  end

  subgraph g4 [State]
    ddb[(Amazon DynamoDB<br/>one table)]
    media[(Amazon S3<br/>private media bucket)]
    ssm[AWS Systems Manager<br/>Parameter Store]
  end

  subgraph g5 [Scheduled]
    scheduler[Amazon EventBridge<br/>Scheduler]
    weather[AWS Lambda<br/>weather job]
  end

  subgraph g6 [Night watch]
    sfn[AWS Step Functions<br/>one run per watched trip]
    check[AWS Lambda<br/>night watch check]
  end

  outside[Outside data<br/>RailRadar, AeroDataBox]
  awc[aviationweather.gov]
  push([Browser push service])

  browser -->|HTTPS| cf --> site
  browser -->|HTTPS /api, CORS| apigw --> api
  api <--> ddb
  api --> bedrock
  api --> textract
  api --> transcribe
  api --> polly
  api --> media
  api -.->|keys| ssm
  api -->|cached, capped| outside
  api -->|start, stop| sfn
  scheduler -->|every 5 min| weather
  scheduler -->|every 5 min, warm-up| api
  weather --> awc
  weather --> ddb
  sfn -->|check, wait, check again| check
  check --> ddb
  check -.->|keys| ssm
  check -->|web push when the answer changes| push
```

Nothing on the request path waits on a slow outside source: airport weather comes from the stored copy the
weather job keeps, and train data is cached and capped. More diagrams (ways in, speech, the night watch
state machine, allowances) are in [docs/architecture.md](docs/architecture.md).

### Where each AWS service fits

| Service | What it does here |
|---|---|
| Amazon CloudFront | Serves the site worldwide over HTTPS, with security headers |
| Amazon S3 | Private buckets: the site's files, voice clips (deleted within a day), cached speech (seven days) |
| Amazon API Gateway (HTTP API) | The public `/api` routes, with throttling |
| AWS Lambda | The API, the weather refresh job, the night-watch check (Python 3.12 on arm64) |
| Amazon DynamoDB | Caches, allowance counters, watches, share links, track record, weather history |
| Amazon EventBridge Scheduler | Refreshes weather for 91 airports every five minutes; keeps the API warm |
| AWS Step Functions | The night watch: one run per watched trip (check, wait, check again, stop) |
| Amazon Bedrock (Amazon Nova Lite, Amazon Ergo, Amazon Nova Pro) | Nova Lite reads pasted text, itineraries, voice transcripts and ticket text into trip legs. Ergo, with Nova Pro as fallback, words the answers to open questions in the trip conversation from a brief written by code. No model decides anything |
| Amazon Textract | Reads uploaded ticket photos and PDFs |
| Amazon Transcribe | Turns a short Hindi or English voice clip into text |
| Amazon Polly | Speaks the answer in Hindi and Indian English (neural voice Kajal) |
| AWS Systems Manager Parameter Store | API keys and the push signing key, encrypted |
| Amazon CloudWatch Logs | Logs, including where the time went for any slow request |
| AWS IAM | One least-privilege role per function |
| AWS CDK | The whole stack as TypeScript in [`infra/`](infra/), with tests on the synthesized template |

Take any of Textract, Transcribe, Polly or Step Functions away and a feature stops working: ticket upload,
voice input, the spoken answer, or the night watch. Take Bedrock away and casual text is read less well and
the conversation answers only the questions code can answer on its own.

## Honest numbers

**Arrival times: one run checked so far, and it was a miss.**

| Train | Where and when | The app's latest time | What happened | Result |
|---|---|---|---|---|
| 12230 | Lucknow, 20 December 2026 | 7:44 am | Arrived 8:15 am | Miss, 31 minutes outside the range |

After that miss the latest-time bound was widened using each train's own recorded runs (a quarter of the
gap between its worst and mean lateness at the stop, capped at 60 minutes). The miss stays on the track
record page, and the page says the bound was changed after seeing it. One run is far too few to claim
anything about accuracy.

**The fog model: useful at some airports, not at others, and it says so.**

- Trained on ten winters (2015-16 to 2024-25) of hourly airport reports; the 2025-26 winter was held out
  and scored once. For visibility under 550 m, forecast at 6 pm for the next morning, it beat hour-of-day
  history with a Brier skill of 0.349 (95% interval 0.266 to 0.433).
- It **failed its own ship test**, which was fixed before scoring: one of the main airports (Jaipur) did not
  clear the bar. So it runs only where it passed, and the track record page says that choosing those
  airports after seeing the result makes their held-out numbers optimistic.
- A cleaner check on mornings it had never seen, 1 to 18 December 2026:

| Airport | Result |
|---|---|
| Amritsar | Clearly better than history (skill 0.53, 12 fog mornings) |
| Gaya | No better than history; it missed all five fog mornings at the display threshold |
| Delhi, Lucknow, Patna | Too few fog mornings to say |

Details: [data/FOG_MODEL_RESULT.md](data/FOG_MODEL_RESULT.md) and
[data/FORWARD_TEST.md](data/FORWARD_TEST.md).

## Run it locally

You need [uv](https://docs.astral.sh/uv/) (Python 3.12 or newer), Node.js with pnpm, and npm for the
infrastructure tests. The backend runs with no keys and no cloud access; live sources switch on with keys.

```bash
# backend: http://localhost:8787/api
cd backend && uv sync && uv run foglink

# web: http://localhost:5173  (/api is proxied to the backend on port 8787)
cd web && pnpm install && pnpm dev
```

Keys go in a `.env` file at the repository root, copied from `.env.example`:

| Setting | What it turns on |
|---|---|
| `RAILRADAR_API_KEY` | Live train status. Empty: timetable and history, labelled |
| `AERODATABOX_RAPIDAPI_KEY` | Live flight boards. Empty: the published schedule, labelled |
| `BEDROCK_MODEL_ID` | The text-model reader. Empty: the rule-based reader |
| `BEDROCK_CHAT_MODEL_ID`, `BEDROCK_CHAT_FALLBACK_MODEL_ID` | Model-worded open answers. Empty: code-only answers |
| `FOGLINK_STORE` | `local` or `dynamodb` |

Tests and checks:

```bash
cd backend && uv run pytest                              # all tests, no network
cd backend && uv run ruff check src tests && uv run mypy
cd web && pnpm typecheck && pnpm test
cd infra && npm ci && npm test && npm run typecheck      # assertions on the synthesized template, no AWS calls
```

Each part has its own README with details and gotchas: [backend](backend/README.md),
[web](web/README.md), [infra](infra/README.md), [contracts](contracts/README.md).

## Deploy

One CDK stack named `FogLink`. The short version, with placeholders; the full steps, the IAM tables and
what was and was not verified are in [infra/README.md](infra/README.md).

```bash
cd infra && npm ci
npx cdk bootstrap aws://<ACCOUNT_ID>/ap-south-1          # once per account and region

# API keys and the push signing key go into Parameter Store as SecureString values, never into the repository:
#   /foglink/railradar-api-key   /foglink/aerodatabox-rapidapi-key   /foglink/vapid-private-key

npx cdk deploy \
  -c corsOrigins="https://<distribution-domain>,http://localhost:5173" \
  -c vapidSubject=mailto:<contact> \
  -c bedrockModelId=apac.amazon.nova-lite-v1:0 \
  -c bedrockChatModelId=global.amazon.ergo-1.0 \
  -c bedrockChatFallbackModelId=apac.amazon.nova-pro-v1:0
```

Publishing the site is separate from `cdk deploy`: build the static export against the deployed API, sync
it to the site bucket, and invalidate CloudFront.

```bash
(cd web && NEXT_PUBLIC_API_BASE="<ApiUrl output>" pnpm build)
aws s3 sync web/out "s3://<SiteBucketName output>" --delete --exclude "*" --include "_next/static/*" --cache-control "public, max-age=31536000, immutable"
aws s3 sync web/out "s3://<SiteBucketName output>" --delete --exclude "_next/static/*" --cache-control "no-cache"
aws cloudfront create-invalidation --distribution-id "<DistributionId output>" --paths "/*"
```

The site's CloudFront domain is known only after the first deploy, so deploy once more with it in
`corsOrigins`.

## Repository layout

```text
contracts/   shared API types and data file shapes
data/        scripts that build the static datasets, the fog model and its evaluation, and their output
backend/     the engine, API, parsers and live data adapters (Python, FastAPI)
infra/       the AWS stack (AWS CDK, TypeScript)
web/         the app (Next.js, static export)
docs/        architecture and screenshots
```

## Data and credits

- Train data: RailRadar (railradar.in), not affiliated with Indian Railways
- Weather observations and forecasts: NOAA/NWS Aviation Weather Center
- Fog history: Iowa Environmental Mesonet of Iowa State University
- Flight data by AeroDataBox
- Flight schedule and on-time figures: Directorate General of Civil Aviation
- Flight rules: DGCA Civil Aviation Requirements, Section 3, Series M, Part IV
- Train rules: IRCTC refund rules
- Station locations and Hindi names: © OpenStreetMap contributors (ODbL)
- Station codes, positions and stops (2016): datameet/railways (CC0)
- Airport locations: OurAirports (public domain)
- State boundaries: Natural Earth (public domain)
- Railway and aviation ministry releases: Press Information Bureau, Government of India
- Aircraft positions, for the optional live pulse (off by default): adsb.fi (https://adsb.fi)
- Typefaces: Wix Madefor Display and Text, and Anek Devanagari (SIL Open Font License 1.1)
- Fog background shaders: Paper Shaders, `@paper-design/shaders-react` (Apache License 2.0)

The full list, with links and dates, is in [`data/out/sources.json`](data/out/sources.json) and is printed
in the app beside the figures it supports. No website is scraped.

## Limits

- Every time and risk is an estimate from past runs, live reports and forecasts. They are shown as ranges
  and counts and rechecked; they will sometimes be wrong, and the track record shows when.
- "Recorded runs" are the runs the train data source has on record. It does not publish the exact period
  they cover or its definition of on time, so the app says "recorded runs" and nothing more precise.
- Flights: no per-flight delay or cancellation history. Live flight boards cover only Delhi, Mumbai and
  Bengaluru; other airports use the published schedule plus fog. The app does not know whether a given
  aircraft and crew are approved for low-visibility landings.
- Fog is measured at airports, not stations. Many stations have no reporting airport within 120 km, and
  those stops say "no fog reading near this station".
- Live train data opens a few days before a run and comes from a small monthly allowance, shared by all
  visitors and capped per visitor and per day. When it runs out the app says so and falls back to the
  timetable and history, labelled.
- The reader can misread unusual text, with the model or with rules. The app always shows what it
  understood and asks before checking.
- The conversation's open answers are worded by a model. The checks catch invented numbers and names, not
  every poor choice of words, and a reply can take up to about ten seconds. Text models share an
  allowance of 1,000,000 tokens a day, with a share per visitor; past it, code answers alone and says so.
- Better options are timetable and recorded-run facts, not availability. Seats and fares are not checked.
  For trips more than a few days away, train options are looked up nearer the day.
- Alerts are browser notifications. There are no SMS messages or phone calls.
- Some refund points are not settled between official sources; the app marks them and says to confirm with
  the railway.
- English and Hindi only. Train names are shown in English.

## Privacy

- There is no sign-in.
- Names, PNR numbers, booking references, phone numbers and email addresses are removed from pasted text,
  tickets and voice clips before anything is kept, and are never returned, stored or logged.
- Text sent to a text model has names, PNR numbers, phone numbers and email addresses removed first. The
  conversation model runs on a global routing profile, so that text can be processed outside Asia-Pacific.
- Conversations are not stored: the page keeps the thread in memory and it is gone when the page closes.
- Uploaded files are read and discarded. Voice clips are deleted after reading.

## Licence

Code: MIT, see [LICENSE](LICENSE). The datasets in `data/out/` keep the licences of their sources, listed
in `data/out/sources.json` (station locations and Hindi names are © OpenStreetMap contributors, ODbL).
