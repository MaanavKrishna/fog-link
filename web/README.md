# Fog Link web app

Next.js 16 (App Router), React, TypeScript. A landing screen (tonight's Delhi forecast as a line of lamps, one input
for a ticket or flight number, two example trips) and the trip screen (the answer, the journey line, a "train runs
late" slider, safer options, sheets for why, rights and sources). Design system: `DESIGN.md`. Static build, intended
for AWS Amplify Hosting.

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
pnpm test         # vitest: metres to lamps, the composed answer, time, fog, what-if, share-code validation, redaction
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

## Whole-trip screens (v2, `src/v2/`)

The home route is the whole-trip flow, on the `/api/v2` contract:

- `Start.tsx`: paste, ticket photo or PDF (`POST /v2/parse/upload`), hold to speak (`POST /v2/parse/voice`, then the
  job is polled), or type (`POST /v2/parse`). What came back shows as editable leg cards, what is still needed, and
  that personal details were dropped; then "I must be at … by …" and minutes from home. `?sample` opens the sample
  answer and `?sample=read` the "here is what I got" state of a half-read voice note.
- `Answer.tsx`: the leave-home time, range, temperature, spoken answer (`GET /v2/speak/:audioKey`), best move and
  other options, the door-to-door line with the weakest link first, and `RouteFog.tsx` (stop by stop). Wording comes
  from the API's `reasonCode` and `MoveKind`, so a language flip makes no request.
- `Keep.tsx`: keep watching (web push via `public/sw.js`, `GET /v2/push/key`, `POST /v2/watch`; iPhones are told
  to add the site to the Home Screen first) and send to whoever meets you (`POST /v2/share`, plus a WhatsApp link).
- `Receiver.tsx` at `/t/<code>`, `Station.tsx` at `/station`, `Record.tsx` at `/record`, `Tonight.tsx` (the
  fog strip on Start, from v1 `/fog`).
- Sample data (`sample.ts`) uses made-up numbers S-101, S-202 and is labelled sample everywhere.
- The product name is the one key `appName` in `src/i18n/strings.ts`; the manifest and page titles read it.

## Pages

`/` whole trip, `/station` Station tonight, `/record` Track record, `/fog` Fog now, `/plan` Pick a flight, `/rights` Your rights, `/how` How it works,
`/watch/confirm` and `/watch/stop` (watch emails), `/t/<code>` receiver view. `/plan` (Pick a flight) still works
but is no longer in the menu; the v1 landing and trip screens in `src/screens/` are no longer on the home route. Each secondary page is
`src/views/<Name>Page.tsx` with its strings in `src/i18n/pages/<name>.ts` ({ en, hi }) and styles in
`src/styles/pages/<name>.css`. Share image: `public/share.png` (set `FOGLINK_SITE_URL` to the public origin so link
previews get absolute URLs).

## Layout

- `src/api/` typed client with fallback (`client.ts`); types re-exported from `../contracts/types.ts` via the
  `@contracts` alias, never redefined.
- `src/App.tsx` the shell: language, theme, the trip, assessment, health, share.
- `src/screens/Landing.tsx` and `src/screens/Trip.tsx` the two screens.
- `src/components/Lamps.tsx` the signature scene; `src/lib/lamps.ts` the metres-to-lamps mapping and projection.
- `src/lib/answer.ts` the on-screen sentences, composed from the API's structured fields.
- `src/components/TripSheets.tsx` Why, Your rights, Sources and Watch sheets; `Sheet.tsx` the native-dialog sheet.
- `src/lib/time.ts` IST formatting and countdowns; `src/lib/trip.ts` share link and local storage.
- `src/i18n/strings.ts` every interface string in English and Hindi.
- `src/styles/tokens.css` and `src/styles/app.css` (fonts: `@fontsource-variable/anek-latin` and `anek-devanagari`,
  bundled, so `font-src 'self'` holds).

## Gotchas

- `pnpm typecheck` uses `tsconfig.check.json` (the app's own sources). Next adds its generated route types to
  `tsconfig.json`, and those fail the unused-import checks once a route handler (the manifest) exists.
- Ticket reading (`/v2/parse`) is never cached in the browser: the pasted text can hold names and PNR.
- The security headers allow the microphone for this site only (`microphone=(self)`) and audio from the API origin
  (`media-src`); without both, hold to speak and the spoken answer fail silently.

- All times display in IST regardless of the device zone (`formatIST`), because tickets are in IST.
- Verdicts always carry a shape (circle, triangle, square with a cross) and words as well as a colour.
- The scene's SVG uses `preserveAspectRatio="xMidYMax slice"`, so tall containers crop its sides: keep the vanishing
  point near the middle (x 500 of 1000) and lamp rows within about ±0.75 lateral units.
- Fog points cover the hour from their start; a time past the last point has no forecast and says so.
- Sheets use `<dialog>` with `@starting-style` transitions; a screenshot taken right after opening can catch the
  slide. Wait about a second.
- `next dev` would write `AGENTS.md` for coding tools; `agentRules: false` in `next.config.ts` stops it, and it is
  ignored. The dev indicator is off (`devIndicators: false`).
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

`/t/<code>` asks the backend for the receiver view (`GET /api/v2/share/:code`, 5 s limit) only to write the link
preview's title. Codes must match `[A-Za-z0-9_-]{4,32}`; anything else gets a plain page and never reaches the API.
Links from the v1 trip share (long encoded trips) now show that page.
