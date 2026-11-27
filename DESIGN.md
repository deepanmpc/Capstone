# Design direction

**Design read:** an operations console for campus gate security staff and the security office, in a plain
"transport signage and printed log book" visual language. Dials: **ENERGY 1, RHYTHM 2, MOTION 1**.

The people using this are guards at a gate booth (glare, gloves, quick glances, night shifts) and an
administrator checking records. The screen must answer one question fast: *which vehicle was this, and can I
trust the reading?* Everything below follows from that.

## Identity motif
The Indian HSRP number plate: black characters on a white plate, a hard black border, the blue IND strip.
It is the one object every screen is about, so it is the only "decorated" element. Plates are rendered as real
plates everywhere a registration appears; nothing else gets ornament.

## Colour (2 core + 1 accent, plus status)
| Role | Light | Dark | Why |
|---|---|---|---|
| Paper | `#f5f4f0` | `#14161a` | Warm off-white reads like a log book and cuts glare at a booth; dark is for night shifts, not for looking "tech". |
| Ink | `#17191e` | `#e7e6e1` | Near-black on paper, the same contrast as the plate itself. |
| Accent: IND blue | `#1f4aa8` | `#7ea2f0` | Taken from the plate's IND strip. Used only for the current nav item, primary buttons and links. |

Status colours are reserved for decision state and always ship with a text label and a glyph, never colour alone:
fast path (green), fallback resolved (blue), needs review (amber), operator verified (teal).
Chart series use the same four, validated for colour-vision deficiency with `validate_palette.js`.

No gradients, glows, glass, orbs or grid backgrounds: none of them help a guard read a plate.

## Type
- **IBM Plex Sans** for the interface: engineered, plain, excellent tabular figures for counts and times,
  and it reads as infrastructure rather than as a startup.
- **IBM Plex Mono** for plate strings, IDs and hashes: fixed width keeps characters aligned so `0`/`O` and
  `8`/`B` can be compared column by column, which is the core review task.
- Labels are sentence case. No wide-tracked uppercase eyebrows.

## Shape and depth
- Radius scale: 4 px (tags, inputs, buttons), 6 px (panels). No pills except the on/off switch.
- Depth comes from 1 px rules and paper vs surface tone. Shadows only on things that float above the page
  (drawer, modal, toast), because those really are above it.

## Layout
- Each screen names its job in the heading and puts the deciding information first.
- Overview leads with what needs a person (review queue, open alerts, latest passes); totals are a single
  quiet strip of figures, not a row of icon cards.
- Chart titles are the question they answer.
- Tables put the plate first, because the plate is what the operator is deciding about.

## Motion
Hover and pressed states only. No entrance animations, no pulsing dots. The only moving things are the live
camera frame and a spinner while work is actually running. `prefers-reduced-motion` is respected.

## Copy
Plain, specific, no em dashes, no decorative arrows, no buzzwords. Empty states say why they are empty and the
one action that fills them. Synthetic demo data is labelled as synthetic wherever it is shown.

## Delivery check (anti-slop gate)
Checked on the running app with Playwright and axe-core 4.10, all 10 pages, at 1440 px light, 1440 px dark and
iPhone 13 light.

| Rule | Result | Evidence |
|---|---|---|
| R-02 no em dashes in UI copy | PASS | `grep -r "—" web/src` returns nothing |
| R-03 mobile layout | PASS | no card wider than the screen, no overflow of `main`, 44 px targets on touch screens (`pointer: coarse`) |
| R-25 contrast, R-39 names and semantics | PASS | axe `wcag2a` + `wcag2aa`: 0 violations on every page in all three modes |
| R-27 states | PASS | each data view has loading, empty (why plus the action that fills it) and error states |
| R-32 keyboard | PASS | visible focus ring; Escape closes the drawer, dialogs and the phone menu, focus returns to the trigger |
| R-34 themes | PASS | light and dark both checked by axe; theme follows the OS until the user picks one |
| R-17 / R-38 honest data | PASS | figures come from the database; synthetic (demo or simulator) passes are counted and labelled on the overview |
| R-01, R-07, R-10, R-13 decoration | PASS | no gradients, glows, glass, orbs or grid backgrounds |
| R-04 icons | PASS | no sparkle or magic icons; icons kept only in the nav and on actions where they depict the thing |
| R-06 type | PASS | IBM Plex Sans / Mono with reasons above; no wide-tracked uppercase labels |
| R-08 arrows | PASS | no decorative arrows on buttons; `→` remains only where it means "was corrected to" |
| R-11 radius, R-12 shadow | PASS | 4 / 6 px scale; shadows only on the drawer, dialogs and toasts |
| R-14 / R-05 layout | PASS | overview leads with "Needs a person" and latest passes; one figure strip instead of identical icon cards |
| R-19 motion | PASS | no entrance or pulsing animations; only the spinner and the live frame move |
| R-29 palette | PASS | paper, ink, one blue accent, plus four validated status colours |
