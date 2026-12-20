# Fog Link design system

Fog is visibility, so the interface shows it literally: a foggy Indian railway platform at night (or a runway, when
you arrive by air), its sodium lamps receding into the distance and the fog swallowing them from the far end. The
scene fills the screen; the words sit on it. Everything else stays quiet so that one image is remembered. The product
is a check of the whole trip on a fog night: will each leg run, how late, will each change hold, and when to leave.

Tokens live in `src/styles/tokens.css`; components and layout in `src/styles/app.css`.

## Principles

1. **One verdict, one action, one picture per screen.** The answer leads with the trip verdict, a sentence a parent
   could read over your shoulder, with its count drawn under it. Detail (each leg's record, fog along the route,
   rules, sources) is one tap away in a sheet.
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
`--miss`, and the scene's `--sc-*` colours). **Night is the default** (page `#0A0E26`): sodium lamps glowing in fog
is the product's image, and the traveller's moments (10 pm the night before, 5 am on the platform) are dark. Day is
dawn haze with a peach horizon and the lamps still on.

- Tight `#B4540F` measures 4.19:1 on Haze, so it is used only for the shape and large type. Small Tight text uses
  `--tight-text` `#A64B0B` (4.87:1).
- Night verdict colours are lighter tints: Clear `#4CC38A`, Tight `#F2A25C`, Miss `#FF7A80`.

### Contrast (measured, `node scripts/contrast.mjs`)

| Theme | Pair | Use | Ratio | Target |
|---|---|---|---|---|
| day | ink #17203b on bg #e8ecef | text on the page | 13.53 | 4.5 |
| day | ink-2 #4a536b on bg #e8ecef | secondary text on the page | 6.45 | 4.5 |
| day | ink #17203b on bg-raised #f6f8f9 | text on a sheet or field | 15.09 | 4.5 |
| day | ink-2 #4a536b on bg-raised #f6f8f9 | secondary text on a sheet or field | 7.19 | 4.5 |
| day | clear #17764f on bg #e8ecef | Safe words and spare time | 4.73 | 4.5 |
| day | tight-text #a64b0b on bg #e8ecef | Tight words (small text) | 4.87 | 4.5 |
| day | tight #b4540f on bg #e8ecef | Tight shape and large type | 4.19 | 3 |
| day | miss #b3262e on bg #e8ecef | Likely-miss words | 5.47 | 4.5 |
| day | on-board #17203b on board #ffd21f | text on the Board-yellow action | 11.09 | 4.5 |
| day | ink #17203b on sc-sky-top #9fadc1 | top bar over the sky | 7.06 | 4.5 |
| day | ink #17203b on sc-sky-low #e4e2df | text near the horizon | 12.44 | 4.5 |
| day | ink #17203b on sc-platform #aeb6c1 | caption over the platform floor | 7.86 | 4.5 |
| day | ink #17203b on sc-fog #e8ebee | caption over thick fog | 13.44 | 4.5 |
| day | sc-sign-ink #111522 on sc-sign #f6c90e | lettering on the station board | 11.51 | 4.5 |
| night | ink #e8ecef on bg #0a0e26 | text on the page | 16.01 | 4.5 |
| night | ink-2 #a7b0c6 on bg #0a0e26 | secondary text on the page | 8.76 | 4.5 |
| night | ink #e8ecef on bg-raised #141a38 | text on a sheet or field | 14.32 | 4.5 |
| night | ink-2 #a7b0c6 on bg-raised #141a38 | secondary text on a sheet or field | 7.83 | 4.5 |
| night | clear #4cc38a on bg #0a0e26 | Safe words and spare time | 8.59 | 4.5 |
| night | tight-text #f2a25c on bg #0a0e26 | Tight words (small text) | 9.15 | 4.5 |
| night | tight #f2a25c on bg #0a0e26 | Tight shape and large type | 9.15 | 3 |
| night | miss #ff7a80 on bg #0a0e26 | Likely-miss words | 7.56 | 4.5 |
| night | on-board #17203b on board #ffd21f | text on the Board-yellow action | 11.09 | 4.5 |
| night | ink #e8ecef on sc-sky-top #03061a | top bar over the sky | 16.92 | 4.5 |
| night | ink #e8ecef on sc-sky-low #111839 | text near the horizon | 14.57 | 4.5 |
| night | ink #e8ecef on sc-platform #141936 | caption over the platform floor | 14.46 | 4.5 |
| night | ink #e8ecef on sc-fog #1d1e38 | caption over thick fog | 13.65 | 4.5 |
| night | sc-sign-ink #0d1020 on sc-sign #e9bd0d | lettering on the station board | 10.57 | 4.5 |

Text over the scene sits where the scene has faded into the page colour (the stage's gradient scrim: left side on wide
screens, bottom on phones). The caption is the one text placed on the scene itself, so it uses full ink and is
measured against the scene's own colours above.

## Type

One family across both scripts: **Anek Latin** and **Anek Devanagari** (variable weight 100 to 800, width 75 % to
125 %), self-hosted from `@fontsource-variable` (`wdth.css` files, which carry both axes). English pages lead with
Anek Latin, Hindi pages with Anek Devanagari, so each script gets its own drawing of the same design.

Width carries the role:

| Role | Width | Weight | Size |
|---|---|---|---|
| The answer | 106 % (`--w-semiwide`) | 680 | `--t-answer` clamp 2.6 to 4.4 rem, tracking -0.03em |
| Start question | 100 % | 640 | `--t-hero` clamp 2.4 to 4.2 rem, tracking -0.03em |
| Caption figure | 112 % (`--w-wide`) | 650 | 17 px phone, 24 px wide |
| Reading | 100 % | 420 | 17 px body, 20 px answer detail |
| Times, countdowns, board text | 76 % (`--w-condensed`), 88 % for the action | 600 to 680 | as context |

Tabular numerals everywhere. Sentence case everywhere; no all-caps, no labels above headings, no monospace.
Hindi gets more line height (1.6 body, 1.16 to 1.18 display) for the matras.

Scale: 14 (the smallest step, `--t-13`), 15, 17, 20, 24 px, then fluid 32, the leave time and the hero. The smallest
step is used for source labels, credits and tool labels.

## Space, shape, motion

- Space: 4-point steps `--s-1` 4 px to `--s-9` 96 px. Gutter 20 px (phone), 32 px (640 px+), 56 px (1024 px+).
- Shape: `--r-sign` 6 px for the Board-yellow action, `--r-field` 10 px for fields and small buttons, `--r-sheet`
  22 px for sheets.
- Motion tokens: `--ease-out` (0.23, 1, 0.32, 1), `--ease-drawer` (0.32, 0.72, 0, 1); press 120 ms, state 280 ms,
  sheet 420 ms, lamp warm-up 1100 ms with 130 ms between lamps, fog drift 90 s. Transform and opacity only.
- One orchestrated moment: on load the lamps light one by one from near to far, with the short flicker of a sodium
  lamp warming up. Fog banks drift slowly. Dragging the delay changes the lamps and the answer at once (280 ms
  opacity fade). Sheets slide up (phone) or in from the right (wide). Reduced motion: no lamp sequence, no drift,
  sheets appear without sliding.

## The scene (`src/components/Lamps.tsx`, `src/lib/lamps.ts`)

- A world in metres: the camera stands on the platform (or runway) one unit up, looking down the line of lamps. Twelve
  lamps at 30, 120, 240, 400, 600, 850, 1150, 1500, 2000, 2600, 3400 and 4500 m. 5,000 m shows all twelve, 300 m
  three, 50 m one (unit-tested, `visibleLampCount`).
- **Layered fog.** Everything is drawn far to near in about 50 slices of distance. After each slice a fog layer with
  opacity `1 - exp(-2.4 x slice length / visibility)` is laid over everything behind it, so the fog thickens with
  distance exactly as the visibility says, and the layers add up to one layer over the whole path (unit-tested,
  `fogLayer`). Glow (halos, light beams, bulbs) is drawn last, dimmed by `transmission`, because light scatters in
  fog: a lamp half lost in fog still glows.
- **Station:** platform floor with the yellow edge stripe, canopy and pillars, hanging sodium lamps with light beams
  and wet reflections on the floor, two rails and sleepers, poles beyond the platform end, and the yellow name board
  with the station's name in Hindi above English, as on Indian Railways boards, from the trip's change station.
- **Airport:** runway with threshold bars and centreline, two rows of edge lights, a control tower and terminal off
  in the fog.
- The trip shows the place you arrive at, at the time you get there: a platform when a train brings you in, a runway
  when a flight does. The caption on the scene states the place, time and visibility (or, with no forecast yet, how
  often it was foggy at that hour in past winters, from the API's own figures).
- Decorative for assistive technology (`aria-hidden`); a screen-reader sentence states what it shows.
- SVG and CSS only; no filters, no libraries. Load: lamps light one by one with a sodium flicker. Fog banks drift.
  Reduced motion: still.

## Layout

- **Phones:** one column. The scene sits at the top and fades into the page (shorter on the answer when the plan rail
  is shown). On the answer and the confirm screen the action bar is fixed at the bottom and the page pads for it.
- **Wide screens (1100 px and up):** the answer has the plan rail on top, a 420 px verdict column on the left with
  the scene in the flow at its foot (never behind words), and a panel on the right for what could go wrong and the
  board; sheets open as a 480 px panel from the right. Other pages keep one reading column with the scene beside or
  above it.

## Pages

| Address | Page | Built from |
|---|---|---|
| `/` | Start ("Will your trip go to plan?"), confirm ("3 trips, 6 legs. Is this right?"), the answer, cannot say | composer, board rows, verdict, announcement, risk rows, leg sheet |
| `/t/<code>` | Receiver: when the person meeting you should leave | verdict (leave time as hero), stepper, level mark for the trip's top risk |
| `/station/` | Station tonight: late trains at one station as a departure board | board columns: due, train, late by, platform |
| `/fog/` | Fog tonight: every city thickest first | large visibility figure, five-step fog scale, data labels |
| `/record/` | Track record: what we said against what happened | three bands each led by one number; misses listed |
| `/rights/` | If it goes wrong: rules by situation, the saved trip's first | folded rows with the rule quote and its source |
| `/how/` | How it works: reads, looks up, decides, tells; the AWS services; what it cannot do | a four-step line, a two-column list |

Every page has its own loading outline with a line of words, one sentence and one action when empty or failed, and
a data label on every figure. When the live service does not answer, one Board-yellow notice says so.

## The answer: the plan as a departure board

The product is a check of the whole trip, not one leave time: will each leg run, how late, will each change hold,
when you arrive, when to leave, and what to do if it goes wrong. The hero of the answer is the trip verdict (its level
and one sentence naming the biggest risk, with the count drawn under it), then "the answers" to those questions, one
line each, with the leave time among them in Sodium. The receiver page keeps the leave time as its hero, because that
person's one question is when to leave.

The product answers a whole plan, not one train. Its structure is the station departure board: one row per leg in
travel order, each with time, number, places and a status. Risk is the status column. The station announcement is
the advice. The fog platform scene stays the one picture; the board is the one structure.

The Answer page (`src/v3/AnswerV3.tsx`, verdict in `src/v3/Verdict.tsx`), phone order: plan rail, the trip verdict and the answers, the
announcement, what could go wrong (at most three risks; more open in place; an all-low trip is one calm line), your
journey (the board, with change rows between legs and a "weakest link" tag in place of a separate card), three quiet
links that open sheets, one sources line, and the fixed action bar. Target: two phone screens for one train, three for
a three-leg trip. Wide (1100 px and up): the plan rail on top, a sticky 420 px verdict column on the left with the
scene low beneath it, risks and the board in a panel on the right; sheets open as a 480 px panel from the right.

Shared components (`src/v3/parts.tsx`, levels and facts worked out in `src/v3/model.ts`):

| Component | What it is |
|---|---|
| Level mark | shape, word and colour together: ● Low (Clear), ◆ Medium (Tight), ▲ High (Miss) |
| Run tally | a count as marks: up to 20 runs one square each, counted ones filled first; more than 20, one bar split in proportion with both numbers at its ends; the words always follow; never a percent |
| Ten dots | "N mornings in 10"; zero is said ("fog is rare here at this hour"), never drawn |
| Data label | the small tag after a figure: live, forecast, history, estimate, timetable, sample; one outline style, lower case, never filled; source on hover |
| Board row | time, number, from to, level mark; a second line with the one fact that matters; the row opens the leg sheet |
| Change row | between two board rows, indented: level, "Change at Bengaluru airport", spare minutes and the lateness that breaks it |
| Risk row | level, the API's sentence without the flight caveat, its tally or dots, its label; the caveat once at the foot |
| Announcement | Board-yellow left rule, the move as heading, the check's first line in view, the rest in place behind "If it does not run" |
| Sheet | the only raised surface: leg record, route fog, if it goes wrong, how it was worked out, sources |
| Action bar | phone only, fixed; the page pads for it so it never covers content; on wide screens the actions sit in the verdict column |
| Plan rail | one chip per trip with its level; the chosen trip is filled; a later trip shows its board and recorded risks, and when checking opens |

Motion: one moment. The verdict settles in (opacity and 8 px rise, 240 ms), then the board rows follow 40 ms apart,
once.
Sheets slide. Reduced motion: none of it.

## Data labels

Every number carries a small source label (`.tag`, one outline style, lower case, never filled): live is a filled dot, forecast a ring, history three bars,
estimate a diamond, timetable a square, and sample a hatched mark inside a dashed outline, so sample data never
looks like the rest. The sample trip also carries a dashed banner.

## Voice

A calm person who knows the railways. "One serious risk on this trip: 11905 was cancelled on 3 of its last 14
recorded runs." "Not yet. Leave at 3:40." "Leave now, by 12:25 at the latest." "We cannot give
a leave time for this trip." No jargon on first view (no METAR, RVR, exposure score). Every on-screen sentence is
worded in the app from the API's codes (move kinds, reason codes, labels), or is the API's own sentence in the asked
language; neither decides anything. Hindi is written as people speak it ("अभी नहीं। रात 3:40 पर निकलिए।").

## What to avoid

The rejected look in any form: navy panels, cards in cards, pills, a traffic light, chart dashboards, small grey
text. Also: cream with serif and terracotta, near-black with one acid accent, identical rounded cards with soft
shadows, gradient washes as decoration, all-caps labels, monospace labels, arrows on buttons, emoji as icons. The one
exception to all-caps is the station board's column heads, as on a real departure board.
