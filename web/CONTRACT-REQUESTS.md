# Contract requests from the web app

Requests only. `contracts/` is owned by the backend; the web app works around each item with a local adapter.

1. **`POST /trip/assess` in Hindi.** `headline.text`, `actions[].title/detail`, `connections[].arithmetic`,
   `statuses[].note` and rule text arrive in English only, so the Hindi interface mixes languages there.
   Request: accept `lang: Lang` in the body (or return a template key plus values). Workaround: the interface
   text is Hindi; the plain-language summary comes from `POST /explain` with `lang`.
2. Done in contract v1.1: `PlanOption.airlineOnTimeMonth/Note`, `rights[].legId`, ticket `missing`. The web app
   uses them directly. When a rule applies to several legs it shows one card with the soonest deadline ahead.
3. Done in v1.1: `GET /health` `dataFiles` (unused by the web app).
1a. **Every place a Hindi screen still shows English from the API** (checked 17 Dec 2026 against the live API):

   | Screen | Field | Example seen |
   |---|---|---|
   | My trip, verdict card | `headline.text` | "Safe: 45 min to spare between 12230 and 6E 2135." |
   | My trip, actions and timeline deadline labels | `actions[].title`, `actions[].detail` | "Fog forecast at NDLS (via DEL) around your arrival (07:05 IST)" |
   | My trip, connection arithmetic | `connections[].arithmetic[]` | "Buffer: 10:20 - 07:05 = 195 min." |
   | My trip, leg cards | `statuses[].note` | "No live train key configured; showing the timetable only." |
   | My trip and Plan, "how this score is worked out" | `exposure.reasons[]` | "Departs DEL 15:00 IST: 0.5% of past reports..." |
   | My trip, "If it breaks" teaser; Rights | `rule.situation`, `rule.entitlement`, `rule.action`, `rule.caveat` | "Train runs more than 3 hours late..." |
   | Rights | `rule.quote` | Official wording; should stay in its original language, shown with `lang="en"`. |
   | Plain words (from `/explain` with `lang: "hi"`) | action titles and rule situations quoted inside the Hindi text | "...1. Fog forecast at NDLS (via DEL)..." |
   | Plan | `airlineOnTimeNote` | "Air India Group: Air India and Air India Express combined..." |
   | Airport now | `pulse.note` | "Estimated from aircraft positions near the airport..." |
   | Paste ticket | `notes[]` from `/ticket/parse` | parser notes |
   | Sources sheet, freshness badges | `SourceRef.label` | credit lines (arguably should stay as written by the source) |
   | Fog rows, Plan pickers | `airport.city`, `airport.name` | Hindi names exist for 17 common cities in `src/i18n/i18n.tsx` (`place()`); others stay English. |

   Suggested shape: accept `lang` on `/trip/assess`, `/plan`, `/rules`, `/pulse`, `/ticket/parse`, or return
   message keys plus values that the web app renders from `src/i18n/strings.ts`.

4. **Example trips.** The two one-tap examples in `src/lib/trip.ts` use train and flight numbers with illustrative
   times (labelled on screen). Request: `GET /examples -> { id, legs: Leg[] }[]` built from the real timetable and
   DGCA schedule, so the demo uses real timings. Backend reply (17 Dec): not possible yet, no verified train
   timetable without a RailRadar key. Web workaround: the example's flight leg is replaced with a real scheduled
   flight from `GET /api/plan` (earliest departure at least three hours after the train's arrival); train legs
   keep illustrative times and are marked "Example time" on the card and the timeline.
5. All endpoints answered live by 17 Dec, 19:00 IST. A ticket without times comes back with blank times and
   `missing`; the web app opens the form pre-filled so the traveller types the times.

6. **v1.2.1 adopted (17 Dec, 23:40 IST).** Legs are sent with contract fields only (`contractLeg` in
   `src/api/client.ts`); `/explain` is called with `{ trip, lang }`; a 429 shows "Too many checks in a short time.
   Wait a minute, then try again." Verified live: no 400s, explain 200 in both languages, 429 after 10 quick
   assess calls through the dev proxy.
7. **Rate limit and share previews (risk).** The `/t/<code>` page asks `/trip/assess` from the web server, so every
   preview fetched by chat apps comes from one client address and shares one 20-per-minute budget. In
   development the `/api` rewrite also makes every browser look like one client. Request: exempt the web server's
   address (or a server-side key) from the per-client limit, or raise it for that client.
8. **Watch my trip (live, adopted 18 Dec).** Form posts `{ trip, email, lang }`, shows "check your email to
   confirm" on 202 without echoing the address, and maps 400 `bad-address` / `trip-over` / other and 429
   `watch-limit` to their own messages. Example trips with an illustrative train cannot be watched (the API refuses
   them), so the form is replaced by a one-line reason there. Pages `/watch/confirm` and `/watch/stop` act only on a
   button press (mail scanners that open links cannot confirm or stop), read the id and token once and strip them
   from the address bar. **Request:** put the id and token in the fragment, `.../watch/confirm#id=..&token=..`,
   so they never reach any server or CDN log; the pages already accept both forms. Also add
   `features.watch: boolean` to `GET /health` so the form is hidden when email is not configured (today it shows
   and hides itself after a 404/501/503).
9. **Shortened explanation.** The web app renders a lead sentence plus three lines from `/explain`; if the API adds
   `lead?: string` and `lines?: string[]` to the response, they are used as-is instead of splitting `text`.
