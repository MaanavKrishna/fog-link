# Contract requests from the web app

Requests only. `contracts/` is owned by the backend; the web app works around each item with a local adapter.

1. **`POST /trip/assess` in Hindi.** `headline.text`, `actions[].title/detail`, `connections[].arithmetic`,
   `statuses[].note` and rule text arrive in English only, so the Hindi interface mixes languages there.
   Request: accept `lang: Lang` in the body (or return a template key plus values). Workaround: the interface
   text is Hindi; the plain-language summary comes from `POST /explain` with `lang`.
2. Done in contract v1.1: `PlanOption.airlineOnTimeMonth/Note`, `rights[].legId`, ticket `missing`. The web app
   uses them directly. When a rule applies to several legs it shows one card with the soonest deadline ahead.
3. Done in v1.1: `GET /health` `dataFiles` (unused by the web app).
4. **Example trips.** The two one-tap examples in `src/lib/trip.ts` use train and flight numbers with illustrative
   times (labelled on screen). Request: `GET /examples -> { id, legs: Leg[] }[]` built from the real timetable and
   DGCA schedule, so the demo uses real timings.
5. All endpoints answered live by 17 Dec, 19:00 IST. A ticket without times comes back with blank times and
   `missing`; the web app opens the form pre-filled so the traveller types the times.
