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

## Colour

One light theme.

| Name | Hex | Role |
|---|---|---|
| Fog | `#E8ECEF` | the page: sky glow near white at the top, a darker band of mist low on the first screen, wide translucent banks drifting behind the content, and fine grain (about 3.5%) so the light has texture |
| Mist | `#F6F8F9` | raised, frosted planes (at about 78% with backdrop blur) |
| Ink | `#12171C` | text and sharp things; the primary button |
| Slate | `#46525C` | secondary text; meaningful outlines (tally squares, uncertain lines) |
| Steel | `#8894A0` | decorative lines only |
| Rail | `#C9D1D8` | hairlines |
| Red | `#D4382A` | High: the shape and the lamp |
| Sodium | `#F0A21A` | Medium: the shape and the lamp; never text on a light ground |
| Green | `#1E9A55` | Low: the shape and the lamp |

The level colour is the only large colour on a page: the halo of the lamp behind the verdict. Level words are always
Ink; only the shape carries the colour.

### Contrast (measured, `node scripts/contrast.mjs`)

| Pair | Use | Ratio | Target |
|---|---|---|---|
| ink-c #12171c on fog #e8ecef | text on the page | 15.17 | 4.5 |
| slate #46525c on fog #e8ecef | secondary text on the page | 6.74 | 4.5 |
| ink-c #12171c on mist #f6f8f9 | text on a frosted plane | 16.92 | 4.5 |
| slate #46525c on mist #f6f8f9 | secondary text on a frosted plane | 7.52 | 4.5 |
| mist #f6f8f9 on ink-c #12171c | text on the primary button | 16.92 | 4.5 |
| steel #8894a0 on fog #e8ecef | decorative lines only (meaningful marks use slate) | 2.60 | no target |
| red #d4382a on fog #e8ecef | High shape and red lamp | 4.02 | 3 |
| green #1e9a55 on fog #e8ecef | Low shape | 3.04 | 3 |
| sodium #f0a21a on fog #e8ecef | Medium shape, always beside its word in Ink | 1.79 | no target |

Over the halo, text is measured from screenshots with the text hidden: the lowest is the Slate trip line at 4.79:1 on
a wide screen; the verdict and the answers are 15:1. If the halo ever reduces contrast below 4.5:1, the halo moves or
lightens, never the text.

## Type

**Anek Latin** and **Anek Devanagari** (variable, self-hosted from `@fontsource-variable`), so Hindi is drawn as the same
design. Verdict: weight 700, tight tracking, Ink, 60 to 72 px wide and 30 to 36 px on a phone, sentence case. Page
titles: 700, very large on fog. Numbers that are the point (visibility on Fog tonight) are large and light (300).
Body 16 to 17 px; secondary in Slate. Tabular numerals. No all-caps, no labels above headings, no middle-dot strings,
no arrows on links. Hindi gets more line height for the matras.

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
| Quiet button / link | text, Steel underline | Ink underline 2 px | dip | ring | 40% | not used | not used |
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

Text selection is sodium at 32% with Ink text; scroll bars are thin Steel.

## Parts

| Part | What it is |
|---|---|
| Lamp | the hero image: the trip's level as a signal seen through fog. Layers of light (a 500 px faint bloom, a mid glow, a bright core), a 20 px disc with an Ink edge and a short post fading down into the fog. Wide: above the conversation, the verdict beside it. Phone: 280 px, at the verdict's top right, bleeding off the edge. Start has a calm near-white lamp far off. Fog tonight lamps: clear a small crisp near-white dot with no halo, mist a pale halo, fog and worse a heavy sodium halo |
| Level mark | shape plus word, never colour alone; the word in Ink; the sodium diamond carries a thin Ink edge |
| Run tally | a count as marks: up to 20 runs one square each, counted ones filled Red or Sodium, the rest outlined in Slate; more than 20, a split bar with both numbers at its ends; never a percent |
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
