# Fog Link design system

One screen for a tired traveller on a cold platform at 5 am or in bed the night before. The design has one
memorable element, the trip timeline with its fog band; everything else stays quiet so the band, the verdict
and the countdowns carry the page.

## Tokens

All values live in `src/styles/tokens.css` as CSS custom properties. Components read only these; the few
literal pixel values left in `src/styles.css` are hairlines (1 to 3 px) and SVG geometry that is data.

| Group | Tokens | Notes |
|---|---|---|
| Surfaces | `--bg`, `--surface`, `--surface-2`, `--line`, `--scrim` | Fog paper by day (cool grey), night fog after dark (deep slate). |
| Text | `--ink`, `--muted` | `--muted` passes AA on every surface. |
| Accent | `--lamp`, `--lamp-ink`, `--lamp-soft`, `--on-lamp` | Sodium-lamp amber is reserved for time: the now line, deadlines and urgent countdowns, and example-time legs. Selection uses `--ink`. |
| Verdicts | `--safe`, `--tight`, `--risky` and `-soft` fills; `--lamp-green`, `--lamp-amber`, `--lamp-red`, `--lamp-off`, `--housing`, `--unlit` | A three-aspect railway signal. Lamp colours are fixed in both themes because they always sit on the dark housing. |
| Fog bands | `--fog-clear`, `--fog-mist`, `--fog-fog`, `--fog-dense`, `--fog-hi` (wisps) | Light theme: denser is darker. Dark theme: denser glows paler. |
| Focus | `--focus` | 3 px outline, 2 px offset. |
| Type | `--font`, `--font-num`, `--text-micro`, `--text-xs`, `--step--1` to `--step-4`, `--leading`, `--leading-hi`, `--leading-tight`, `--weight-*` | IBM Plex Sans with IBM Plex Sans Devanagari (one family, matched metrics). Times and countdowns use IBM Plex Sans Condensed with tabular figures. Hindi gets `--leading-hi` (1.62) for matras. |
| Space | `--space-1` (4) to `--space-8` (48), `--gutter`, `--measure` (62ch) | 4-point scale. |
| Radii | `--r-xs`, `--r-s`, `--r-m`, `--r-l`, `--r-pill` | Cards `l`, controls `m`, chips `pill`. |
| Elevation | `--shadow-1` | One level only; cards sit on the page, the sheet uses the scrim. |
| Motion | `--dur-fast`, `--dur-tick`, `--dur-pulse`, `--dur-reveal`, `--dur-drift`, `--dur-shimmer`, `--ease-out`, `--ease-linear` | Motion explains time: the band rolls in left to right, wisps drift, the now line moves, a countdown pulses at zero. All off under `prefers-reduced-motion`. |

## Contrast (WCAG 2, measured by `node scripts/contrast.mjs`)

| Pair | Use | Light | Dark | Target |
|---|---|---|---|---|
| `ink` on `bg` | body text on page | 13.26 | 15.71 | 4.5:1 |
| `ink` on `surface` | body text on cards | 15.24 | 13.97 | 4.5:1 |
| `muted` on `surface` | secondary text on cards | 6.58 | 7.08 | 4.5:1 |
| `muted` on `bg` | secondary text on page | 5.72 | 7.96 | 4.5:1 |
| `muted` on `surface-2` | secondary text on inset | 6.11 | 6.43 | 4.5:1 |
| `bg` on `ink` | primary button label | 13.26 | 15.71 | 4.5:1 |
| `safe` on `surface` | Safe verdict word | 5.78 | 8.84 | 4.5:1 |
| `tight` on `surface` | Tight verdict word | 6.05 | 10.12 | 4.5:1 |
| `risky` on `surface` | Risky verdict word | 6.22 | 6.47 | 4.5:1 |
| `safe` on `safe-soft` | on-time state chip | 5.03 | 7.15 | 4.5:1 |
| `tight` on `tight-soft` | delayed state chip | 5.38 | 8.56 | 4.5:1 |
| `risky` on `risky-soft` | cancelled state chip | 5.09 | 6.13 | 4.5:1 |
| `lamp-ink` on `lamp-soft` | soon countdown | 5.38 | 8.56 | 4.5:1 |
| `on-lamp` on `lamp` | now chip and critical countdown | 8.42 | 9.27 | 4.5:1 |
| `focus` on `surface` | focus ring (non-text) | 6.15 | 8.72 | 3:1 |
| `fog-mist` on `surface` | mist band (also height-coded) | 1.93 | 4.91 | none (not the only cue) |
| `fog-fog` on `surface` | fog band (non-text) | 3.19 | 7.89 | 3:1 |
| `fog-dense` on `surface` | dense fog band (non-text) | 5.70 | 12.96 | 3:1 |
| `lamp` on `surface` | now line (also labelled) | 2.06 | 8.07 | none (not the only cue) |

Every text pair passes AA (4.5:1) in both themes. The mist band (1.93:1 in light) and the now line in light
(2.06:1) are below 3:1 as graphics, so neither relies on colour: band height encodes density and every fog run
long enough is labelled in words; the now line carries a "Now 18:40" label.

## Primitives

| Primitive | Class / component | Variants and states | Accessibility |
|---|---|---|---|
| Button | `.btn` + `.btn-primary` / `.btn-ghost`, `.btn-compact`, `.linkish` | hover, focus-visible, disabled (busy) | Real `<button>`; 48 px tall (40 compact). |
| Chip button | `.chip-btn` | header actions | Icon buttons carry `aria-label`. |
| Segmented control | `.seg` | `aria-pressed` | Group with a label. |
| Badge | `.badge`, `.badge-example`, `.tag` | example time, rule status | Text, never colour alone. |
| Freshness badge | `FreshnessBadge` (`.fresh[data-f]`) | live, forecast, history, schedule, sample | A button that opens Sources at its credit line; dot shape differs per kind; fixture or sample data always shows "Sample". |
| Card | `.panel`, `.verdict`, `.leg`, `.option`, `.rule` | unsettled rule (dashed) | Sections labelled by their heading. |
| Sheet | `SourcesSheet` (`dialog.sheet`) | bottom sheet on phone, centred on desktop | Native modal dialog: focus trap, Escape closes. |
| Tabs | `.tabs` / `.tab` | selected | `tablist`, roving `tabindex`, arrow keys. |
| Field | `.field` | error text via `role="alert"` | Every input has a `<label>`; hints via `aria-describedby`. |
| Countdown | `Countdown` (`.countdown[data-u]`) | later, soon, critical, over | `role="timer"`; announced only at 2 h, 1 h, 30, 15, 5, 1 and 0 minutes. |
| Source link | `SourceLink` | outside link or plain text | Only http(s); `rel="noopener noreferrer"`; says it opens a new tab. |
| Signal | `Signal` | safe, tight, risky, unknown | Decorative; the verdict word is the accessible name. |
| Layout utilities | `.stack*`, `.mt-*`, `.mb-*`, `.measure`, `.bullets` | | Replace inline styles. |

## The timeline's visual grammar

- **Time** runs left to right on one scale (`createTimeScale`), in IST. Hour ticks thin out to keep labels
  44 px apart; days are named above the hours. On a phone the strip scrolls sideways and opens on the
  connection.
- **Fog** is one row per airport the trip touches, ordered as the traveller meets them. Height and colour both
  encode the band (clear is a line, mist 40 %, fog 70 %, dense full); runs of fog or dense fog are
  labelled in words. Observed hours are solid; forecast hours are a shade lighter after a dashed
  "Observed | Forecast" divider. A dashed outline over an hour means the forecast says it may briefly get
  worse (TEMPO or PROB). Where data ends, a marker says so. Sample data is hatched.
- **Legs** are solid blocks from expected departure to expected arrival; a dashed ghost shows the scheduled
  time when they differ. Example-time legs get a dashed lamp outline and "(Example time)".
- **Connection**: a bracket from arrival to the next departure, coloured by verdict, with a small signal and the
  word and minutes ("Tight, 85 min").
- **Deadlines**: amber diamonds on two label lanes, with a drop line; past ones are grey.
- **Now**: an amber line with a "Now HH:MM" chip at the foot, moving each second.
- Screen readers get a text summary of all of the above instead of the drawing.
