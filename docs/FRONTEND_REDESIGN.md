# Browser demo redesign (published)

Scope: the static public demo in `src/fni/explorer/static_preview/` only. The local explorer keeps its own page; it
shares only the graph styling (`prepareFigure`) and the graph palette in `graphview.py`. No model, IBM artifact or
data changed. The owner approved this redesign, and commit `32f5c85` was deployed on 2026-12-03.
The [Pages workflow](https://github.com/maurin-ai/fraud-network-investigator/actions/runs/47136077458)
passed 318 tests with 8 skipped, then built and deployed successfully. See `STATIC_PREVIEW.md` for live browser checks.

## How the direction was chosen

1. An earlier uncommitted draft (navy header, steel-grey ground, case rail, graph workspace, transaction inspector,
   Public Sans) was kept as evidence. Its structure was useful; its look read as a generic SaaS dashboard, and its
   desktop graph was narrow enough to switch to phone mode and hide account names.
2. Product questions settled the brief: technical reviewers first, with a short orientation for recruiters; avoid both
   a corporate dashboard and a marketing page.
3. Impeccable's direction roll assigned **Security Print** (cheque and banknote security printing) from seven
   candidate worlds; Mauro chose it over the alternatives (an investigative-journalism annotation style, a
   transit-map style and a conventional case viewer).

## What Security Print means here

* **Serial numbers carry traceability.** Every transaction shows its line in the source CSV as a serial,
  *No. 000123*: in the case list, the case heading, the inspector and the timeline. Red marks only the selected
  transfer, in the page and in the graph.
* **Two-way links.** A timeline line number scrolls to its transfer in the graph and opens its details; the case
  serial downloads the source CSV.
* **Ink and paper.** A pale green-tinted ground, a banknote-green case rail, one green ink ramp for every neutral,
  ruled sheets instead of floating cards, and hairline-ruled inspector fields like a cheque's printed fields.
* **One print device per page.** Guilloche line work and a microprint provenance rule appear only in the library
  masthead; the case heading has an engraved double rule.
* **Labels in their own ink.** Revealed simulator labels are violet and never colour the observed data.
* **Type.** Public Sans, hosted with the site under the SIL Open Font License, with tabular numerals for data.

## Layout

* Desktop: a sticky green rail (cases with serials, source CSV, repository, local explorer) beside the page. On a case,
  the graph takes the full width and the inspector sits to its right only when the workspace is at least 60rem wide,
  so the graph keeps its account names.
* Below 1100px the rail becomes a top bar with a scrolling case strip that keeps the open case in view.
* Phones: the graph starts in the first viewport, the four graph controls fit one row, the inspector follows the
  graph, and tables scroll inside labelled regions.
* Light and dark themes follow the system setting; the graph switches palette without recomputing anything.

## Preserved behaviour

Graph data and layout, history limits, source-line traceability, the HTML and JSON reports, the retrospective label
reveal, the navigation race guards, the skip link, the malformed-address recovery, and the immutable, phone-tuned
graph preparation are unchanged. Two small graph changes come from the design: the selected-transfer red, green-grey
neutrals, an ochre self-transfer node (violet is reserved for labels), and the payee label drawn above its node so
incoming arrowheads stay visible.

## Review

The finish review (Impeccable) returned a fix list: graph neutrals off-palette, violet on self-transfers, the open case
hidden in the phone top bar, missing counts in the case list, low-contrast serial zeros, the guilloche behind the
phone introduction, and arrowheads under the payee label on phones. All were addressed; see the delivery report for
the verdict.
