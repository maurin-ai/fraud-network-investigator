---
name: Fraud Network Investigator, browser demo
description: Security paper and intaglio ink for the public static demo; every transfer is a numbered instrument whose serial can be checked.
colors:
  paper: "#e8eee9"
  sheet: "#f6f9f5"
  rule: "#cdd9d2"
  rule-strong: "#9bb3a9"
  ink: "#10241f"
  ink-2: "#29463e"
  muted: "#476459"
  intaglio-green: "#1b4038"
  intaglio-green-2: "#24564b"
  intaglio-green-3: "#2f6a5d"
  on-green: "#e8f1ec"
  on-green-muted: "#a8c5ba"
  link: "#1d5a4d"
  guilloche: "#9cbcaf"
  serial-red: "#b4261a"
  serial-red-on-green: "#ff9f8b"
  retro-violet: "#5b37a6"
  retro-violet-bg: "#efe9fa"
  payer-blue: "#1d4ed8"
  payee-teal: "#0f766e"
  paper-dark: "#0c1512"
  sheet-dark: "#121d19"
  rule-dark: "#22342e"
  rule-strong-dark: "#3a554c"
  ink-dark: "#e2ede7"
  ink-2-dark: "#c5d6ce"
  muted-dark: "#97b1a7"
  intaglio-green-dark: "#10261f"
  intaglio-green-2-dark: "#1a3a31"
  intaglio-green-3-dark: "#24503f"
  on-green-muted-dark: "#8fab9f"
  link-dark: "#8fd1b9"
  guilloche-dark: "#2a453c"
  serial-red-dark: "#ff7d66"
  serial-red-on-green-dark: "#ff8f78"
  retro-violet-dark: "#c4abff"
  retro-violet-bg-dark: "#211a33"
  payer-blue-dark: "#7aa2ff"
  payee-teal-dark: "#5ad1c0"
typography:
  display:
    fontFamily: "Public Sans, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "clamp(1.75rem, 1.2rem + 1.6vw, 2.5rem)"
    fontWeight: 640
    lineHeight: 1.15
    letterSpacing: "-0.018em"
  headline:
    fontFamily: "Public Sans, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 640
    lineHeight: 1.15
    letterSpacing: "-0.018em"
  title:
    fontFamily: "Public Sans, system-ui, sans-serif"
    fontSize: "1.1875rem"
    fontWeight: 620
    lineHeight: 1.3
    letterSpacing: "-0.006em"
  body:
    fontFamily: "Public Sans, system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.55
    fontFeature: "\"kern\" 1"
  label:
    fontFamily: "Public Sans, system-ui, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.4
    fontFeature: "\"tnum\" 1"
  serial:
    fontFamily: "Public Sans, system-ui, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 620
    letterSpacing: "0.09em"
    fontFeature: "\"tnum\" 1, \"lnum\" 1"
  amount:
    fontFamily: "Public Sans, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 640
    lineHeight: 1.1
    letterSpacing: "-0.01em"
    fontFeature: "\"tnum\" 1"
rounded:
  hair: "2px"
  sheet: "4px"
  chip: "10px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "22px"
  section: "44px"
  rail-width: "17rem"
  page-max: "82rem"
  inspector-width: "20.75rem"
components:
  button:
    backgroundColor: "{colors.sheet}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sheet}"
    padding: "7px 14px"
    height: "38px"
  button-primary:
    backgroundColor: "{colors.intaglio-green}"
    textColor: "{colors.on-green}"
    rounded: "{rounded.sheet}"
    padding: "7px 14px"
    height: "38px"
  button-primary-hover:
    backgroundColor: "{colors.intaglio-green-2}"
  rail-link:
    textColor: "{colors.on-green}"
    rounded: "{rounded.sheet}"
    padding: "10px 12px"
  rail-link-current:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
  segmented-current:
    backgroundColor: "{colors.intaglio-green}"
    textColor: "{colors.on-green}"
    rounded: "{rounded.hair}"
    padding: "6px 12px"
    height: "32px"
  sheet:
    backgroundColor: "{colors.sheet}"
    rounded: "{rounded.sheet}"
  retro-panel:
    backgroundColor: "{colors.retro-violet-bg}"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.sheet}"
    padding: "12px 14px"
  chip:
    textColor: "{colors.ink-2}"
    rounded: "{rounded.chip}"
    padding: "1px 8px"
---

# Design System: Fraud Network Investigator, browser demo

Scope: this system governs `src/fni/explorer/static_preview/` only (the public static demo). It is a local proposal awaiting the owner's visual review and is not deployed. It replaces an earlier draft (navy shell, steel ground, orange accent) in full; nothing from that draft carries over.

## Overview

**Creative North Star: "Security Print"**

The demo is printed on security paper in intaglio ink. Every transfer is a numbered instrument: its serial is the line it occupies in the source CSV, printed in red and tracked like banknote numbering, and it links both ways (timeline row to graph transfer, serial to CSV line). The interface is one banknote-green rail, one wide workspace, one ruled inspector; it refuses the navy-bar dashboard of equal cards.

Neutrals come from a single green ink ramp, so paper, rules, text and the rail read as one printing. Colour beyond that ramp is rationed by meaning: serial red for the selected transfer, violet for retrospective labels, blue and teal for the payer and payee roles. Surfaces are sheets ruled with a hairline edge and an inner rule, like the printed fields of a cheque; depth comes from ruling, not shadow. The ornamental devices of security print (guilloche line work and a microprint rule) appear once, in the library masthead, and nowhere else.

Density is that of a working document: compact body text (15px), tabular figures everywhere data appears, sentence case throughout, and generous section breaks marked by a heavy ink rule rather than by boxes.

**Key Characteristics:**
- One green ink ramp carries every neutral, in light and dark.
- Serial red marks only the selected transfer; violet marks only retrospective labels.
- Public Sans, self-hosted under the SIL OFL, with tabular numerals for all data.
- Ruled sheets (hairline plus inner rule) instead of floating cards.
- Guilloche and microprint live only in the library masthead plate.
- Light and dark themes follow `prefers-color-scheme`; there is no manual toggle.

## Colors

A tinted security paper and banknote-green ink, with two rationed overlay inks and two role colours.

### Primary
- **Intaglio Green** (`intaglio-green`): the rail ground, primary buttons, and the current segment of the view switch. Its two lighter steps (`intaglio-green-2`, `intaglio-green-3`) are rail hover, primary hover, rail dividers and the green tint mixed into button hover and selection. In dark mode primary buttons and the current segment step up to `intaglio-green-3-dark` so they stay visible against the dark rail.
- **On Green** (`on-green`, `on-green-muted`): text printed on the rail; the muted step carries brand subtitle, counts and footer links.

### Secondary
- **Serial Red** (`serial-red`): the selected transfer and its serial numerals: the case serial, the entry serials in the library, the highlighted timeline row, the selected-transaction arrow in the graph and the red stroke in the structure schematics. `serial-red-on-green` is the same ink lifted for legibility on the green rail. Also used for the error notice border, since an error is the one other thing that must stop the eye.

### Tertiary
- **Retrospective Violet** (`retro-violet`, `retro-violet-bg`): only for revealed simulator labels: the retro panel in the inspector and the Label column of the timeline. It never touches observed data.

### Role colours
- **Payer Blue** (`payer-blue`) and **Payee Teal** (`payee-teal`): the dot before an account name in the inspector and the payer and payee nodes in the graph. They name roles, never risk.

### Neutral
- **Security Paper** (`paper`): the page ground and the current rail item.
- **Working Sheet** (`sheet`): graph sheet, inspector, tables, buttons, the masthead plate.
- **Rule** (`rule`) and **Strong Rule** (`rule-strong`): hairlines inside fields and tables, and sheet edges, button borders and ledger dividers.
- **Ink** (`ink`), **Second Ink** (`ink-2`), **Muted Ink** (`muted`): headings and body, lede and descriptive text, metadata and labels.
- **Link Green** (`link`): links and summaries; also the focus ring colour.
- **Guilloche Green** (`guilloche`): the masthead line work only.

### Graph palette
The Plotly figure is coloured in `graphview.py` (light) and swapped by tag in `app.js` (dark). Earlier transfers are a grey-green (`#8fa69c` light; `#7f978e`, hop 2 `#5d7369` dark), the selected transaction is the serial red at 4.5px, payer and payee use the role colours, other accounts a muted green-grey (`#5d736b` light, `#9db3aa` dark). A self-transfer node uses amber (`#b7791f` light, `#e0b062` dark), the one hue that appears only in the graph.

### Named Rules
**The One Red Rule.** Serial red marks the selected transfer and nothing else (the error notice excepted). If a second thing on screen is red, one of them is wrong.

**The Overlay Ink Rule.** Violet is reserved for retrospective labels. Observed data never wears violet, and labels never borrow another ink.

**The One Ramp Rule.** Every neutral comes from the green ink ramp. No pure grey, no pure white, no pure black.

## Typography

**Display Font:** Public Sans (with system-ui, -apple-system, Segoe UI, sans-serif)
**Body Font:** Public Sans
**Label/Mono Font:** none; monospace is limited to literal hashes and code.

**Character:** one variable workhorse family, set at in-between weights (400 to 680) so hierarchy is tuned rather than shouted. Serials and amounts are the typographic signature: tabular lining figures, serials widely tracked like banknote numbering.

### Hierarchy
- **Display** (640, clamp 1.75rem to 2.5rem, 1.15): the masthead plate title only, held to 18ch.
- **Headline** (640, 2rem, 1.15; 1.625rem under 45rem): page and case titles.
- **Title** (620, 1.1875rem, 1.3): section heads and library entry titles; inspector headings drop to 1rem.
- **Body** (400, 0.9375rem, 1.55): running text; the lede is 1.0625rem/1.6 in `ink-2`, max 36rem. Prose measures sit between 34rem and 52rem.
- **Label** (400, 0.8125rem): captions, metadata, table cells, field terms, footer.
- **Serial** (620, tracked 0.09em, tabular lining): 1.375rem in library entries, 1.75rem in the case header, 0.8125rem in the rail; zero-padding digits print in muted ink.
- **Amount** (640, 2rem, 1.1, tabular): the selected transaction's value in the inspector.

### Named Rules
**The Tabular Rule.** Any number a reader might compare (amounts, serials, counts, table cells, field values) uses tabular figures; numeric columns align right.

**The Sentence Case Rule.** Headings, buttons and labels are sentence case. No uppercase tracking labels, no eyebrows above headings.

## Layout

A two-column shell: a sticky green rail (17rem) beside a page that caps at 82rem with side padding `clamp(20px, 3vw, 44px)`. The library is a masthead plate followed by a ledger of entries (serial, title and summary, schematic, open action) separated by strong rules, then an about grid. A case page has a header (title left, serial right) closed by a 3px double rule, a toolbar (view switch, graph controls), then a workspace grid: the graph sheet takes the width and the inspector (20.75rem) sits to its right only when the workspace container reaches 60rem; otherwise it follows below. Guidance, caution, timeline and currency details follow.

Sections are separated by 36 to 44px and opened by a 2px ink rule under the section head. Inner rhythm uses 4, 8, 12, 16, 22px.

Breakpoints: at 68.75rem the rail becomes a horizontal case selector (brand subtitle and rail footer hidden, schematics dropped from entries). At 45rem the page padding is 16px, the rail list scrolls horizontally with a fade mask, entries and grids collapse to one column, the view switch fills the width, and the guilloche moves under the masthead text.

## Elevation & Depth

Flat and ruled. Sheets carry a 1px strong-rule edge and an inner rule drawn with inset box-shadows (3px of sheet colour, then 1px of rule); the masthead plate draws its inner rule as an inset 6px border. Nothing floats except the status notice.

### Shadow Vocabulary
- **Sheet ruling** (`box-shadow: inset 0 0 0 3px var(--sheet), inset 0 0 0 4px var(--rule)`): every working sheet. It is a rule, not a shadow.
- **Floating notice** (`--shadow`, light `0 1px 2px rgba(16,36,31,.06), 0 6px 18px -10px rgba(16,36,31,.22)`): the fixed status notice in the bottom right, only.

### Named Rules
**The Ruled Sheet Rule.** Surfaces are separated by rules, never lifted. The only outer shadow belongs to the floating status notice.

## Shapes

Nearly square. Sheets, buttons, inputs and panels use a 4px radius; inner rules, segments and the focus ring use 2px. The chip (10px) is the only rounded pill, and role dots are 9px circles. Borders are 1px; structural breaks use a 2px ink rule (section heads, guide) or a 3px double rule (case header).

## Components

### Buttons
- **Shape:** gently squared (4px), min height 38px, 7px by 14px padding, weight 520.
- **Default:** sheet ground, ink text, strong-rule border. Hover tints 7% toward `intaglio-green-3` and turns the border green; active 14%.
- **Primary:** intaglio green with on-green text; hover steps to `intaglio-green-2`. Used for the one forward action on a surface (open the first case).
- **Focus:** a 2px link-green outline offset 3px, everywhere; on the rail the outline is on-green.
- **Graph tools:** compact buttons (34px, 0.8125rem) that stretch to fill the row on phones.

### Rail
- **Style:** intaglio-green column, brand name 680 weight, case links as two-line items (case name, red serial).
- **States:** hover steps to `intaglio-green-2`; the current item is printed on paper (paper ground, ink text, serial back to full serial red).
- **Mobile:** below 68.75rem a single horizontal row; below 45rem it scrolls with a right-edge fade.

### Segmented view switch
- **Style:** sheet ground, strong-rule border, 3px inner padding; segments 32px tall.
- **Current:** intaglio green with on-green text (lifted to `intaglio-green-3` in dark).

### Sheets and the inspector
- **Corner Style:** 4px.
- **Background:** working sheet.
- **Shadow Strategy:** ruled (see Elevation & Depth).
- **Internal Padding:** 14 to 18px; inspector blocks are separated by a hairline rule and 20px.

### Ruled fields
Definition lists printed like the fields of a cheque: term in muted ink, value in ink with tabular figures, each row closed by a hairline rule.

### Serial
The signature component. A transfer's source line, tracked and tabular in serial red, padding zeros muted. It is always a link (to the CSV line or into the graph) and always carries a plain-language label nearby.

### Retrospective panel
Violet-tinted panel with a violet hairline (45% mix), its fields ruled in violet (30% mix), the label value in violet at 620. Appears only after the visitor reveals labels.

### Timeline table
Inside a scrollable, focusable sheet. Header row in muted ink on a paper-and-sheet mix; the selected transfer's row is tinted 7% serial red and set at 640, with its serial in red. Line buttons jump to the graph; the target row flashes a green tint for 1.6s.

### Masthead plate
The library's opening sheet: inner rule, guilloche line work (0.55 non-scaling stroke in guilloche green) bleeding off the right edge, the display title, lede and actions, and a 5.5px microprint provenance rule along the bottom (aria-hidden; decorative texture, never information).

### Status notice
Fixed bottom right, sheet ground, strong-rule border, the floating shadow. Errors switch the border to serial red and prefix "Error." in red.

## Do's and Don'ts

### Do:
- **Do** take every neutral from the green ramp and switch the whole ramp with `prefers-color-scheme`.
- **Do** print the selected transfer and its serial in serial red, and nothing else.
- **Do** keep violet for retrospective labels, inside the retro panel and the Label column.
- **Do** use tabular figures for every comparable number and right-align numeric columns.
- **Do** separate surfaces with a hairline edge and an inner rule; open sections with a 2px ink rule.
- **Do** keep Public Sans self-hosted with its OFL text beside it.
- **Do** respect `prefers-reduced-motion`: transitions and the row flash switch off.

### Don't:
- **Don't** use guilloche or microprint outside the library masthead plate.
- **Don't** add outer drop shadows to sheets, cards or buttons; the status notice is the only floating element.
- **Don't** use red for emphasis, warnings or risk; it means "the selected transfer" (or an error notice).
- **Don't** use colour to suggest guilt or risk scores; role colours name payer and payee only.
- **Don't** introduce uppercase eyebrow labels, icon fonts or remote font calls.
- **Don't** use pure grey, white or black for neutrals.
