# Fog Link web app

Next.js 16 (App Router), React, TypeScript. The whole-trip fog companion: give the trip any way (ticket photo or
PDF, pasted message, voice, typed), get a check of the whole trip: will each leg run, how late, will each change hold, when you arrive and when to leave, the one best move, the door-to-door
line and fog along the route, keep watching through the night, and send a self-updating link to whoever meets you.
English and Hindi. Design system: `DESIGN.md`.

## Run

```bash
pnpm install
pnpm dev          # next dev on http://localhost:5173, rewrites /api to http://localhost:8787
```

The whole-trip endpoints (`/api/v2/...`) never fall back: when the API does not answer, the screen says so plainly.
The shared reads (airport fog, past winters, rules, sources) try the API first and, if it does not answer, use a
saved response from `public/fixtures/` (copied from `../backend/fixtures` by `scripts/copy-fixtures.mjs` before dev
and build) or contract-shaped sample data from `src/mocks/`; those are labelled on screen. Fog tonight leaves out
any city that did not come from the live API.

## Build, check, test

```bash
pnpm typecheck
pnpm test         # vitest: headline rule, dates and times, station swap, reason wording, fog words, pages, lamps, cache, redaction
node scripts/contrast.mjs   # WCAG contrast table for the tokens (also in DESIGN.md)
```

## Production build (static files for S3 + CloudFront)

```bash
NEXT_PUBLIC_API_BASE=https://brv5i4e2ql.execute-api.ap-south-1.amazonaws.com FOGLINK_SITE_URL=https://<site-origin> pnpm build
```

- Writes `web/out/`: every page as `<path>/index.html` (`/`, `/fog/`, `/station/`, `/record/`, `/rights/`,
  `/how/`, `/t/`, `/watch/confirm/`, `/watch/stop/`), `404.html`, `manifest.webmanifest`, `sw.js`, icons,
  `share.png`. No server runs at request time.
- `NEXT_PUBLIC_API_BASE` (required, https): the API origin, compiled into the bundle; the app calls
  `${NEXT_PUBLIC_API_BASE}/api/...`. `FOGLINK_SITE_URL`: the public origin, used for absolute URLs in link previews.
- The hosting must: serve `/<path>/index.html` for `/<path>/` (and `/<path>`), send every `/t/<code>` and
  `/t/<code>/` to `/t/index.html` (the receiver page reads the code from the address), serve `404.html` for anything
  else, and add the response headers listed in `securityHeaders` in `next.config.ts` (a static export cannot send
  headers). The API must allow the site's origin in CORS.
- Receiver links are `/t/<code>` on the site's own origin. The receiver page also accepts `?c=<code>` and `#<code>`.
  The link preview (title, description, `share.png`) is the same for every code.
- Local check of the export: serve `web/out` with any static server on port 5173 that applies the same `/t/*`
  rule (the live API allows `http://localhost:5173` in CORS).
- `pnpm dev` (port 5173) keeps the `/api` proxy to the backend on 8787 when `NEXT_PUBLIC_API_BASE` is unset, and
  serves the security headers.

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

`/` whole trip, `/fog` Fog tonight (every city in the fog belt, thickest first), `/station` Station tonight,
`/record` Track record, `/rights` What you can do (options in the order they help, each rule with its source, tied
to the saved trip), `/how` How it works, `/watch/confirm` and `/watch/stop` (watch emails), `/t/<code>` receiver
view. Page code is in `src/v2/`, strings in `src/i18n/pages/v2.ts`, styles in
`src/styles/pages/v2.css`.

## Layout

- `src/App.tsx` the shell: language, theme, top bar, service notice, and the page for the route.
- `src/v2/` every screen: `V2Home` (Start and Answer), `RouteFog`, `CannotAssess`, `Keep` (watch and send),
  `Receiver`, `Station`, `Record` and `FogRecord`, `FogTonight`, `WhatYouCanDo`, `HowV2`; `api.ts` the `/api/v2` calls;
  `journey.ts` the headline rule and dates; `ui.tsx` labels, times and credits; `sample.ts` and `recorded/` the
  labelled sample and recorded answers.
- `src/api/` typed client with the short-lived cache; types re-exported from `../contracts/types.ts` via the
  `@contracts` alias, never redefined.
- `src/components/Lamps.tsx` the scene; `src/lib/lamps.ts` metres to lamps; `src/lib/fogwords.ts` visibility in words;
  `src/lib/privacy.ts` removes PNR, phone numbers, emails and booking references from pasted text before it is sent.
- `src/i18n/strings.ts` shell strings (the product name is `appName`); `src/i18n/pages/v2.ts` every screen's strings.
- `src/styles/tokens.css`, `app.css`, `pages/v2.css`.

## Gotchas

- `pnpm typecheck` uses `tsconfig.check.json` (the app's own sources). Next adds its generated route types to
  `tsconfig.json`, and those fail the unused-import checks once a route handler (the manifest) exists.
- Ticket reading (`/v2/parse`) is never cached in the browser: the pasted text can hold names and PNR.
- The security headers allow the microphone for this site only (`microphone=(self)`) and audio from the API origin
  (`media-src`); without both, hold to speak and the spoken answer fail silently.

- All times display in IST regardless of the device zone, because tickets are in IST.
- Verdicts always carry a shape (circle, diamond, triangle) and words as well as a colour.
- The scene's SVG uses `preserveAspectRatio="xMidYMax slice"`, so tall containers crop its sides: keep the vanishing
  point near the middle (x 500 of 1000) and lamp rows within about ±0.75 lateral units.
- Sheets use `<dialog>` with `@starting-style` transitions; a screenshot taken right after opening can catch the
  slide. Wait about a second.
- `next dev` would write an extra rules file (`AGENTS.md`) into the project; `agentRules: false` in `next.config.ts`
  stops it, and the file is ignored. The dev indicator is off (`devIndicators: false`).
- The interactive app renders in the browser only (`src/ClientApp.tsx`, `ssr: false`), so theme, language, saved
  trip and clock never cause hydration mismatches. The server renders the frame and, for `/t/<code>` receiver links,
  the link preview's title (it asks the API for the receiver view with a 5 s timeout and drops the times on failure).

## Security and privacy

- `/t/<code>` receiver codes must match `[A-Za-z0-9_-]{4,32}`; anything else gets a plain "link does not work"
  page that echoes nothing back and never reaches the API.
- Headers from `next.config.ts`: Content-Security-Policy (`script-src 'self' 'unsafe-inline'` because Next's
  hand-over scripts and the theme boot script are inline; no `unsafe-eval` in production; `connect-src` is
  `'self'` plus the `NEXT_PUBLIC_API_BASE` origin; `frame-ancestors 'none'`), `X-Content-Type-Options`,
  `Referrer-Policy`, `X-Frame-Options`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; `X-Powered-By` off.
- The only `dangerouslySetInnerHTML` is the static theme boot script in `app/layout.tsx`.
- A pasted ticket has PNR, booking references, phone numbers and email addresses removed on the device
  (`src/lib/privacy.ts`) before the parse request. Local storage holds only the trip's numbers, stations, dates and
  times; a receiver link carries only a short code.
- External links open with `rel="noreferrer"`.
- `NEXT_PUBLIC_API_BASE` is the only public variable and holds no secret. `FOGLINK_PREVIEW_SECRET` (server only,
  same value as the backend's) is sent as `x-foglink-preview` on link-preview calls so they get their own rate
  budget. `pnpm audit --prod`: no known
  vulnerabilities (17 Dec 2026).

## Shared-link previews

`/t/<code>` asks the backend for the receiver view (`GET /api/v2/share/:code`, 5 s limit) only to write the link
preview's title. Codes must match `[A-Za-z0-9_-]{4,32}`; anything else gets a plain page and never reaches the API.
Links from the v1 trip share (long encoded trips) now show that page.
