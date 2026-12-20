# Architecture

What runs where, for the deployed stack (AWS CDK in `infra/`, region ap-south-1). The product, its limits and the
list of AWS services are in the [root README](../README.md); this page is how the pieces fit. Each part's own README
has the commands and gotchas: [backend](../backend/README.md), [infra](../infra/README.md),
[contracts](../contracts/README.md).

## Request path

Every visitor request goes through one HTTP API to one Lambda function. Nothing on this path waits on a slow outside
source: airport weather comes from a stored copy, and train data is cached hard and capped.

```mermaid
flowchart LR
  browser[Browser] -->|HTTPS| cf[CloudFront<br/>security headers, router function]
  cf -->|origin access control| site[(S3 site bucket<br/>static web export)]
  browser -->|HTTPS /api, CORS| apigw[API Gateway HTTP API<br/>25 req/s, burst 50]
  apigw --> api[API Lambda<br/>512 MB, 25 s]
  api <--> ddb[(DynamoDB<br/>one table)]
  api -->|cached, capped| rr[RailRadar<br/>train schedule, live run, delay history]
  api -->|Delhi, Mumbai, Bengaluru only| adb[AeroDataBox<br/>flight boards]
  api --> s3[(S3 media bucket)]
  api --> textract[Textract]
  api --> transcribe[Transcribe]
  api --> polly[Polly]
  api -->|free text only, personal details removed| bedrock[Amazon Bedrock<br/>Nova Lite, APAC profile]
  api --> sfn[Step Functions<br/>night watch]
  api -.->|keys, once per container| ssm[SSM Parameter Store]
```

- **One table.** DynamoDB holds every cache (train data, airport weather, report history), the allowance counters,
  night watches, share codes, the spoken-text index and the track record. Items carry a TTL.
- **Airport weather** is read from the stored copy the weather job keeps (below). A request fetches from
  aviationweather.gov only for an airport with nothing stored, with a 3-second limit; an outage then shows "airport
  weather could not be fetched just now", never a long wait.
- **Train data** (RailRadar) is read through a cache: live run 10 minutes, delay history 12 hours, station board
  15 minutes, schedule 7 days. A train's schedule and delay history are read side by side. An assessment stops
  starting new reads after 12 seconds and labels any leg it could not read.
- **The web app** is a static export on a private S3 bucket behind CloudFront (origin access control, HTTPS only,
  the app's security headers, a viewer-request function that serves `/t/<code>` and folder paths). The browser calls
  the API directly with CORS, so per-visitor allowances key on the visitor's own address.
- **Plain code decides everything**: the trip verdict and its answers (will it run, how late, will the changes hold,
  arrival, leave time, fog), ranges, handover verdicts, the recommended move, fog odds and the ranked risks. A text
  model never decides any of them.
- **Recorded runs** (RailRadar journeys overlay, one call per assessment, cached 12 hours) give each train's on-time
  runs, mean and worst lateness and cancellations as counts; they widen the latest bounds where the tail is long.
- **Reading free text** (`POST /api/v2/parse`, uploads, voice): when `BEDROCK_MODEL_ID` is set, a text model (Amazon
  Nova Lite on Amazon Bedrock, through the APAC inference profile) reads the legs first. Personal details are removed
  before the text leaves the function; the model answers JSON only (temperature 0, 800 output tokens, 6-second
  timeout); plain code validates every field (number shapes, dates in the -2 to +30 day window, valid times, codes
  or names resolved by the station and airport lookup). Any invalid field, timeout, error, throttle, empty answer or a
  used-up token allowance (1,000,000 a day shared, 20,000 per visitor) gives the rule parser's reading instead. The rule parser
  also runs; when both readings disagree, the one whose numbers check against the schedule data wins, with a note.
  The answer says which reader was used (`readBy`). Input text is never logged.
- **Talking about the trip** (`POST /api/v2/chat`): code reads the question and runs every check that needs fresh
  data; a text model (Amazon Ergo through Bedrock's global inference profile, falling back to Nova Pro, then to
  answers built by code) writes the reply from a code-written brief of every trip plus this turn's new facts. The
  global profile can route outside Asia-Pacific; personal details are removed first. Checks code runs: the trip
  check, steadier options (other trains, one change through the hub on the way, earlier or later flights from the DGCA schedule), a
  re-check of the whole trip with an option swapped in, recorded runs, rules and the fog record. Option cards are built
  by code. Every number, time, train or flight number and station code in the model's reply must appear in the brief,
  this turn's new facts or the journey, and the numbers of the must-say sentences must survive; otherwise the reply is
  the code's own. A re-check result stays verbatim. Message text is never logged.

## Scheduled path

```mermaid
flowchart LR
  sched[EventBridge Scheduler] -->|every 5 min| weather[Weather job Lambda]
  sched -->|every 5 min, warm-up event| api[API Lambda]
  deploy[Each deployment] -->|warm-up event, once| api
  weather -->|6 calls: 3 batches x 2 endpoints| awc[aviationweather.gov]
  weather --> ddb[(DynamoDB)]
```

- **Weather refresh**: every airport in `airports.json` (91) in three batches of 40, reports and forecasts as two
  separate calls each, one retry. A failed refresh never replaces a good stored copy. Every report keeps its own
  observed time; "reported in the last 3 hours" is judged on that time.
- **Report history** for the fog model's five airports (168 hours, kept 11 days) is filled by one fetch per airport
  when it is missing, and by hand with the backfill event (`{"job": "backfill"}`).
- **Keep-warm**: the API function is sent `{"foglink-warm": true}` every five minutes and once at the end of each
  deployment. It loads keys, data, the fog model and the search index, and makes no train or flight call.

## Ways in

All three end in the same plain-code parser, which removes names, PNRs, booking references, phone numbers and email
addresses before reading anything, and returns only the fields it read (never the recognised text).

```mermaid
flowchart LR
  text[Pasted text] --> scrub[Personal details removed]
  scrub --> model[Text model reads legs<br/>Nova Lite, JSON only] --> check[Code validates every field]
  scrub --> parser[Plain-code parser<br/>English, Hindi, Hinglish]
  check --> pick[Validated model reading,<br/>else the rule parser's]
  parser --> pick
  photo[Ticket photo or PDF<br/>at most 4 MB] --> textract[Textract<br/>bytes, not stored] --> scrub
  voice[Voice clip<br/>at most 512 KB] --> s3a[(S3 voice/<br/>deleted after reading,<br/>1-day lifecycle)] --> transcribe[Transcribe<br/>hi-IN or en-IN] --> scrub
  pick --> fit[Stations fitted to the train's cached stops]
  fit --> legs[Trip legs]
```

- **Voice** is asynchronous: the clip goes to the private bucket, a Transcribe job reads it, and the web polls for
  the result. Once read, the clip, the transcript file and the job are deleted.
- **Station and train search** answer from our own data (5,485 stations with English and Hindi names, and trains
  already seen). Only an exact unknown train number calls RailRadar, on its own small allowance.

## Speech

The spoken summary is built from the same templates as the text, in English and Hindi, with times read as 12-hour
times. Polly (neural voice Kajal, en-IN and hi-IN) speaks only text this server generated: the API returns a key, and
`GET /api/v2/speak/:key` looks the text up. Audio is cached in the bucket under `speak/` by a hash of the text for
seven days, and Polly is called (and counted) only on a cache miss.

## Night watch

A watched trip is one AWS Step Functions execution, visible in the console.

```mermaid
stateDiagram-v2
  [*] --> Check
  Check --> Done
  Done --> Ended: done
  Done --> Wait: not done
  Wait --> Check: waitSeconds
  Check --> RetryLater: any error
  RetryLater --> Check: 10 minutes
  Ended --> [*]
```

- **Check** (its own Lambda) re-assesses the trip and compares it with the last alert: an alert goes out when the
  leave time moves by the chosen threshold, a leg is cancelled, or the best move changes. Losing the live train read
  is never treated as a change.
- **Wait** is 30 minutes inside the trip window (from 12 hours before the first departure to an hour after the latest
  estimated arrival), longer before it. Six failed checks in a row end the watch with its status set. An execution
  lasts at most 10 days; watches start at most 7 days ahead.
- **Alerts** are standard Web Push (RFC 8291 encryption, VAPID signing key in SSM), only to known browser push
  services. Stopping a watch (`DELETE /api/v2/watch/:id`) stops its execution.

## Allowances and caching

| What | Limit | Notes |
|---|---|---|
| RailRadar, assessments | 450 a month, 40 a day, 20 per visitor a day | CDK context can raise these; counted only for calls actually sent |
| RailRadar, a night watch | 30 a day per watch | inside the same monthly and daily totals |
| RailRadar, train search | 50 a month, 15 a day, 3 per visitor a day | separate counters, so typing never blocks an answer |
| AeroDataBox | 400 units a month | a board costs 2 units, cached 20 minutes |
| Textract, Transcribe, Polly | daily, monthly and per-visitor caps | Polly counted only on a cache miss |
| Requests per visitor | 240 reads, 120 assessments, 10 media a minute | plus the API Gateway stage throttle |

Allowance windows are UTC days and months (a day resets at 05:30 IST). `GET /api/health` shows what is used, as
totals only. A failed outside call is remembered for at most 5 minutes.

## Privacy and least privilege

- No sign-in, no address stored. Rate limits and allowances key on a salted hash of the address that rotates daily.
- Personal details in pasted text, tickets and voice are removed before parsing and never returned, stored or logged.
- Uploaded files are not stored; voice clips are deleted after reading; the bucket is private and SSL-only.
- Each function has its own role: the API may use Textract, Polly, Transcribe (only `foglink-voice-*` jobs), the
  media bucket's `voice/` and `speak/` objects, its own SSM parameters and its own state machine. The night-watch
  check may read the table and its parameters, and nothing else. A test checks that every function asks SSM only for
  parameters its role may read.

## Off by default

Present in the code and stack but not deployed unless switched on with CDK context:

- **Alert email and budget**: `alertEmail` adds CloudWatch alarms, an SNS email topic and an AWS Budgets alert.
- **Email watch (v1)**: `watchEnabled` adds the earlier email-based watch (Amazon SES, its own KMS-encrypted table
  and schedules). The night watch above is push only.
- **Airport pulse**: `pulseEnabled` turns on the every-minute adsb.fi snapshot, off until adsb.fi agrees to a
  public demo.
