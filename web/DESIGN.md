# Fog Link design system: "Through the fog"

Fog is what this product is about, and fog is measured as how far you can see. So visibility is the design system:
what we are sure of is sharp, dark and near; what is uncertain is literally seen through haze; a risk is a signal lamp
glowing through fog. The page is light, luminous and calm: a fog bank, not a dark dashboard. The product is a check of
the whole trip: will each leg run, how late, will each change hold, when you arrive, when to leave, and what to do if
it goes wrong.

Tokens live in `src/styles/tokens.css`; the identity layer in `src/styles/fog.css` (loaded last); the shell in
`src/styles/app.css`; each page group has its own stylesheet in `src/styles/pages/`.

## Principles

1. **Certainty as sharpness.** Text is never blurred. Uncertainty is drawn in graphics only: a range is a band that
   feathers at its ends, an uncertain leg is a line that breaks into dashes, a far-off trip is fainter.
2. **One verdict, one lamp, one action per screen.** The answer leads with the trip verdict, a sentence a parent could
   read over your shoulder, beside a signal lamp in the level's colour. Detail is one tap away in a sheet.
3. **Organised by the journey.** The journey is a line of stops in travel order; a risk hangs off the stop it belongs
   to.
4. **Trust shown quietly.** Every figure carries a data label (a mark and a lowercase word); sample or saved data says
   so in words.
5. **Nothing raised but what must be.** Sections are separated by space and one hairline. Only sheets, the action bar
   and the conversation panel are raised: frosted Mist with a hairline edge.

## Theme: dusk, in a day-fog colourway

The theme was chosen by naming the material (fog at night on a railway platform), the audience (travellers and the
people meeting them, often anxious, often on a phone), the use (one decision: when to leave, what to do) and the tone
(calm, exact). That is dusk: fog, periwinkle and apricot, glass. We use it on a light ground, because the traveller's
fog is pale, not dark: the fog is cool blue-slate, the sky above it faintly periwinkle, the horizon faintly apricot.

### Tokens (`src/styles/tokens.css`, oklch; every colour and font goes through them)

| Token | Value | Role |
|---|---|---|
| `--color-paper` | oklch(95.5% 0.008 262) | fog: the page |
| `--color-paper-2` | oklch(98% 0.005 262) | mist: raised glass planes |
| `--color-paper-3` | oklch(91% 0.012 264) | deeper fog |
| `--color-ink` | oklch(17.5% 0.02 268) | dusk's slate as ink: text and sharp things |
| `--color-muted` | oklch(42% 0.02 266) | secondary text |
| `--color-rule` | oklch(84% 0.015 264) | hairlines |
| `--color-far` | oklch(64% 0.02 264) | decorative lines only |
| `--signal-calm` | oklch(62% 0.13 274), periwinkle | low, safe, done: shapes and the lamp |
| `--signal-calm-glow` | oklch(77% 0.09 274) | periwinkle as a fill or glow |
| `--signal-wait` | oklch(83% 0.095 62), apricot | medium and warmth: fills and glows only, never text on paper; words beside it are ink |
| `--signal-stop` | oklch(58% 0.21 28), coral red | High only |

**The red exception.** Dusk allows two signals; a trip needs three levels. Red is the one stated exception and means
one thing: High (its lamp, its triangle, the cancelled squares). Green is not in the palette: low is periwinkle.

The older names (`--fog`, `--mist`, `--ink-c`, `--slate`, `--steel`, `--rail-c`, `--red`, `--sodium`, `--green`)
alias these tokens, so every rule reads from the theme. Tailwind's theme maps the same variables (one source).

### Contrast (measured from screenshots with the text hidden, colours converted from oklch)

| Pair | Ratio |
|---|---|
| ink on paper | 16.6:1 |
| muted on paper | 7.4:1 |
| muted on paper-3 | 6.5:1 |
| paper-2 on ink (the primary button) | 17.9:1 |
| periwinkle shape on paper | 3.3:1 (shapes only, always with an ink word) |
| coral red shape on paper | 4.2:1 (shapes only) |
| apricot on paper | 1.5:1 (fill only, with an ink edge and an ink word) |
| worst text over the shader and the lamp, answer page | 6.36:1 wide, 5.65:1 phone |
| worst text over the shader, Start | 5.74:1 wide, 5.19:1 phone |

## Type

**Wix Madefor Display** (variable, weight 600, tracking -0.025em) for Latin headlines; **Wix Madefor Text** for
reading. Wix has no Devanagari, so Hindi is **Anek Devanagari** at the same weight (600 for headlines, line height
1.2 so the matras never clip). Self-hosted from `@fontsource-variable`. Numbers tabular everywhere. Sentence case; no
eyebrow labels, no tracked capitals, no middle-dot strings, no single italic word in a heading. Headlines wrap
balanced.

## Surfaces

Smoked glass for raised planes only (the conversation panel, the composer, sheets, the action bar, the confirm side
plane): paper-2 at 72%, 22 px backdrop blur, a lit 1 px top edge. Never glass on glass. Radius 18 for panels and
sheets, 10 for controls and cards; a pill shape only for the trip rail's sliding indicator and the language switch.
Hairlines in `--color-rule`. No shadows except one soft one under sheets.

## Component library

Our own, built on the tokens above, in React with plain CSS and Tailwind utilities. No third-party component library:
a library that ships its own reset and theme CSS would fight the global styles and the motion system. Components and
their states are listed under "Components and their states".

**Tailwind (v4, theme and utilities only, no preflight).** Utilities sit in CSS layers; the existing stylesheets are
unlayered on purpose, so finished components keep their styles and utilities style the markup written with them.
Written in Tailwind: the attachment chip in the composer, and anything new from here on. Still plain CSS:
`tokens.css`, `app.css`, `fog.css`, `motion.css` and the page stylesheets in `styles/pages/`. The rest moves over
after the hackathon.

## Shape and motion

- Space: 4-point steps `--s-1` 4 px to `--s-9` 96 px. Gutter 20 px on a phone, 56 px wide.
- Radius: 8 px for buttons (`--r-sign`), 10 px for frosted planes (`--r-sheet`). No pills, no outlined chips, no
  shadows, no gradient buttons.
- Buttons: primary is solid Ink with Mist text; secondary is text with an underline that thickens on hover. Focus is a
  2 px Ink ring with a 2 px Mist gap; headings that receive focus by script show none.
- Motion lives in `src/styles/motion.css` (tokens and every motion) and `src/fx/motion.tsx` (the pieces that need
  code). See "Motion" below.

## Shader layers (`src/fx/`)

- **Ground** (`Ground.tsx`): one fixed canvas behind every page, a mesh-gradient shader (`@paper-design/shaders-react`,
  pinned 0.0.84, Apache-2.0) in five fog greys at speed 0.12, at 72% over the CSS horizon. Pixel count capped at one
  million wide and 400,000 on phones, pixel ratio 1; paused when the tab is hidden; one still frame under reduced
  motion; the CSS ground shows wherever WebGL is missing.
- **Lamp** (`LampGlow.tsx`): a smoke-ring shader in the level colour behind the answer's lamp disc and the receiver's
  leave time, feathered by a radial mask, at 50%; mounted only at 1100 px and up (phones keep the CSS halo); it shifts
  a few pixels with the pointer.

## Motion

Tokens: quick 120 ms, base 200, slow 360, clear 700; one ease `cubic-bezier(.2,.8,.2,1)` and one spring; distance
6/12 px; blur 4/8 px. Only transform, opacity and filter move (accordions use grid rows). State is always in the
DOM text. Under reduced motion every animation and transition runs in 1 ms: everything is in its final state.

| Motion | Where |
|---|---|
| Clearing words: each word from an 8 px blur to sharp, total capped | the verdict (900 ms), conversation replies, Start's question, cannot say |
| Press dip to 0.97; hover fades in at 120 ms and out at 360 ms | every button |
| Magnetic lean 2 to 4 px and one sheen sweep | the primary Ink button (fine pointers) |
| Loading: label hidden, spinner, width locked | Read it, Send, Check again |
| Rolling value: old slides up and out, new slides up and in | receiver leave time, station late minutes and worst delay, fog visibility |
| Sliding underline | trip rail, header nav; the language switch's pill |
| Journey draws itself: line top to bottom, stops pop in order, its tail fades | answer journey line |
| Bands grow from the likely time; tallies fill square by square (30 ms); split bars grow | answers, leg sheet, receiver, option cards |
| Spotlight following the pointer | journey rows, answers, sample plans, station and fog rows |
| Rows enter in order (flip or rise) | station board, fog tonight, record, rights, how |
| Accordion by grid rows with a turning chevron | every stop, other trains checked, rules, details |
| Sheet springs in over a blurred backdrop | leg sheet, conversation on phones, all sheets |
| Shimmer text; skeletons as drifting fog | waiting states |
| Shake | the station field when nothing is found |
| Plan switch: new legs slide in with a faint wash; the answer clears again | after "Check this instead" or "Switch my plan to this" |
| The orb: breathes at rest, swirls while thinking, pulses while a reply streams | conversation header |

Nothing animates forever except the ground, the lamp and the orb's breathing.

## Components and their states

| Component | Rest | Hover | Press | Focus | Disabled | Loading | Error |
|---|---|---|---|---|---|---|---|
| Primary button | Ink, Mist text, radius 8 | sheen, magnetic lean | dip 0.97 | 2 px Ink ring, 2 px Mist gap | 40% | spinner, width locked | not used |
| Quiet button / link | text, far-grey underline | Ink underline 2 px | dip | ring | 40% | not used | not used |
| Icon button (Hear it) | Ink circle, Mist mark | fast fade | dip | ring | hidden when no audio | not used | "Could not play" line |
| Composer | frosted, Slate edge | not used | not used | Ink edge with Mist gap | not used | Read it spins | failed block; drop zone dashed while a file is over it; "Looks like an itinerary" on a plan-like paste |
| Conversation input | one line, grows to 160 px | not used | not used | ring | while thinking | Send spins | error line; limit line in the checker's words |
| Level mark | shape + Ink word | not used | not used | not used | not used | not used | not used |
| Data label | mark + lowercase word | tooltip with its meaning after 350 ms | not used | not used | not used | not used | not used |
| Tally / split bar | outlined / filled | not used | not used | not used | not used | fills in order | not used |
| Range band | solid at likely, feathered ends | not used | not used | not used | not used | grows from likely | not used |
| Journey stop / change | filled, hollow or red lamp | spotlight | opens the leg sheet | ring | not used | not used | not used |
| Option card | ruled block | lifts 1 px, Ink edge | Check this instead dips | ring | not used | not used | not used |
| Trip chip | dated word + shape, later trips paler | underline darkens | dip | ring | not used | not used | not used |
| Nav item | Slate | Ink | not used | ring | not used | not used | not used |
| Language switch | EN / हिं with Ink pill | not used | pill slides | ring | not used | not used | not used |
| Sheet | frosted, from below (phone) or right (wide) | not used | not used | first heading | not used | not used | not used |
| Action bar | frosted, phone only | not used | not used | ring | not used | not used | not used |
| Skeleton | drifting fog band | not used | not used | not used | not used | drifts | not used |
| Empty / error | one sentence that says what to do, an Ink retry | not used | not used | not used | not used | not used | shown |

Text selection is apricot at 32% with ink text; scroll bars are thin far-grey.

## Parts

| Part | What it is |
|---|---|
| Lamp | the hero image: the trip's level as a signal seen through fog. Light in fog: white-hot at the disc, a fast fall-off in the level colour (periwinkle, apricot or red), the shader as faint wisps crossing the light, and a 760 px very faint tint; a 20 px disc with an ink edge and a short post fading down into the fog. Wide: above the conversation, the verdict beside it. Phone: 280 px, at the verdict's top right, bleeding off the edge. Start has a row of platform lamps receding to the right into thicker fog. Fog tonight lamps: clear a small crisp near-white dot with no halo, mist a pale halo, fog and worse a heavy apricot halo |
| Level mark | shape plus word, never colour alone; the word in Ink; the apricot diamond carries a thin ink edge |
| Run tally | a count as marks: up to 20 runs one square each, counted ones filled red or apricot, the rest outlined in muted ink; more than 20, a split bar with both numbers at its ends; never a percent |
| Ten dots | "N mornings in 10"; zero is said ("fog is rare here at this hour"), never drawn |
| Data label | a tiny mark and a lowercase word, no box: live a solid dot, forecast a ring, history three bars, estimate a feathered dot, timetable a square, sample a hatched square |
| Journey line | a vertical line of stops; sharp Ink with a filled stop where a leg is low risk; dashed with a hollow stop where it is medium; a dotted trace with a glowing red lamp where it is high; serious risks hang off their stop |
| Range band | a range as a band solid around the likely value and feathered at its ends, the ends printed sharp: arrival times and a change's spare minutes under their answers (wide screens), every time in the leg sheet and on the receiver |
| Into the fog | far things fade: later trips in the rail paler, the journey line running on past its last stop and fading out, the far steps of the route on Start |
| Answers | a ruled list: question in Slate, answer in Ink; the leave time in Ink 640 |
| What to do | the move as a heading with a sharp Ink rule, the check's first line in view |
| Option block | a ruled block: title, its legs on a short journey line, why with its recorded runs drawn, the trade-off in Slate, "Seats and fares not checked"; one action, "Check this instead" |
| Conversation | "Ask about this trip": "A text model talks. Every fact comes from the checker." Starter questions, then the checker's suggestions under the latest reply; the person's lines on Mist, replies as plain text on fog, option blocks with what is better and worse; a yes to an offer re-checks the trip and offers "Switch my plan to this" or "Keep my plan". Thinking shows drifting dots and "Looking at your trip", then "Still checking" after 5 s. One thread shared by the wide panel and the phone sheet, in memory only |
| Sheet | frosted Mist, hairline edge, from the bottom on a phone, a 480 px panel from the right wide |
| Action bar | phone only, frosted; the page pads for it; on wide screens the actions sit in the verdict zone |
| Trip rail | plain dated words with the level shape; the current one Ink and underlined |

## Layout

- **Answer, wide (1100 px and up):** columns 46/30/24. The trip rail and the verdict span the first two, two or three
  lines at about 60 px. Under it, left: the answers with their bands, what to do and the better option ("Check this
  instead" swaps the option's legs into the plan and checks again), the two actions; middle: the journey line with
  risks attached, the rest, links and sources. Right: the lamp, then "Ask about this trip" in a frosted sticky panel.
- **Answer, phone:** rail, verdict, answers ("When do I leave?" above the action bar in both languages), what to do,
  the journey, the rest; the conversation opens as a sheet from the action bar.
- **Start, wide:** the question very large over the fog on the left with a far calm lamp beside it, the composer, and
  how a trip is checked drawn as a route running into the fog; on the right the sample plans and tonight's thickest
  cities as lamps coloured by what the fog means.
- **Confirm:** "Is this right?" as a big sharp title, what was read as the journey line per trip (later trips' headings
  in Slate), the read-by line with a ring; wide, a side column with the questions in a frosted plane, then the Ink
  "Check my trip" button and the privacy line. Phone: one column, the action in the bar.
- **Other pages:** a big sharp title on fog, one wide column with a frosted side column for notes. Fog tonight shows
  each city as a lamp sized by its visibility; Station tonight is an Ink board on fog with late minutes as the heavy
  column.

Decorative layers (banks, halos, the lamp) may reach past the edges; the root clips them horizontally so no page
scrolls sideways at 360 px and up.

## Voice

A calm person who knows the railways. "One serious risk on this trip: 11905 was cancelled on 3 of its last 14 recorded
runs." "Leave home by 6:55 am." "We cannot give a leave time for this trip." No jargon on first view. Every sentence is
worded in the app from the API's codes, or is the API's own sentence in the asked language; neither decides anything.
Hindi is written as people speak it.

## What to avoid

Dark dashboards, one bright accent on near-black, cards with shadows, pills, outlined chips, gradient buttons,
all-caps or eyebrow labels, middle-dot strings, arrows on links, cream and serif, blurred text, colour as the only
signal.
