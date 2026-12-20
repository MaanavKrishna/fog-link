# Contract changelog

All changes are additive unless marked otherwise. v1 code keeps working.

## v1.1 (17 Dec 2026)
- `Rule.trigger?: RuleTrigger` and the `RuleTrigger` union: the situation, detected by code, that makes a rule apply.
- `FogPoint.variation?`: a TEMPO or PROB group worse than the prevailing forecast in that hour.
- `AirportFog.runwayVisualRange[].orLess` (always sent) and `trend?`.
- `PlanOption.airlineOnTimeMonth?` and `airlineOnTimeNote?`.
- `TripAssessment.rights[].legId?`.
- `GET /health` adds `dataFiles`.
- `POST /ticket/parse` adds `missing`; a time the message does not contain is sent as `""`.

## v1.1.1 (17 Dec 2026)
- Comments only: trigger delays are live departure delays; `flight-delayed-2h` follows the DGCA meal thresholds by
  block time; the first live `FogPoint.time` is the observation time; `AirportFog.band` is a placeholder when
  `visibilityM` is null.

## v1.2 (17 Dec 2026)
- Language: `lang?: Lang` in the bodies of `POST /trip/assess`, `/ticket/parse` and `/explain`, and `?lang=en|hi` on
  `GET /plan`, `/pulse`, `/rules` and `/examples`. Every sentence the API writes comes from code templates in that
  language (no text model). Rule text comes from the new `Rule.hi?`, written in the data file; `quote` stays English.
- `TripAssessment.assumptions: Assumption[]`: the "tight" margin and the transfer time used for each connection.
- `GET /examples` -> `ExampleTrip[]`: real DGCA schedule flights for tomorrow; train legs flagged in
  `illustrativeLegIds`.
- Plan option `exposure.reasons` now end with the on-time line, and say when Air India Express shows the Air India
  Group figure.

## v1.2.1 (17 Dec 2026)
- `POST /explain` also accepts `{ trip: { legs, transferMinutes? }, lang }`: the server assesses the trip itself, and
  only then may a configured text model reword the explanation. An `assessment` sent by the client is still accepted
  and explained from the template only. Exactly one of `trip` and `assessment`.
- Request bodies are strict: unknown fields are refused with 400.

## v1.3 (18 Dec 2026)
- `GET /lookup?mode=flight|train&number=&date=[&from=&to=]` -> `LookupResult`: legs filled from the DGCA schedule, or
  from `trains.json` when present (`found: false` with a note otherwise; source carries the publication date).
- `TrainTimetable` (shape of `data/out/trains.json`) and `OnTimeRecord.kind/months/inputs` for fog-season rows.
- `POST /trip/assess` body `assumeDelayMinutes?: Record<legId, number>` (what-if, 0-1440, against the schedule).
- `Connection.delayThresholds?`: minutes late at which the verdict becomes Tight and Risky.
- `PlanOption.spareMinutes?` and `replacesLegId?`; `TripAssessment.trainAlternatives: TrainOption[]`. Alternatives are
  now only for Tight or Risky connections and only options that would be Safe.
- Plan and alternatives show the fog-season on-time figure (mean of January and February 2026) with its months.
- `Pulse.baseline` (null until enough history) and `baselineNote?`.
- Request header `x-foglink-preview` (server-side only) for the web server's link previews.
- Watch my trip: `POST /watch`, `POST /watch/:id/confirm`, `GET` and `DELETE /watch/:id` with `WatchCreated` and
  `WatchView`. Confirm and stop links point at the web app's `/watch/confirm` and `/watch/stop` pages.
- `GET /health` adds `features: { watch: boolean }` (false when email cannot be sent). Watch email links carry id and
  token after `#`.

## v2.0 (19 Dec 2026): whole-trip, leave-home-time engine
Additive: every v1 shape and endpoint stays. New endpoints under `/api/v2` (listed at the end of `types.ts`).
- `Journey` (the v2 trip): ordered `JourneyLeg`s (train, flight, appointment "be at X by T", ground minutes),
  `homeToFirstMinutes`, `lang`.
- `TimeRange { earliest, likely, latest, label }` for every estimated time; `MinutesRange`; `Label` adds "estimate".
- `JourneyAssessment`: `leaveHome`, per-leg `LegEstimate` with labelled `EstimateInput`s, per-handover verdict
  (safe / tight / miss), `weakestLink`, `routeFog` per stop (nearest airport, distance, live, forecast, history,
  method, caveats), `temperature`, `recommendedMove` + ranked `otherMoves` with `ReasonCode`s, `waitAvoided`,
  `receiver`, `spoken` (en and hi text, `audioKey` for `GET /v2/speak`), and the named estimate `constants`.
- `ParseResult` (text, upload, voice) with per-field confidence and `discarded` counts (values never returned);
  `VoiceJob` for the asynchronous voice path.
- `StationBoard`, `StationHit`, `TrainHit`, `Alternatives`, `TrainAlternative`, `TrackRecord`, `ReceiverView`.
- Night watch: `PushSubscriptionInput`, `NightWatchCreated`, `NightWatchView` (web push and/or verified email).
- Correction: `Pulse.baseline`, `baselineNote` were written inside the `buckets` item type by mistake; they are
  fields of `Pulse` (the JSON was always that way).

## v2.1 (19 Dec 2026): fog probability
- `RouteFogStop.fogProbability?: FogProbability` for stops passed 00-11 IST: the fog model (fog-model-1.1) at its five
  airports after its 18:00 IST issue with 7 days of reports, otherwise the 11-winter climatology with the reason.
  Model figures carry held-out skill with the selection note (optimistic). Exposure scores are unchanged and are still
  never called a probability.
- `GET /api/v2/model` -> `FogModelCard` (404 when no model is shipped).
- `stations.json` rows gain optional `nameHi`, `state`, `fogAirport { icao, iata, distanceKm, cadence,
  medianGapMinutes? }`, `fogAirportDistant`, `sources`. When `fogAirport` is present, route fog uses it (and its
  cadence and distance flag) instead of the nearest airport. The far-airport distance is now 75 km, as in the data.
- `GET /api/health` `dataFiles` also lists `fog_model`.

## v2.2 (19 Dec 2026): live blend and fog track record
- `FogProbability.blend?`: the latest airport report (last hour) blended in by lead hour, weights from
  `data/out/fog_blend_weights.json`. A model figure is only ever raised by it, up to the climatology blend.
  A blended climatology figure is labelled "estimate".
- `GET /api/v2/track-record/fog[?airport=ICAO]` -> `FogTrackRecord`: the 1-18 Dec 2026 forward test per airport.
  `summary.skill` is either numbers or a sentence ("too few fog mornings ..."): show the sentence as is.

## v2.3 (19 Dec 2026): report history backfill
- `FogModelCard.history?`: per model airport, reports kept, how many were backfilled and how many collected live,
  and whether 160+ hours exist before the next 18:00 IST issue.
- A model-base blend now uses the data pipeline's `modelBase18` weights, for reports from 19:00 on; it can lower as
  well as raise the model figure. `FogProbability.blend.note` says which weights were used.
- `stations.json` rows: `fogAirport.morningCoverage?` (share of 00-11 IST hours with a report), `fogAirport.fogMethod?`
  ("model" | "climatology" | "no fog history"), `stateApproximate?`.

## v2.4 (19 Dec 2026): one instruction, forecast over odds, Hindi everywhere
- Moves: `leave-by` (now inside the leave window: leave by `deadline`) and `leave-now` (latest safe time passed);
  `wait-at-home` only before the window opens (`until` = window start, `deadline` = window end). Use
  `recommendedMove.text` as the headline: one assessment gives one instruction.
- `FogProbability.supersededBy?`: the official forecast for the passing hour (or the airport's report then) has fog
  below 550 m; show that instead of the number. Rule in `backend/src/foglink/v2/routefog.py` `supersede`.
- `RouteFogStop.airportText?`, `caveatTexts?` and `airport.city?`: sentences to show as they are, in en or hi.
- Every sentence the v2 API returns is in the asked language: parser notes, fog reasons, the short selection note
  (`FogModelCard.selectionNoteShort`), track-record notes, `FogTrackSummary.skillText` and
  `productMethodReasonText`, `FogTrackMorning.outcomeText`. `?lang=` on `/v2/model`, `/v2/track-record`,
  `/v2/track-record/fog`.
- `GET /v2/speak` answers 503 with a plain reason when the AWS SDK is missing (local runs only).

## v2.5 (19 Dec 2026): review fixes
- `ParseResult.recognisedText` is never returned: only the fields the parser read come back.
- Night watch: email is refused for now ("push only"); a watch starts at most 7 days before the first departure.
- Media: `POST /v2/parse/voice` takes at most 512 KB (about 30 s); upload, voice and speech have daily caps and answer
  429 `{ error: "media-limit" }` when one is reached. Polling `GET /v2/parse/voice/:jobId` is a read (240/min).
- `MoveKind` "take-alternative-train" is not produced for now; alternatives come from `GET /v2/alternatives`.
- A leg whose live data could not be read in time carries an input "Live train data was not read in time: this leg
  uses the timetable".

## v2.6 (19 Dec 2026): live-test findings
- `JourneyAssessment.temperatureNote?` and reason codes "no-airport", "no-temperature-report".
- Spoken text (and the weakest-link sentence) names stations and trains instead of codes; Hindi uses the station's
  Hindi name when stations.json has one; times in `spoken` are 12-hour ("1:12 am", "रात 1:12").
- The HTTP API now routes `DELETE /api/v2/watch/{watchId}`.

## v2.7 (19 Dec 2026): full station list
- stations.json now has 5,432 stations with fog airports; route fog uses each station's measured fog airport, so
  "airport-far" is common (most stations are over 75 km from one).
- Old station codes are read as current ones in parsed text and in requests: ALD -> PRYJ, MGS -> DDU, HBJ -> RKMP,
  JHS -> VGLJ.
- `JourneyAssessment.sources` includes "osm" and "datameet-railways" when station data is used;
  `StationBoard.sources?` lists every credit (OpenStreetMap when a Hindi station name is shown).

## v2.8 (19 Dec 2026): fog reading from the nearest airport that reported
- `RouteFogStop.airport` is the nearest airport that reported in the last 3 hours (checked in the weather just
  fetched), within 120 km; 75-120 km carries "airport-far"; none gives "no-fog-reading-near". The fog history and
  model use `historyAirport` (within 120 km), which may differ. Thresholds are in `constants` (unit "km", "hours").
- `temperatureNote` never says an airport did not report unless the fetch just made shows it; a failed fetch gives
  "weather-unavailable".
- Cold start: station list loads in about 0.03 s (was 0.8 s); a train's schedule and delay history are read side by
  side; a 5-minute keep-warm event `{ "foglink-warm": true }` to the API function makes no outside data call.
- Renamed station codes now come from `data/out/station_code_aliases.json` (51 evidence-backed pairs), plus ALD ->
  PRYJ, which is ours and not confirmed by the data pipeline's sources.
- `GET /v2/parse/voice/:jobId?lang=` (optional): notes follow the asked language; without it, the language heard.
- Hindi sentences use Hindi airport city names (backend/src/foglink/v2/airport_names.py).
- `ReceiverView.text` states the rule: leave at `leaveAt.likely` for the likely arrival (`arrival.likely`), or at
  `leaveAt.earliest` not to miss an arrival as early as `arrival.earliest`.

## v2.9 (19 Dec 2026): never a confident answer without the train
- `MoveKind` "cannot-assess" and `LegEstimate.problem` with reason codes train-data-limit (with `resetsAt`),
  train-not-found, train-does-not-run-this-way (with `trainRoute`), station-not-on-route,
  train-does-not-run-that-day, source-down. No leave time, other moves or wait-avoided are given then.
- A leg timed from a cached schedule or the timetable while live data could not be read carries the input
  "timetable-not-live".
- `GET /api/health` adds `allowances` per capped source: day and month used and limit, per-client share, reset rule
  (UTC days and months). RailRadar limits are set by CDK context (`railradarDaily` and friends).

## v2.10 (19 Dec 2026): the right station of the right city
- `LegEstimate.problem.suggestedStation?` / `suggestedStations?`: when an asked station is not on the train's route
  but a station within 12 km is (LKO/LJN, NDLS/DLI/NZM/ANVT, HWH/KOAA/SDAH, PNBE/RJPB/PPTA, CNB/CPA), with the text
  "Train 12003 leaves from Lucknow Junction, not Lucknow Charbagh. Use Lucknow Junction?". Sentences name stations.
- Parse results: when the train's schedule is cached, a station of the right city replaces the one the text named,
  with a note; no RailRadar call is made for it.

## v2.11 (19 Dec 2026)
- `TrainLegInput.fromNameHi?`, `toNameHi?`. When the server changes a station code (same-city fit, renamed code), the
  names change with it; a name sent with an old code is dropped.

## v2.12 (19 Dec 2026): search apart from the assessment allowance
- `GET /v2/search/stations` answers from stations.json (codes, English and Hindi names, old-code aliases), never
  RailRadar; `name` is always English with `nameHi` alongside, whatever `lang`.
- `GET /v2/search/trains` answers from trains already known; only an exact unknown 5-digit number calls RailRadar,
  on its own search allowance (`railradar-search`: 50 a month, 15 a day, 3 per visitor), never the assessment one.
- `FlightLegInput.fromName?`, `toName?`, `fromNameHi?`, `toNameHi?` (train legs have them since v2.11), echoed back.
- `StationBoard.trains[].scheduledArrAt?` / `scheduledDepAt?` as full ISO times; train names are English only.
- A request slower than 3 s logs its stages (start-up, keys, stations.json, each outside call) at INFO; the API is
  warmed once at the end of every deployment.

## v2.13 (19 Dec 2026): weather from a stored copy
- The weather job refreshes every airport in airports.json every 5 minutes (91 airports, 3 batches, 6 calls, one
  retry each); requests read that stored copy and never wait on aviationweather.gov. A copy older than 20 minutes is
  still served, with its reports' own observed times; only an airport with nothing stored is fetched on a request,
  with a 3 s limit.
- `StationHit.note?`: an old code (ALD, MGS) returns only its current station, with "ALD is now PRYJ".

## v2.14 (19 Dec 2026)
- `StationHit.note?` in the contract (returned since v2.13), now in the asked language.
- A "cannot-assess" spoken summary no longer ends with "These are estimates, not guarantees."

## v2.15 (19 Dec 2026)
- A run that has not left its source yet: leg state "not-started" with the input reason "not-started-yet" ("This
  train has not started its run yet; times are from the timetable and its usual running"), never "could not be read".
- A cannot-assess spoken summary has no "Best move:" lead-in.
- Weakest link into an appointment: "reaching <place> by <time>".

## v2.16 (19 Dec 2026)
- Allowances count only calls actually sent: a refused attempt is taken back off every counter, so a visitor's count
  never exceeds the day's. The older v1 endpoint uses the same per-visitor limit (20 by default).
- A leg whose live read was refused by an allowance carries the input reason "train-data-limit" with the reset time
  ("Your train-data allowance for today is used up (it opens again at 05:30); this is from the timetable").

## v2.17 (20 Dec 2026)
- `JourneyAssessment.trips?: TripSummary[]`: a long itinerary is split into trips (handovers under 12 hours keep legs
  together). The current or next trip is assessed; later trips say "we will check this nearer the day" and carry
  `watchFrom`. `journey` still holds every leg; `legs`, `handovers` and the moves cover the assessed trip only.
- Parsing multi-day itineraries: a line with a date and no number above numbered legs is a section header (its date
  dates the legs under it, not a leg itself); a title with a date range sets nothing; "08:55 AM - 10:05 AM" before a
  number is departure-arrival, with "(Jan 10)" beside a time dating it; other times on the line are ignored.

## v2.18 (20 Dec 2026)
- Handovers: a flight to a flight at the same airport needs 45 min (constant "flight-connection", estimate), not the
  90 min airport margin. A handover is "safe" only with 15 min or more to spare in the worst case (constant
  "tight-margin"), otherwise "tight" while the likely case still makes it.
- `Handover.transferMinutes?`: different places in one city (within 40 km, a station and an airport even under one
  code) take 45 min (constant "city-transfer", estimate) off the spare time, said in the text. A ground leg replaces it.
- `MoveKind` adds "fix-handover": a handover likely to be missed is the recommended move (above leave advice), so
  "leave-as-planned" never appears with a missed handover. A tight or missed handover is said in the spoken summary.
- Leave-home text says "Leave home by 06:25" when the earliest and latest times are the same.

## v2.19 (20 Dec 2026)
- Place names follow the leg's mode: a flight's places come only from the airport table (city), a train's only from
  the station list or its schedule, in every text (leg labels, weakest link, handovers, moves, spoken, receiver).
  25 airport codes are also station codes (MAA, AGR, LKO, BOM ...), which named flights after stations before.
- `JourneyAssessment.receiver.placeName?` and `ReceiverView.placeName` (now set); the receiver text reads
  "Likely arrival at Chennai (MAA): ...".

## v2.20 (20 Dec 2026)
- Recorded runs (RailRadar POST /journeys/overlay: one call per assessment for every train leg of every trip, cached
  12 h per train and station, one unit of the allowance): `LegEstimate.history` with on-time runs, mean and worst
  lateness at the boarding and alighting stations, and cancelled and diverted runs as counts (round(rate x runs)).
  Fewer than 10 runs: left out, named in `notes`. Label "history"; never a probability.
- `Handover.absorbMinutes` and `absorbText`: how late the arriving leg can be against its timetable, set against
  its recorded runs.
- `JourneyAssessment.risks` and `TripSummary.risks`: ranked `Risk[]` (cancellation, long-delay, tight-change, fog,
  flight-fog, diverted) with levels from named constants (risk-*). Later trips use recorded runs and fog climatology.
- Live exceptions: DIVERTED / isDiverted, PARTIALLY_CANCELLED and RESCHEDULED give a reason input; a run diverted
  away from, or cut short of, the traveller's station drives the move as a cancellation does.

## v2.21 (20 Dec 2026)
- Flights: fog at the ARRIVAL airport around the likely landing now widens the latest arrival (input "route-fog").
  `LegEstimate.facts?: LegFact[]`: fog odds at each end (model or climatology, as labelled), whether the arrival
  airport is on the official CAT III list (airports.json and its PIB source; nothing claimed beyond it), fog-day
  counts from fog_climatology.json, the airline's fog-season on-time figure (DGCA monthly, airport level, not per
  flight), and the flight-delay-meals and flight-delay-6h rules as "If it happens" lines.
- `JourneyAssessment.alternatives?`: up to three later trains with their own `history` when a change is likely
  missed before a train leg, or a train leg is high risk for cancellation. `TrainAlternative.history?`.
- Spoken summary: at most one risk sentence, the top medium or high risk that is a count.

## v2.22 (20 Dec 2026)
- Flight rules shown "if it happens" are only those that stand in fog: alternate flight or refund on a delay over
  6 hours (flight-delay-6h) and on cancellation (flight-cancel-refund). Meals, hotel and compensation are not owed for
  weather, so they are no longer offered.
- Landing capability wording: "<City> has a runway certified for low-visibility (CAT III) landings; whether your
  flight can use it depends on the aircraft and crew, which we cannot see." / "No runway at <City> is on the official
  low-visibility (CAT III) list; in thick fog arrivals wait or divert."
- One "flight-fog" risk per flight, label estimate: high when fog is reported or forecast at a non-CAT III end at the
  scheduled hour; medium when at a CAT III end, or fog odds at either end are at or above usual fog (constant
  "risk-flight-fog-usual"); else low. Every flight risk ends with the caveat that this is not flight status.
- Train fog items are listed only at medium or high; "1 morning in 10" in the singular.
- `Risk.fold` on low items; `TripSummary.riskSummary` and `JourneyAssessment.riskSummary` when all items are low.
- Train labels read "<number> <name>" ("11905 Hoshiarpur Express (Agra Cantonment to Chandigarh ...)"); station
  names come from the station list first, so one list names a place the same way.
- A flight's absorbText adds "We have no run history for flights."

## v2.23 (20 Dec 2026)
- Later trains for a high-risk leg: a date beyond tomorrow (no live run yet) asks RailRadar without the live flag and
  keeps trains whose timetable runs on that weekday, labelled schedule, with `Alternatives.note` saying so; when the
  same day gives fewer than three, the next day's trains are added (and the note says so). An empty answer is logged
  with the reasons trains were left out.
- `Move.check?`: when a train leg is high risk for cancellation, the move keeps its text and adds one line: check it
  runs before setting out, take the first later train (or ask for the next train), and the train-cancelled rule.
- A flight fog fact of 0 in 10 is never printed: past winters say "Fog is rare at <City> at this hour"; a model 0 is
  left out.

## v2.24 (20 Dec 2026)
- Spoken summary: when the move has a `check` line (a train leg high risk for cancellation), that line is spoken in
  place of the bare risk sentence.
- A flight's low fog band says "no fog reported or forecast …" only when a report or forecast covers the scheduled
  time; otherwise "fog is unusual at both ends at these hours at this time of year (past winters); no forecast exists
  this far ahead."

## v2.25 (20 Dec 2026)
- Running days for timetable trains accept any spelling of `runDays` ("mon", "Mon", "MONDAY") and fall back to
  `runningDaysBitmap`; this wrongly dropped 11905 on 9 Jan.
- When the only train between the two stations is the risky train itself, `alternatives` comes back with no trains and
  a `note` ("11905 is the only direct train from Agra Cantonment to Chandigarh ... If it is cancelled you will need to
  change trains on the way; ask at the station"), and `Move.check` says the same. Logged as "same-train-only".

## v2.26 (20 Dec 2026)
- `ReceiverView.risk?` ({level, text}) in GET /v2/share/:code: the top medium or high risk to the arrival being met,
  in the receiver's language; absent when all are low.
- The optional Strands Agents SDK is removed from the backend (dependency, client, bundling option `bundleStrands`).
  What remains of the v1 text model: the plain Bedrock Converse client, off unless `bedrockModelId` is set, not set
  in the deployed stack.

## v2.27 (20 Dec 2026)
- `JourneyAssessment.verdict` and `TripSummary.verdict` (type `TripVerdict`): {level (the highest risk level), headline, answers[]}.
  Headline: "One serious risk on this trip: 11905 was cancelled on 3 of its last 14 recorded runs." (counted when
  several), "This trip should work, with 1 thing to watch: ...", or "This trip looks steady: nothing unusual in the
  recorded runs or the fog record."; a cannot-assess trip keeps its own text. Answers, in order when they apply:
  will-it-run, how-late, changes, arrive, leave, fog. Later trips: will-it-run, how-late, fog, and "leave" saying when
  checking opens.
- Spoken summary order: verdict headline, arrival, leave time, the check line, then the estimates caveat.

## v2.28 (20 Dec 2026)
- Track record: one run is one check. Estimates are grouped by train, stop and scheduled arrival; the one scored is
  the last given at least 30 minutes before the scheduled arrival (else the first). Stored history is regrouped at
  read time; nothing is deleted.
- `TrackRecordEntry.outsideMinutes`, `lateVsScheduleMinutes`, `estimatesGiven`; `TrackRecord.medianOutsideMinutes`.
  `errorMinutes` / `medianErrorMinutes` stay "against our likely time": a page saying "outside the range" must use
  `outsideMinutes`.

## v2.29 (20 Dec 2026)
- Train latest bounds widen by 0.25 x (worst - mean recorded lateness) at the stop, capped at 60 min, only with 10 or
  more recorded runs (constants "spread-history-share", "spread-history-cap"): arrival at the alighting stop, departure
  at the boarding stop. The arrival gets an input (kind and reasonCode "history-spread"): "Range widened by N min
  because this train's recorded runs vary widely here (worst W min)". No history, no change.
- Track record: an entry with no observed arrival 24 h after its scheduled time has outcome "unchecked" and is not
  counted as settled. The note records the 20 Dec 2026 widening after the first checked answer missed by 31 min.

## v2.30 (20 Dec 2026)
- `ParseResult.readBy?: "text-model" | "rules"`: which reader produced the legs. With a text model configured
  (Amazon Nova Lite on Amazon Bedrock), free text is read by the model after personal details are removed, every field
  is validated by code, and the rule parser answers on any doubt. When both readings disagree, the one whose numbers
  check against the schedule wins and a note "Two readings differed for <number>; check this." is added.

## v2.31 (20 Dec 2026)
- Text-model reader: the prompt carries today's and tomorrow's date and weekday (IST); times the text does not write
  (an invented 00:00) and a must-be-there time (an exam at 10) never become a leg's departure or arrival; a code the
  model gives is trusted only when the text writes it (else the place name is resolved); a year-less date read as last
  year moves to next year; a bad day offset drops only the arrival. Rule parser: "10 baje exam hai" is an appointment,
  and "17th of jan" is a date.

## v2.32 (20 Dec 2026)
- Parse results fill `fromName`/`toName`/`fromNameHi`/`toNameHi` from the station list (trains) and the airport table
  (flights, city names) whichever reader read the legs.
- Hindi "मीटिंग" and "बैठक" count as an event appointment, so "शाम 5 बजे मीटिंग है" is a meeting by 17:00, not the
  train's departure.

## v2.33 (20 Dec 2026)
- `options?: TripOption[]` and `optionsNote?` on `JourneyAssessment` and `TripSummary`; `Move.optionsCount?`.
  For a train leg with a medium or high cancellation or long-delay risk: other direct trains that day clearly
  steadier on their recorded runs (no more cancellations by share, and on time on 10 points more of runs or 15 min
  less late on average), else one-change routes through the hub most nearly on the way (at least 60 min to change,
  arriving before the plan's next fixed point). For a tight or missed change between flights: an earlier first or a
  later second flight from the DGCA schedule that makes it safe. For fog at a non-CAT III end: a later flight from
  11:00 when that airport's hourly record shows fog rarer. At most 4 extra RailRadar reads per trip; later trips get
  flight options only, train options nearer the day. Every option says "Seats and fares not checked."
- Spoken summary adds "A steadier option exists: <title>." when there is one.
- (v2.33, later the same day) One-change routes start no earlier than the traveller can be at the station (the leg
  before arriving at its latest, plus the change and any transfer), look for the second train on the date the first
  reaches the hub, need the change to hold when the first train is as late as it usually is, and are kept only with
  a record on both trains and no much worse punctuality than the planned train. The v1 ticket reader and explanation
  wording use a text model only with `FOGLINK_V1_TEXT_MODEL=1` (off by default and in the deployed stack).

## v2.34 (20 Dec 2026)
- `POST /api/v2/chat` (`ChatRequest` -> `ChatResponse`): a conversation about the trip. A text model (Amazon Nova Pro on
  Amazon Bedrock, falling back to Nova Lite, then to answers built by code) talks and chooses tools; code runs every
  tool (get_trip_check, find_options, check_variant, get_leg_record, get_rule, get_fog) and builds every card. Every
  number, time, train or flight number and station code in the reply must appear in this turn's tool results or the
  journey, else the reply is built from the tool results ("rules"). Personal details are removed from every user
  message first; message text is never logged. Rate group "text" (20 a minute); tokens share the text-model daily cap
  with their own per-visitor share (40,000).

## v2.35 (20 Dec 2026)
- `TripOption.better?` / `worse?`: which of cancellations, punctuality, arrival and changes an option improves or
  worsens against the planned leg. Worse punctuality is said in `tradeoff` with both counts ("Late more often than
  11905: on time on 30 of 88 recorded runs against 43 of 90."); options better on both rank first. An arrival on
  another day names the day ("Arrives 8 h later, on Sun 10 Jan."). An earlier first flight says "Leave home N earlier."
- When nothing qualifies, `optionsNote` lists the trains seen after the time the traveller can be at the station
  ("The trains from Agra Cantonment toward Chandigarh after 15:10 are 18237 at 16:20, 11077 at 17:25, 11905 at
  19:10, 11057 at 23:50; none has a steadier record with a change that holds.").

## v2.36 (20 Dec 2026)
- `POST /api/v2/chat` is code-first: a pre-pass reads the question (which leg of the whole journey, cancellation, a
  safer option, "next morning", "from 6 am", "before noon", "no change", yes to an offer) and runs the tools; the reply
  is the code's sentences plus one next question. The text model may only rephrase them, and its words are used only
  when they keep every number and quote no removed detail. Off-topic requests get one fixed sentence from code.
- Request `offer?` / response `offer?`: the option offered this turn; sending it back with a yes runs the re-check.
  A question naming a leg of another trip is answered on that trip. `suggestions` follow the state (after no option,
  after cards, after a check). Names introduced in a sentence ("my name is ...") are removed before the model sees
  anything. `ChatCard.better?` / `worse?`.
- Options: an earlier flight's `why` says the change before and after ("becomes 2 h 55 min, from 1 h 0 min"); another
  airline says "Different airline: separate ticket and baggage." and ranks after the same airline; a one-change route
  waits at most 6 h at the hub.

## v2.37 (20 Dec 2026)
- `optionsNotes?: {forLegId, text}[]` on `JourneyAssessment` and `TripSummary`: for each risky train leg with no
  steadier option, the facts ("… after 3:10 pm are 18237 at 4:20 pm, 11077 at 5:25 pm, 11905 at 7:10 pm, 11057 at
  11:50 pm; none has a steadier record with a change that holds."), shown even when another option exists. Option
  notes write times in 12-hour form like the rest of the app.
- `better`/`worse` are set on every option. New `OptionSide` values for flights: "change-time", "leave-earlier",
  "fog", "airline". The earlier 6E 6081 reads better ["change-time"], worse ["leave-earlier"].

## v2.38 (20 Dec 2026)
- Conversation: after a later or earlier start (or no change) was tried, the closing question offers the next lever
  (an earlier flight into the station, or what is owed on cancellation) instead of repeating it. "Without changing
  trains / direct only / no change" asks for direct trains only ("11905 is the only direct train from ... that day in
  the timetable we read."). Fog questions answer from the airport's hourly winter record at the hour the leg passes,
  its CAT III status and the leg's time. Questions no intent matches go to the model with tools (at most 3 rounds,
  same grounding), and only then to the trip check. Replies write times in 12-hour form ("3:10 pm", "दोपहर 3:10");
  Hindi option notes list trains as "18237 (शाम 4:20)". English replies are the code's sentences; the model rewrites
  only Hindi or Hindi-English turns, and only when every number survives.

## v2.39 (20 Dec 2026)
- Conversation: every closing question is answerable by yes: the response `offer` is either a replace list (check a
  card) or `{kind: "question", action: "options" | "cancel" | "switch", legId?, args?}`; sending it back with a yes
  runs that action. Fog questions use the leg that touches the named place on the named day (the API switches to that
  leg's trip) and repeat the assessment's own statement for it; a place no leg touches gets the place's figure and no
  leg sentence. New intents: time at a place between two legs (from the handover, with the transfer), and which trip
  is riskier (each trip's headline). The model gets a code-written trip brief (legs, verdict, answers, handovers with
  minutes, risks, options, every trip's headline), answers open questions from it (tools only when needed) and is
  grounded against it. English replies keep the code's sentences verbatim; the model may add one short opening
  sentence without numbers, places or judgement words. A question naming a place of the trip is on topic.

## v2.40 (20 Dec 2026)
- Conversation model order: `BEDROCK_CHAT_MODEL_ID` (Amazon Ergo, global inference profile: no temperature, up to
  3,000 output tokens because reasoning counts, 9 s, one attempt; only text blocks are read, reasoning never shown or
  logged, markdown removed), then `BEDROCK_CHAT_FALLBACK_MODEL_ID` (Nova Pro), then code. The model writes every reply
  except re-check results (verbatim, with an opening line) from a code-written brief of all trips (verdicts, answers,
  handovers, risks, options, notes, the cancellation and delay rules) plus this turn's new facts; kept only when
  grounded, when the must-say numbers survive, and, for English option replies, when "Seats and fares not checked"
  is said. Real token use is counted against the daily cap. Infra: `bedrockChatFallbackModelId`.

## v2.41 (20 Dec 2026)
- Conversation: only levers code can evaluate are offered (the "earlier flight into the change" question and chip are
  gone until trains can be re-searched from an earlier arrival). "Missed"/"chhoot gayi" about a flight answers like a
  late flight into that change. The opening line on re-check results comes only from Ergo and only within 3 s.
  The model never says "brief" to the traveller. A rate-limited chat returns 429
  `{"error":"rate-limited","detail":"Too many questions at once; try again in a minute."}` with CORS headers.

## v2.42 (20 Dec 2026)
- Conversation: code answers the common taps at once (options, re-checks, rules, fog, handover, compare, refusals);
  the model answers open and "why / should I / what would you" questions. No opening line any more. Ergo gets 7 s;
  a timeout sends the code reply at once, Nova Pro only when Ergo errors. `ChatResponse.capReached`: "visitor" or
  "daily" when the model's allowance is used. Per-visitor chat allowance 80,000 tokens a day (daily cap unchanged).

## v2.43 (20 Dec 2026)
- Text-model token allowance: 1,000,000 a day and 12,000,000 a month shared (was 200,000 and 3,000,000);
  conversation 80,000 per visitor a day; the reader stays at 20,000 per visitor.

## v2.44 (20 Dec 2026)
- Conversation: the brief names legs by number and route (no internal ids); a reply with a leg id or "brief" is
  rewritten ("the brief" to "your plan") or replaced by the code reply. The incoming `offer` is carried forward on
  turns that offer nothing new (open, advice, fog, handover, compare, refusals); "check my trip with that" with no
  offer rebuilds it from the latest earlier card. A train list with no ready time names its day ("on 10 Jan").

## v2.45 (20 Dec 2026)
- Flight options that change a connection say it in the answer page's terms first: "The change at Bengaluru becomes
  safe: 2 h 10 min to spare (2 h 55 min between flights), from 15 min to spare." (Hindi the same). The verdict word
  follows the handover rule (safe from 15 min to spare); used by option cards, the page and the conversation.

## v2.46 (20 Dec 2026)
- Conversation text: the refund sentence reads "If it is cancelled: full refund, … (IRCTC, Refund Rules and TDR
  Filing, file dated 19 Jan 2026)." (no nested brackets; Hindi the same); every code sentence in a reply ends with a
  full stop before the next; a Hindi time already read out ("रात 11:50") is never read again ("रात सुबह 11:50").

## v2.47 (20 Dec 2026)
- Conversation: Hindi (Devanagari) and Hinglish phrasings of late, missed, cancelled, refund, safer option, next
  morning, a day earlier, fog, time at a change and which day is riskier read as the same intents as English (input
  normalised to NFC; 26 tested pairs, including the Hindi suggestion chips). All model calls of a turn share a
  wall-clock bound of 8 s, after which the code reply is sent; the fallback model is tried only when the first one
  errors with time left. A chat request returns within about 9 s (assessment plus at most 8 s of model time).

## v2.48 (20 Dec 2026)
- Conversation: Hindi yes words ending in a combining mark ("हाँ", "हां", "जी हाँ", "हाँ जी") now answer an offer, as do
  "ठीक है", "कर दो", "haan", "ji" and "इससे मेरी यात्रा जाँचिए"; "नहीं", "नही", "मत करो" never count as yes. Audited
  every regex in the backend that puts a word boundary next to Devanagari: only the yes pattern was affected.
