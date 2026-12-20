# Fog Link web app

Next.js 16 (App Router), React, TypeScript. A check of the whole trip on a fog night: give the plan any way
(ticket photo or PDF, pasted message or itinerary, voice, typed) and get, for every leg, whether it will run, how
late, whether each change holds, when you arrive, when to leave, and what to do if it goes wrong. Keep watching
through the night, and send a self-updating link to whoever meets you. English and Hindi. Design system:
`DESIGN.md`.

## Run

```bash
pnpm install
pnpm dev          # http://localhost:5173; /api is proxied to the backend on http://localhost:8787
```

To run against a deployed API instead of a local backend, set `NEXT_PUBLIC_API_BASE` for `pnpm dev` (the API must
allow `http://localhost:5173` in CORS).

The whole-trip endpoints (`/api/v2/...`) never fall back: when the API does not answer, the screen says so. The
shared reads (airport fog, past winters, rules, sources) try the API first and otherwise use a saved response from
`public/fixtures/` (copied from `../backend/fixtures` by `scripts/copy-fixtures.mjs` before dev and build) or
contract-shaped sample data from `src/mocks/`; both are labelled on screen.

## Check and test

```bash
pnpm typecheck              # tsconfig.check.json: the app's own sources
pnpm test                   # vitest
node scripts/contrast.mjs   # WCAG contrast table for the tokens (also in DESIGN.md)
```

## Production build (static files)

```bash
NEXT_PUBLIC_API_BASE=https://<api-id>.execute-api.<region>.amazonaws.com FOGLINK_SITE_URL=https://<site-origin> pnpm build
```

- Writes `web/out/`: every page as `<path>/index.html` (`/`, `/fog/`, `/station/`, `/record/`, `/rights/`,
  `/how/`, `/t/`, `/watch/confirm/`, `/watch/stop/`), `404.html`, `manifest.webmanifest`, `sw.js`, icons and
  `share.png`. No server runs at request time.
- `NEXT_PUBLIC_API_BASE` (required, https) is compiled into the bundle; the app calls `${NEXT_PUBLIC_API_BASE}/api/...`.
  `FOGLINK_SITE_URL` is the public origin, used for absolute URLs in link previews.
- The hosting must serve `/<path>/index.html` for `/<path>/` and `/<path>`, send every `/t/<code>` to
  `/t/index.html` (the receiver page reads the code from the address), serve `404.html` for anything else, and add
  the response headers in `securityHeaders` in `next.config.ts` (a static export cannot send headers). The API must
  allow the site's origin in CORS.
- How the files are published (bucket, CDN, headers policy) is in `../infra/README.md`.

## Where things are

- `app/` routes: each page renders `src/ClientApp.tsx`, which loads the app in the browser only (no hydration
  mismatches from theme, language, saved trip or clock). `app/t/page.tsx` is the one static receiver page.
- `src/App.tsx` the shell: language, theme, top bar and menu, service notice, the page for the route.
- `src/v3/` (named for the third design): the answer as a departure board. `AnswerV3.tsx` the answer page,
  `Verdict.tsx` the trip verdict and its answers, `LegSheet.tsx` the leg record, `parts.tsx` the shared board parts
  (level mark, run tally, ten dots, data label, board row, change row, risk row, announcement), `model.ts` what each
  row shows.
- `src/v2/` (named for the second API contract, `/api/v2`): every other screen and the trip logic. `V2Home.tsx` the
  home route (Start, confirm, answer), `Start.tsx` reading and confirming the plan, `CannotAssess.tsx`, `Keep.tsx`
  (watch and send), `Receiver.tsx` (`/t/<code>`), `Station.tsx`, `FogTonight.tsx`, `Record.tsx` and
  `FogRecord.tsx`, `WhatYouCanDo.tsx` (If it goes wrong), `HowV2.tsx` (How it works), `RouteFog.tsx`, `Search.tsx`;
  `api.ts` the `/api/v2` calls, `journey.ts` dates, trips and the headline rule, `risk.ts` reading the risks,
  `ui.tsx` labels, times and credits, `sample.ts` and `recorded/` the labelled sample and recorded answers.
- `src/api/` typed client with the short-lived cache; types come from `../contracts/types.ts` through the
  `@contracts` alias and are never redefined.
- `src/components/` the scene (`Lamps.tsx`), sheet, menu, icons; `src/lib/` lamps maths, fog words, time helpers,
  privacy (removes PNR, phone numbers, emails and booking references from pasted text before it is sent).
- `src/i18n/` the shell strings (`strings.ts`; the product name is the one key `appName`) and each page's strings
  (`pages/`), every key in English and Hindi.
- `src/styles/` tokens, the shell, and one stylesheet per page group (`pages/`).

## Gotchas

- `pnpm typecheck` uses `tsconfig.check.json`. Next adds its generated route types to `tsconfig.json`, and those
  fail the unused-import checks.
- Ticket reading (`/v2/parse`) is never cached in the browser: the pasted text can hold names and PNR.
- The security headers allow the microphone for this site only (`microphone=(self)`) and audio from the API origin
  (`media-src`); without both, hold to speak and the spoken answer fail silently.
- All times display in IST whatever the device zone, because tickets are in IST.
- Every level carries a shape (circle, diamond, triangle) and a word as well as a colour.
- The scene's SVG uses `preserveAspectRatio="xMidYMax slice"`, so tall containers crop its sides: keep the vanishing
  point near the middle and lamp rows within about ±0.75 lateral units.
- Sheets use `<dialog>` with `@starting-style` transitions; a screenshot taken right after opening can catch the
  slide. Wait about a second.
- `agentRules: false` in `next.config.ts` stops `next dev` writing an extra rules file into the project; the dev
  indicator is off.
- The dev server cannot serve `/t/<code>` (that rewrite lives in the CDN); use `/t/?c=<code>` locally.

## Security and privacy

- Receiver codes must match `[A-Za-z0-9_-]{4,32}`; anything else gets a plain "link does not work" page that echoes
  nothing back and never reaches the API.
- Headers (`securityHeaders` in `next.config.ts`): Content-Security-Policy (`script-src 'self' 'unsafe-inline'`
  for Next's hand-over scripts and the theme boot script; no `unsafe-eval` in production; `connect-src` is `'self'`
  plus the `NEXT_PUBLIC_API_BASE` origin; `frame-ancestors 'none'`), `X-Content-Type-Options`, `Referrer-Policy`,
  `X-Frame-Options`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; `X-Powered-By` off.
- The only `dangerouslySetInnerHTML` is the static theme boot script in `app/layout.tsx`.
- Local storage holds only the trip's numbers, stations, dates and times; a receiver link carries only a short code.
- `NEXT_PUBLIC_API_BASE` is the only public variable and holds no secret.
