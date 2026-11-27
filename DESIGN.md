# Design direction

**Design read:** an official operations console for campus gate security staff and the security office. The
look is a government or enterprise records system: a dark navy navigation rail, white working surfaces, plain
type, status shown as labelled tags. Dials: **ENERGY 1, RHYTHM 2, MOTION 1**.

The people using it are guards at a gate booth (glare, gloves, quick glances, night shifts) and an
administrator checking records. Every screen has to answer one question fast: *which vehicle was this, and can I
trust the reading?*

## Identity motif
The Indian HSRP number plate: black characters on a white plate, a hard black border and the blue IND strip.
Every screen is about this one object, so it is the only decorated element. A registration is always drawn as
a real plate.

## Colour
| Role | Light | Dark | Why |
|---|---|---|---|
| Navigation rail | `#0c1b33` | `#080e1b` | Deep navy reads as an institution, not a startup. It also separates "where am I" from "what am I working on". |
| Page | `#eef1f6` | `#0b1220` | Cool grey keeps the white panels distinct without needing borders everywhere. |
| Surface | `#ffffff` | `#111c30` | The working area. |
| Ink / muted | `#101828` / `#475467` | `#e6ecf5` / `#a6b4ca` | Body text and secondary text, both AA or better on surface and page. |
| Brand: IND blue | `#1e40af` | `#7da0f5` | From the plate's IND strip. Used for primary buttons, the selected segment, links and the brand series in charts. |
| Accent: saffron | `#f59e0b` | `#f5a623` | Only for the current-page marker on the rail and the review badge. Used sparingly so it stays a signal. |

**Status** is reserved for decision state. It always comes with a text label and a glyph, never colour alone:
fast path (green), fallback resolved (violet), needs review (amber), operator verified (sky), error (red).
Each has a text shade (AA on its tint) and a pale tint for tags and KPI tiles. Chart series use separate,
slightly brighter shades, validated for colour-vision deficiency and for contrast in both themes with the
dataviz skill's `validate_palette.js`. Violet is used for fallback, not teal, because teal and green failed the
CVD separation check.

There are no gradients, glows, glass, orbs or grid backgrounds.

## Type
- **Public Sans** for the interface. It is the US government's open typeface for public services: neutral,
  official, with tabular figures for counts and times.
- **IBM Plex Mono** for plate strings, IDs and hashes. Fixed width keeps characters aligned, so `0`/`O` and
  `8`/`B` can be compared column by column, which is the core review task.
- Page titles are 28 px bold. Labels are sentence case. The only uppercase text is the three section labels on
  the navy rail (Monitor, Records, Administer), set small with light tracking the way printed registers do it.

## Shape and depth
- Radius: 8 px for inputs, buttons and rows, 12 px for panels, full for status tags.
- Panels have a soft two-layer shadow so they sit clearly on the grey page, as in most enterprise consoles.
  The drawer, dialogs and toasts float higher.

## Layout
- Left rail has the wordmark, sectioned navigation with count badges (open alerts in red, review queue in
  saffron) and the project credit. The top bar has one search box (a plate opens Search passes, anything else
  goes to Ask the records), live connection state, sound, theme and the signed-in user.
- **Overview** follows the "Needs attention / health / figures" pattern of a production console:
  1. *Needs attention*: deny-list and watch-list hits, the review backlog, a tripped fallback breaker, camera
     errors and a fallback rate over target. Each row has a severity tag (Critical, Warning, Info) and one action.
  2. *Gate health*: every camera, the primary OCR, the fallback reader, the assistant and live updates, each
     with a plain status tag.
  3. Four tinted figure tiles (passes with a sparkline, auto-accept rate, fallback rate against its 25 % target,
     review backlog), then the charts and tables.
- Chart titles are the question they answer. Tables put the plate first.

## Motion
Hover and pressed states only. No entrance animations. The only moving things are the live camera frame, the
live dot and a spinner while work is actually running. `prefers-reduced-motion` is respected.

## Copy
Plain, specific, no em dashes, no decorative arrows, no buzzwords. Empty states say why they are empty and the
one action that fills them. Synthetic demo data is labelled as synthetic wherever it is shown.

## Left out of the reference dashboards on purpose
"Upgrade to Pro" panels, gradient "AI" buttons, 3D illustrations and decorative avatars. They are marketing
elements, and a gate console has nothing to sell.

## Delivery check
Checked on the running app with Playwright and axe-core 4.10: all 10 pages at 1440 px light, 1440 px dark and
iPhone 13 light.

| Rule | Result | Evidence |
|---|---|---|
| No em dashes in UI copy | PASS | `grep -r "—" web/src` returns nothing |
| Mobile layout | PASS | no card wider than the screen, no overflow of `main`, 44 px targets on touch screens |
| Contrast, names and semantics | PASS | axe `wcag2a` + `wcag2aa`: 0 violations on every page in all three modes |
| States | PASS | each data view has loading, empty (why, plus the action that fills it) and error states |
| Keyboard | PASS | visible focus ring; Escape closes the drawer, dialogs and the phone menu, and focus returns to the trigger |
| Themes | PASS | light and dark both checked by axe; theme follows the OS until the user picks one |
| Honest data | PASS | figures come from the database; synthetic passes are counted and labelled on the overview |
| Decoration | PASS | no gradients, glows, glass, orbs or grid backgrounds; no sparkle or magic icons |
| Palette | PASS | navy, white, one blue brand, one saffron marker, and five validated status colours |
