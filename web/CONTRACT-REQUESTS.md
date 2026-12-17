# Contract requests from the web app

Requests only. `contracts/` is owned by the backend; the web app works around each item with a local adapter.

1. **`POST /trip/assess` in Hindi.** `headline.text`, `actions[].title/detail`, `connections[].arithmetic`,
   `statuses[].note` and rule text arrive in English only, so the Hindi interface mixes languages there.
   Request: accept `lang: Lang` in the body (or return a template key plus values). Workaround: the interface
   text is Hindi; the plain-language summary comes from `POST /explain` with `lang`.
2. **`PlanOption.airlineOnTimeMonth` and `PlanOption.airlineOnTimeNote`.** The live API already returns them; they
   are not in `types.ts`. Request: add both as optional fields. Workaround: read them through a widened local type
   in `src/stages/OtherStages.tsx` (`PlanExtra`).
3. **`GET /health` returns `dataFiles`.** Not in the contract shape; the web app ignores it. Add if useful.
4. **Example trips.** The two one-tap examples in `src/lib/trip.ts` use train and flight numbers with illustrative
   times (labelled on screen). Request: `GET /examples -> { id, legs: Leg[] }[]` built from the real timetable and
   DGCA schedule, so the demo uses real timings.
5. **Not yet served (seen 17 Dec, 18:45 IST):** `POST /ticket/parse` and `POST /explain` return 404, so the web app
   falls back to labelled sample output for those two.
