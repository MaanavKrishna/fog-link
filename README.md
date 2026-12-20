<img src="docs/img/logo.svg" alt="Fog Link mark: a lamp cut by bands of fog" width="72">

# Fog Link

**Will your trip go to plan?** On a foggy winter night in North India, trains run hours late, some are
cancelled, connections break, and people find out on the platform. Fog Link takes your whole plan in
whatever form you have it and checks every leg: will it run, how late, will your changes hold, when you
arrive, when to leave, and what to do if it goes wrong. It answers in English or Hindi, reads the answer
aloud, and keeps watching through the night.

Try it: https://dacitsi7v1fok.cloudfront.net

Built for Winter Hacks (17 to 20 December 2026).

| The answer on a phone | The confirm screen |
|---|---|
| <img src="docs/img/answer-phone.png" width="300" alt="The trip verdict, then one line per question"> | <img src="docs/img/confirm-phone.png" width="300" alt="What the app understood from a Hindi-English sentence"> |

![The answer on a wide screen: verdict and answers on the left, risks and the journey board on the right](docs/img/answer-desktop.png)

## Who it is for

Anyone travelling by train or flight across North and East India between December and February: the person
planning a nine-day trip weeks ahead, the person at home the evening before deciding whether to go, and the
person waiting at the other end, who gets their own answer from a shared link.

Why this season: on Northern Railway, across the winters of 2021-22 to 2025-26, 12.1% of Mail/Express
trains lost punctuality and 2.7% were cancelled because of fog (Lok Sabha Starred Question 165, answered
11 February 2026).

## What it does

- **Takes the plan any way you have it.** Upload a ticket photo or PDF, paste a booking message or a whole
  itinerary, hold to speak in Hindi or English, or search for a train. Casual text works too ("kal subah
  12230 se Moradabad se Lucknow, 10 baje exam hai"). A plan with several trips over several days is split
  into trips and each is checked on its own.
- **Leads with a verdict on the trip**, in one sentence with its evidence: "One serious risk on this trip:
  11905 was cancelled on 3 of its last 14 recorded runs."
- **Answers the questions a traveller has**, one line each: Will it run? How late? Will my changes hold?
  When do I arrive? When do I leave? Fog?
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
  is worse ("The change at Bengaluru becomes 2 h 55 min, from 1 h. Leave home 1 h 45 min earlier."). When
  nothing better exists it says so and lists what it checked. Seats and fares are not checked.
- **Lets you talk it through.** "Ask about this trip" answers questions in English, Hindi or a mix of the
  two: what if my first flight is late, is there a safer train, how long do I have in Agra, what am I owed
  if it is cancelled. One tap re-checks the whole trip with a suggested option and can switch the plan to
  it.
- **Shows fog along the route**, stop by stop, from the nearest airport that has reported in the last three
  hours, with the distance stated. When no airport within 120 km is reporting, it says so.
- **Keeps watching.** One tap starts a night watch that rechecks the trip and sends a browser notification
  when the answer changes.
- **Gives the person meeting you their own page**: when to leave to be there, the arrival range, and the
  trip's main risk.
- **Says nothing rather than guess.** If a leg cannot be read, it says which one and why, with a one-tap
  fix when you named the wrong station of the right city.
- **Publishes its own track record**, misses included (see below).

Other pages: fog tonight across the cities, tonight's late trains at any station, what to do when a trip
breaks, and how it works.

## How it decides

A text model reads; plain code decides. Every verdict, time, risk level, deadline and recommendation is
computed by ordinary code with named constants.

- **Reading the plan.** Free text is read by a text model (Amazon Nova Lite on Amazon Bedrock) into a list
  of legs. Names, PNR numbers, phone numbers and email addresses are removed before the text reaches the
  model. Code then checks every field: number formats, real dates, station and airport codes against the
  data, and a time is kept only if the text itself writes it. If the model fails, is slow, returns
  something invalid or the daily allowance is used up, a rule-based reader answers instead. The confirm
  screen says which reader was used and always asks before checking.
- **The conversation.** Common questions (options, a re-check, the refund rule, fog, time at a change,
  which day is riskier) are answered by code at once. Open questions go to a text model (Amazon Ergo on
  Amazon Bedrock, with Amazon Nova Pro as a fallback) that is given a brief of the trip written by code and
  may use only the facts in it. Code then checks the reply: every number, time, train or flight number and
  place must come from that brief, and required facts must survive unchanged; otherwise the code-written
  answer is sent instead. Option cards, re-checks and plan switches are always code. Each reply says
  whether the model or the checker wrote it.
- **Better options** come from the timetable between the same stations, one-change routes through the
  nearest big junction, each train's recorded runs, and the published flight schedule. A replacement must
  fit the plan around it: it cannot leave before you can be at the station, and a change must hold through
  the first train's usual lateness.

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
- **Fog odds for a morning hour** come from a gradient-boosted model at five airports (Delhi, Lucknow,
  Amritsar, Patna, Gaya) and from eleven winters of hour-by-hour history everywhere else. An official
  forecast or a live report of fog replaces the odds. The page always says which method is in use.
- **Every number carries a label**: live, forecast, history, estimate, timetable or sample. Sample data is
  never shown as live.

### Honest numbers

Arrival times, so far: one train run has been checked against what happened, and it was a miss. For 12230
at Lucknow on 20 December 2026 the app's latest time was 7:44 am and the train came at 8:15 am, 31 minutes
outside the range. After that miss the latest-time bound was widened using each train's own recorded runs
(a quarter of the gap between its worst and mean lateness at the stop, capped at 60 minutes). The miss
stays on the track record page, and the page says the bound was changed after seeing it. One run is far too
few to claim anything about accuracy.

The fog model:

- Trained on ten winters (2015-16 to 2024-25) of hourly airport reports; the 2025-26 winter was held out
  and scored once. For visibility under 550 m, forecast at 6 pm for the next morning, it beat hour-of-day
  history with a Brier skill of 0.349 (95% interval 0.266 to 0.433).
- It **failed its own ship test**, which was fixed before scoring: one of the main airports (Jaipur) did not
  clear the bar. So it runs only where it passed, and the track record page says that choosing those
  airports after seeing the result makes their held-out numbers optimistic.
- A cleaner check on mornings it had never seen, 1 to 18 December 2026: clearly better than history at
  Amritsar (skill 0.53, 12 fog mornings); no better at Gaya, where it missed all five fog mornings at the
  display threshold; too few fog mornings to say at Delhi, Lucknow and Patna.

Details: [data/FOG_MODEL_RESULT.md](data/FOG_MODEL_RESULT.md) and
[data/FORWARD_TEST.md](data/FORWARD_TEST.md).

## Where AWS fits

Everything runs on AWS in Mumbai (ap-south-1), defined in code with the AWS CDK and deployed as one stack.

| Service | What it does here |
|---|---|
| Amazon CloudFront | Serves the site worldwide over HTTPS, with security headers |
| Amazon S3 | Private buckets: the site's files, voice clips (deleted within a day), cached speech (seven days) |
| Amazon API Gateway (HTTP API) | The public `/api` routes, with throttling |
| AWS Lambda | The API, the weather refresh job, the night-watch check |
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

Take any of Textract, Transcribe, Polly or Step Functions away and a feature stops working: ticket upload,
voice input, the spoken answer, or the night watch. Take Bedrock away and casual text is read less well and
the conversation answers only the questions code can answer on its own. Architecture diagrams are in
[docs/architecture.md](docs/architecture.md).

## Privacy

Text sent to a text model has names, PNR numbers, phone numbers and email addresses removed first. The
conversation model runs on a global routing profile, so that text can be processed outside Asia-Pacific.
Conversations are not stored: the page keeps the thread in memory and it is gone when the page closes.

Names, PNR numbers, booking references, phone numbers and email addresses are removed from pasted text,
tickets and voice clips before anything is kept, and are never returned, stored or logged. Uploaded files
are read and discarded. Voice clips are deleted after reading. There is no sign-in.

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
- Better options are timetable and recorded-run facts, not availability. For trips more than a few days
  away, train options are looked up nearer the day.
- Alerts are browser notifications. There are no SMS messages or phone calls.
- Some refund points are not settled between official sources; the app marks them and says to confirm with
  the railway.
- English and Hindi only. Train names are shown in English.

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
- Typefaces: Wix Madefor Display and Text, Anek Devanagari and Anek Latin (SIL Open Font License 1.1)
- Fog background shaders: Paper Shaders, `@paper-design/shaders-react` (Apache License 2.0)

The full list, with links and dates, is in `data/out/sources.json` and is printed in the app beside the
figures it supports. No website is scraped.

## Run it

Each part has its own README with details and gotchas.

```bash
# backend: http://localhost:8787/api  (runs with no keys and no cloud access; live sources switch on with keys)
cd backend && uv sync && uv run foglink

# web: http://localhost:5173
cd web && pnpm install && pnpm dev

# tests
cd backend && uv run pytest
cd web && pnpm typecheck && pnpm test
cd infra && npm ci && npm test
```

Keys go in a `.env` file at the repository root, copied from `.env.example`. Deploying to AWS, and
publishing the site to S3 and CloudFront, is described in [infra/README.md](infra/README.md).

## Layout

- `contracts/` shared API types and data file shapes
- `data/` scripts that build the static datasets, the fog model and its evaluation, and their output
- `backend/` the engine, API, parsers and live data adapters
- `infra/` the AWS stack
- `web/` the app
- `docs/` architecture and screenshots

## Licence

Code: MIT, see [LICENSE](LICENSE). The datasets in `data/out/` keep the licences of their sources, listed
in `data/out/sources.json` (station locations and Hindi names are © OpenStreetMap contributors, ODbL).
