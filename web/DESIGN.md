# Fog Link design system

Fog is visibility, so the interface shows it literally: a line of lamps receding into the distance, with fog
swallowing them from the far end. Everything else stays quiet so that one image is remembered. The product is one
screen, the trip; the landing screen exists to get you there.

Tokens live in `src/styles/tokens.css`; components and layout in `src/styles/app.css`.

## Principles

1. **One answer, one action, one picture per screen.** The answer is a sentence a parent could read over your
   shoulder. Detail (arithmetic, fog history, rules, sources) is one tap away in a sheet.
2. **Organised by the journey, not by features.** The journey line runs top to bottom in the order you travel.
3. **Thumb first.** On phones the primary action is fixed at the bottom; nothing important sits in the top corners.
4. **Trust shown quietly.** "Forecast, checked 00:30" next to the answer, tap for the source. Sample or saved data is
   always labelled in words. Example trips say so.
5. **No boxes inside boxes.** Sections are separated by space and by the journey line. The only raised surface is
   the sheet. The only filled block is the Board-yellow action.

## Colour

| Name | Hex | Role |
|---|---|---|
| Haze | `#E8ECEF` | day page, the colour of fog itself |
| Indigo ink | `#17203B` | day text; night page is `#0E1530` |
| Sodium | `#F4A63A` | lamp glow, "now", small markers. Never text on Haze |
| Board yellow | `#FFD21F` with ink text | the one primary action, like a station name board |
| Clear / Tight / Miss | `#17764F` / `#B4540F` / `#B3262E` | verdict, always with words and a shape |
| Fog white | `#FFFFFF`-ish at varying opacity | fog layers (`--veil`) |

Roles per theme (`--bg`, `--bg-raised`, `--ink`, `--ink-2`, `--rule`, `--clear`, `--tight`, `--tight-text`,
`--miss`, scene colours). Day is the default (dawn haze); night is deep indigo with the lamps glowing.

- Tight `#B4540F` measures 4.19:1 on Haze, so it is used only for the shape and large type. Small Tight text uses
  `--tight-text` `#A64B0B` (4.87:1).
- Night verdict colours are lighter tints: Clear `#4CC38A`, Tight `#F2A25C`, Miss `#FF7A80`.

### Contrast (measured, `node scripts/contrast.mjs`)

| Theme | Pair | Use | Ratio | Target |
|---|---|---|---|---|
| day | ink on bg | text on the page | 13.53 | 4.5 |
| day | ink-2 `#4A536B` on bg | secondary text | 6.45 | 4.5 |
| day | ink on bg-raised `#F6F8F9` | sheets and fields | 15.09 | 4.5 |
| day | ink-2 on bg-raised | secondary text in sheets | 7.19 | 4.5 |
| day | clear on bg | Safe words | 4.73 | 4.5 |
| day | tight-text on bg | Tight words | 4.87 | 4.5 |
| day | tight on bg | Tight shape, large type | 4.19 | 3 |
| day | miss on bg | Likely-miss words | 5.47 | 4.5 |
| both | ink on Board yellow | primary action | 11.09 | 4.5 |
| day | ink on scene near ground `#AAB3BF` | text over the scene, worst case | 7.59 | 4.5 |
| day | ink on scene sky `#CFD7DF` | top bar over the sky | 11.05 | 4.5 |
| night | ink `#E8ECEF` on bg | text on the page | 15.13 | 4.5 |
| night | ink-2 `#A7B0C6` on bg | secondary text | 8.27 | 4.5 |
| night | ink on bg-raised `#18203F` | sheets and fields | 13.42 | 4.5 |
| night | clear / tight / miss on bg | verdict words | 8.11 / 8.64 / 7.14 | 4.5 |
| night | ink on scene near ground `#060A1A` | text over the scene | 16.58 | 4.5 |
| night | ink on scene sky `#060A1D` / `#1C2450` | top bar | 16.54 / 12.47 | 4.5 |

Text over the scene is placed where the scene has faded into the page colour (`.scene-fade`, deeper behind the
answer on wide screens), so a lamp's halo is never behind text.

## Type

One family across both scripts: **Anek Latin** and **Anek Devanagari** (variable weight 100 to 800, width 75 % to
125 %), self-hosted from `@fontsource-variable` (`wdth.css` files, which carry both axes). English pages lead with
Anek Latin, Hindi pages with Anek Devanagari, so each script gets its own drawing of the same design.

Width carries the role:

| Role | Width | Weight | Size |
|---|---|---|---|
| The answer | 122 % (`--w-widest`) | 780 | `--t-answer` clamp 2.6 to 4.6 rem |
| Landing question | 122 % | 760 | `--t-hero` clamp 2.5 to 4.9 rem |
| Section titles, live figure | 114 % (`--w-wide`) | 680 to 700 | 20 px, `--t-32` |
| Reading | 100 % | 420 | 17 px body, 20 px answer detail |
| Times, countdowns, board text | 76 % (`--w-condensed`), 88 % for the action | 600 to 680 | as context |

Tabular numerals everywhere. Sentence case everywhere; no all-caps, no labels above headings, no monospace.
Hindi gets more line height (1.6 body, 1.16 to 1.18 display) for the matras.

Scale: 13, 15, 17, 20, 24 px, then fluid 32, answer and hero. 13 px is used only for the tool labels in the action
bar and the slider's stretch names.

## Space, shape, motion

- Space: 4-point steps `--s-1` 4 px to `--s-9` 96 px. Gutter 20 px (phone), 32 px (640 px+), 56 px (1024 px+).
- Shape: `--r-sign` 3 px for fields and buttons (squared like a sign), `--r-sheet` 22 px for sheets only.
- Motion tokens: `--ease-out` (0.23, 1, 0.32, 1), `--ease-drawer` (0.32, 0.72, 0, 1); press 120 ms, state 280 ms,
  sheet 420 ms, lamp warm-up 1100 ms with 130 ms between lamps, fog drift 90 s. Transform and opacity only.
- One orchestrated moment: on load the lamps light one by one from near to far, with the short flicker of a sodium
  lamp warming up. Fog banks drift slowly. Dragging the delay changes the lamps and the answer at once (280 ms
  opacity fade). Sheets slide up (phone) or in from the right (wide). Reduced motion: no lamp sequence, no drift,
  sheets appear without sliding.

## The lamps (`src/components/Lamps.tsx`, `src/lib/lamps.ts`)

- Twelve lamps at 30, 120, 240, 400, 600, 850, 1150, 1500, 2000, 2600, 3400 and 4500 m, projected in perspective
  to a horizon. A lamp is counted as visible when it is no further than the visibility: 5,000 m shows all twelve,
  300 m shows three, 50 m shows one (unit-tested).
- Each lamp fades with distance as exp(-2.4 d / visibility), never below 0.28 within the visibility, and to nothing
  within a further quarter of it. Fog density (0 at 5,000 m, 1 at 50 m, log scale) drives the veil, the drifting
  fog banks, the halo size and whether the skyline shows.
- Structure (posts, bulbs, ground) is drawn under the fog veil; the glow is drawn above it, because light scatters
  in fog: a lamp half lost in fog still glows.
- Variants: `station` (platform lamps on posts, platform edge, rails) and `airport` (two rows of runway edge
  lights, centreline). The trip uses the variant of the change point (airport when a flight is involved).
- Decorative for assistive technology (`aria-hidden`); the visibility is always stated in text, and the trip screen
  has a screen-reader sentence describing the scene.
- SVG plus CSS only. No canvas, no libraries, no filters (soft halos are radial gradients).

## Screens (phase 1)

**Landing.** The lamps showing Delhi airport at 07:00 from the live forecast; "Delhi airport, today at 07:00. You'll
see about 600 m." with the current observation and a link to the source. The question, one input (paste a ticket,
or type a flight number, with Today/Tomorrow for a number), two example trips as plain links, three lines on how
it works. Wide screens: words on the left, the lamps filling the right.

**Trip.** Scene at the change point, at the time you get there. A shape and the place ("Your change at New
Delhi"), the answer very large, one sentence of detail, the trust line. Then the journey line (stops, times, the fog
at each stop when you are there, as five small lamps and words), the "If the train runs late" slider (the track is
coloured by the API's thresholds), safer options with "Use this" when the answer is not Safe, and links to the Why,
Your rights and Sources sheets. Fixed action bar: the Board-yellow action with its countdown, Watch and Share.
Wide screens: scene, answer and action fixed on the left; the journey scrolls on the right.

## Voice

A calm person who knows the railways. "It's tight." "You'll make it." "You'll probably miss this flight." "If the
train is 16 minutes late, you miss the flight." "Have a backup ready by 07:30." No jargon on first view (no METAR,
RVR, CAT III, exposure score); the API's own sentences, with those terms, are in the Why sheet. The on-screen
sentences are composed in `src/lib/answer.ts` from the API's structured fields (verdict, buffer, needed minutes,
delay thresholds, forecast points), never from its prose, and never decide anything themselves. Hindi is written as
people speak it ("समय कम है।", "ट्रेन 16 मिनट लेट हुई तो फ़्लाइट छूट जाएगी।").

## What to avoid

The rejected look in any form: navy panels, cards in cards, pills, a traffic light, chart dashboards, small grey
text. Also: cream with serif and terracotta, near-black with one acid accent, identical rounded cards with soft
shadows, gradient washes as decoration, all-caps labels, monospace labels, arrows on buttons, emoji as icons.
