# Fog Link

**When should you leave home?** On a foggy winter night in North India, trains run hours late and people
find out on the platform. Fog Link takes your trip in whatever form you have it, and tells you the real
time to leave home, what will slip along the way, and the one best move. It answers in English or Hindi,
reads the answer aloud, and keeps watching through the night.

Built for Winter Hacks (17 to 20 December 2026).

## Who it is for

Anyone travelling by train or flight across North and East India between December and February, at the
moment that matters: the evening before, at home, deciding when to go. And the person waiting at the other
end, who gets their own "leave at" time from a shared link.

Why this season: on Northern Railway, across the winters of 2021-22 to 2025-26, 12.1% of Mail/Express
trains lost punctuality and 2.7% were cancelled because of fog (Lok Sabha Starred Question 165, answered
11 February 2026).

## What it does

- **Takes the trip any way you have it.** Upload a ticket photo or PDF, paste a booking message, hold to
  speak in Hindi or English, or type a train number. Several legs at once are fine: train, flight, a fixed
  time you must be somewhere, and the minutes from home.
- **Gives one answer: a time.** "Not yet. Leave at 3:40 am", with a range, the temperature outside when a
  nearby airport is reporting, and a spoken version.
- **Shows the whole journey door to door.** Every time is a range. Each handover is marked safe, tight or
  missed, and the weakest link is named first.
- **Shows fog along the route**, stop by stop, from the nearest airport that has reported in the last three
  hours, with the distance stated. When no airport within 120 km is reporting, it says so instead of
  showing a distant number.
- **Recommends one move**, chosen by a small rule table: wait at home, leave by a time, take another train,
  claim a refund while it is still open, or rebook a flight. The rules come from the railway's refund rules
  and the aviation regulator's passenger charter, with the source printed beside each.
- **Keeps watching.** One tap starts a night watch that rechecks the trip and sends a browser notification
  when the leave time moves.
- **Says nothing rather than guess.** If a train cannot be read, the answer is "we cannot give a leave time
  for this trip", with the reason and a one-tap fix when you named the wrong station of the right city.
- **Publishes its own track record.** What it said against what happened, per city, misses included.

Other pages: fog tonight across the cities, tonight's late trains at any station, what you can do when a
trip breaks, and how it works.

## How it decides

Plain code decides every time, verdict, deadline and recommendation. No language model is used anywhere.

- **Train time at your stop** = the train's live delay now, plus how much that train usually loses between
  where it is and your stop, as a range that widens when fog is observed or forecast on the remaining
  route. The widening factors are named constants, returned with every answer and labelled as estimates.
- **Leave-home time** = the earliest plausible departure, minus your travel time, minus a platform margin.
  It never tells you to arrive after the train could leave.
- **Fog odds for a morning hour** come from a gradient-boosted model at five airports (Delhi, Lucknow,
  Amritsar, Patna, Gaya) and from eleven winters of hour-by-hour history everywhere else. An official
  forecast or a live report of fog replaces the odds. The page always says which method is in use.
- **Every number carries a label**: live, forecast, history, estimate, timetable or sample. Sample data is
  never shown as live.

### Honest numbers on the fog model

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

Everything except the web pages runs on AWS in Mumbai (ap-south-1), defined in code with the AWS CDK.

| Service | What it does here |
|---|---|
| Amazon API Gateway (HTTP API) | The public `/api` routes, with throttling |
| AWS Lambda | The API, the weather refresh job, the night-watch check |
| Amazon DynamoDB | Caches, allowance counters, watches, share links, track record, weather history |
| Amazon EventBridge Scheduler | Refreshes weather for 91 airports every five minutes; keeps the API warm |
| AWS Step Functions | The night watch: one run per watched trip (check, wait, check again, stop) |
| Amazon Textract | Reads uploaded ticket photos and PDFs |
| Amazon Transcribe | Turns a short Hindi or English voice clip into text |
| Amazon Polly | Speaks the answer in Hindi and Indian English (neural voice Kajal) |
| Amazon S3 | Private bucket for voice clips (deleted within a day) and cached speech (seven days) |
| AWS Systems Manager Parameter Store | API keys and the push signing key, encrypted |
| Amazon CloudWatch Logs | Logs, including where the time went for any slow request |
| AWS IAM | One least-privilege role per function |

Take any of Textract, Transcribe, Polly or Step Functions away and a feature stops working: ticket upload,
voice input, the spoken answer, or the night watch.

## Privacy

Names, PNR numbers, booking references, phone numbers and email addresses are removed from pasted text,
tickets and voice clips before anything is kept, and are never returned, stored or logged. Uploaded files
are read and discarded. Voice clips are deleted after reading. There is no sign-in.

## Limits

- Leave times are estimates. They are shown as ranges and rechecked; they will sometimes be wrong.
- Fog is measured at airports, not stations. Many stations have no reporting airport within 120 km, and
  those stops say "no fog reading near this station".
- Live flight boards cover only Delhi, Mumbai and Bengaluru. Other airports use the published schedule
  plus fog.
- Live train data comes from a small monthly allowance, shared by all visitors and capped per visitor and
  per day. When it runs out the app says so and falls back to the timetable, labelled.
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

Keys go in a `.env` file at the repository root, copied from `.env.example`. Deploying to AWS is described
in [infra/README.md](infra/README.md).

## Layout

- `contracts/` shared API types and data file shapes
- `data/` scripts that build the static datasets, the fog model and its evaluation, and their output
- `backend/` the engine, API, parsers and live data adapters
- `infra/` the AWS stack
- `web/` the app
- `docs/` architecture
