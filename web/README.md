# Fog Link web app

Next.js 16 (App Router), React, TypeScript. One screen: a trip timeline with a fog band, with four stages
(My trip, Plan, Airport now, If it breaks). Static build, intended for AWS Amplify Hosting.

## Run

```bash
pnpm install
pnpm dev          # next dev on http://localhost:5173, rewrites /api to http://localhost:8787
```

The backend does not have to be running. Each call tries the API first; if it does not answer (network error,
404 or 5xx) the client serves a saved response from `public/fixtures/` (copied from `../backend/fixtures` by `scripts/copy-fixtures.mjs` before dev and build) when one matches, otherwise
contract-shaped sample data from `src/mocks/`. Every fallback is labelled on screen ("Sample", dashed badges and a
notice naming the parts affected). A 400 from the API is shown as an error, never replaced by sample data.
When `/api/health` answers again the app drops the sample notice and reloads the trip.

## Build, check, test

```bash
pnpm build        # next build
pnpm typecheck
pnpm test         # vitest: time scale, countdowns, fog runs and variations, share-code validation, redaction
pnpm start        # serve the production build on 5173
node scripts/contrast.mjs   # WCAG contrast table for the tokens (also in DESIGN.md)
```

For production set `NEXT_PUBLIC_API_BASE` to the API origin (for example the API Gateway URL) at build time; the app calls
`${NEXT_PUBLIC_API_BASE}/api/...`. With it unset, it calls `/api` on its own origin.

## Features that depend on the API

- What-if slider: uses `Connection.delayThresholds` from `/trip/assess` (no request per step); falls back to the
  stated tight margin. Logic in `src/lib/whatif.ts`.
- Safer onward options: `alternatives` and `trainAlternatives` (with `spareMinutes`, `replacesLegId`); "Use this
  instead" swaps the leg and re-assesses.
- Find by number: `GET /lookup` (flights from the DGCA schedule; trains need the backend's timetable file).
- Watch my trip: hidden unless `GET /health` reports `features.watch`; posts to `POST /watch` (see
  `CONTRACT-REQUESTS.md` item 8 for the expected shape).
- Airport counts are compared with "usual" only when the bucket's `baseline` is present.

## Layout

- `src/api/` typed client with fallback (`client.ts`); types re-exported from `../contracts/types.ts` via the
  `@contracts` alias, never redefined.
- `src/components/Timeline.tsx` the signature element: one time scale for fog rows, legs, connection gap,
  deadlines and now.
- `src/lib/time.ts` time-to-pixel scale, IST formatting, countdown and screen-reader announcement thresholds.
- `src/lib/trip.ts` example trips, share link (trip encoded in the URL fragment, never sent to a server),
  local storage.
- `src/i18n/strings.ts` every interface string in English and Hindi.
- `src/stages/` Plan, Airport now, If it breaks.

## Gotchas

- All times display in IST regardless of the device zone (`formatIST`), because tickets are in IST.
- Fog band height encodes density (clear, mist, fog, dense), so colour is never the only cue. Verdicts carry a word
  and a lamp position as well as a colour.
- Charts measure their own width; do not set them to a fixed `viewBox` or phone labels shrink to unreadable.
- Grid and flex children that hold the timeline need `min-width: 0`, or the wide timeline pushes the page sideways.
- `next dev` would write `AGENTS.md` for coding tools; `agentRules: false` in `next.config.ts` stops it, and it is
  ignored. The dev indicator is off (`devIndicators: false`).
- Native `<input type="time">` cannot be filled by browser automation; tests set it through the value setter.
- `POST /trip/assess` can take about 8 seconds live (fresh forecasts); the loading state says so.
- Example trips use illustrative times; see `CONTRACT-REQUESTS.md`.
- The interactive app renders in the browser only (`src/ClientApp.tsx`, `ssr: false`), so theme, language, saved
  trip and clock never cause hydration mismatches. The server renders the frame and, for `/t/<code>` share links,
  the page title and description (it asks the backend for the verdict with a 6 s timeout and omits it on failure).
- Old `#trip=` links still open.

## Security and privacy

- `/t/<code>` share codes are treated as hostile: at most 1500 characters, base64url only, every field checked
  against a strict shape (`decodeTrip` in `src/lib/trip.ts`); anything else gets a plain "link does not work"
  page that echoes nothing back.
- Headers from `next.config.ts`: Content-Security-Policy (`script-src 'self' 'unsafe-inline'` because Next's
  hand-over scripts and the theme boot script are inline; no `unsafe-eval` in production; `connect-src` is
  `'self'` plus the `NEXT_PUBLIC_API_BASE` origin; `frame-ancestors 'none'`), `X-Content-Type-Options`,
  `Referrer-Policy`, `X-Frame-Options`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; `X-Powered-By` off.
- The only `dangerouslySetInnerHTML` is the static theme boot script in `app/layout.tsx`.
- A pasted ticket has PNR, booking references, phone numbers and email addresses removed on the device
  (`src/lib/privacy.ts`) before the parse request. Share links and local storage hold only mode, number,
  station or airport codes and times. The interface says so under the paste box.
- External links go through `SourceLink`: http(s) only, `rel="noopener noreferrer"`.
- `NEXT_PUBLIC_API_BASE` is the only public variable and holds no secret. `FOGLINK_PREVIEW_SECRET` (server only,
  same value as the backend's) is sent as `x-foglink-preview` on link-preview calls so they get their own rate
  budget. `pnpm audit --prod`: no known
  vulnerabilities (17 Dec 2026).

## Shared-link previews

`/t/<code>` asks the backend for the verdict to write the page title and description, with a 6 s limit. The
backend fetches weather for airports not in its cache (measured 5.6 s for two cold airports, 6 ms warm), so a
cold trip touching three airports could miss the limit. The Share button therefore opens the link once in the
background while the cache is warm; Next keeps the result for five minutes.
