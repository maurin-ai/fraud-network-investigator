# Explorer v1: architecture (written before implementation, 2026-11-30)

A local, read-only investigation interface over the **frozen** results of the first experiment.
It never trains, re-scores, re-freezes or re-thresholds anything.

## Choice: stdlib HTTP server + SQLite index + single-page HTML

```
data/interim/ibm/hi-small_sorted_trans.csv ─┐
              .linemap.csv ─────────────────┼─► fni explorer-index (one streaming pass, hashes checked)
data/interim/ibm/hi-small_features_v1_1.csv ┘         │
outputs/ibm-hi-small/final_eval/test_scores/*.npy ────┤ (test: saved scores + saved decisions)
models/logreg_v1/validation_scores.csv, models/hgb_v1/…/validation_scores.npy (validation)
                                                      ▼
                         data/interim/ibm/explorer.sqlite  (+ explorer_index.json manifest)
                                                      │
                     fni explorer  (http.server, 127.0.0.1)  ── /api/overview /api/alerts /api/case/<line>
                                                      │
                     src/fni/explorer/static/index.html (vanilla JS + local plotly.js)
```

* **No new dependencies.** It uses `http.server`, `sqlite3` and the already pinned plotly, networkx and numpy.
  A web framework would add install steps and gain little for one local user.
* **Bounded memory.** Nothing loads the 5M transactions or a global NetworkX graph.
  * Context queries hit indexed SQLite tables: `(src, minute)` and `(dst, minute)`.
  * Each case builds a *small* `MultiDiGraph`, capped by `max_nodes` and `max_edges`, only for the drawing.
  * Index build and server memory are measured with `scripts/measure.py`.
* **Frozen results, read-only.**
  * Test scores and decisions come from `final_eval/test_scores/*.npy`, with SHA-256 checked against `test_results.json`.
  * Validation scores come from the saved files, with hashes checked against the freeze manifest.
    Validation decisions are recomputed **once** at index time with `final_eval.apply_threshold` and the frozen hex thresholds.
    The resulting alert counts must equal the frozen counts, or the build fails.
* **Separation of concerns** is visible in the UI and enforced in code:
  1. *Model decision*: scores and frozen decisions (primary = 0.5 % validation budget; secondary = F1-max on validation).
  2. *Observed graph context*: earlier transfers of the involved accounts.
  3. *Simulator label*: stored in a separate `labels` table. Every SQLite connection that is not an explicit reveal
     runs with an **authorizer that denies reads of `labels`**. Alerts, sorting, filtering and context selection
     therefore cannot use labels. Labels are hidden by default, and an explicit "reveal" request
     (retrospective view) returns them in a separate section.
* **Context rules.**
  * For an event at minute *m*, history is transfers with `minute < m` involving the payer or the payee (hop 1),
    optionally extended to hop 2 within budgets.
  * The event itself is drawn highlighted. **Other transfers in the same minute are excluded.**
  * Selection is by recency (minute desc, then source_line desc), deterministic and label-free.
  * Totals before truncation are counted, so omissions are reported.
  * Direction, self-transfers and repeated transfers (one edge per source_line) are kept.
  * Amounts are summarised **per currency**, never added across currencies.
* **Wording.** Features and graph shapes are *context for investigation, not explanations* of the score.
  Scores are ranking scores (`decision_function`), never probabilities.

## Start

```bash
cd fraud-network-investigator && export PYTHONPATH=src
.venv/bin/python -m fni explorer-index      # once (~49 s, peak 657 MiB): data/interim/ibm/explorer.sqlite (1.8 GB)
.venv/bin/python -m fni explorer            # http://127.0.0.1:8800  (Ctrl+C to stop; --port to change)
```

The index build refuses to run if any frozen input differs from its recorded SHA-256. It also refuses
if the re-derived validation alert counts differ from the frozen ones.

## Implementation notes (after building)

* With `hops=2`, hop 1 may use at most 2/3 of the edge budget, so hop 2 is not starved. This was
  added after the browser check showed hop 2 empty for busy accounts.
* Alerts use OFFSET pagination: deep pages over 1M rows cost up to about 0.8 s (measured). Keyset
  pagination is a possible improvement.
* Measured (`outputs/ibm-hi-small/explorer_bench.json`, one run): query layer peak RSS 123 MiB.
  Cases p50 15 ms / p95 112 ms (hops 1), alerts p50 217 ms / p95 641 ms.

## v1.1 safeguards (after review, 2026-11-30)

* **Output protection inside `build_index`.** `protect_outputs` runs before anything is created, removed or written.
  * It checks every path the build touches: the index, `<index>.json`, `.<index>.tmp`, `.<index>.json.tmp`, and the
    temporary file's `-journal`, `-wal` and `-shm`.
  * It compares them against every frozen input, every artifact named in the freeze manifest, and every file in the
    final-evaluation directory, `test_scores/` included.
  * It also refuses any output inside a directory that holds frozen model or evaluation artifacts.
  * It reuses `safety.assert_no_collision`, which catches `..` aliases, symlinks, hard links and case variants.
  * The CLI no longer has its own, narrower check.
* **Binding to the frozen experiment.** `check_frozen_bindings` runs before any row is read and requires hash equality:
  * The feature-manifest output equals `freeze_manifest.table.sha256`, which equals `test_results.table_sha256_as_read`
    and the marker's table.
  * The feature-manifest file equals `table.manifest_sha256` and `artifact_sha256.table_manifest`.
  * The test results and the marker point at this freeze manifest, and the marker points at these test results
    with `stage=completed`.
  * The `.sha256` sidecar matches, and the feature manifest derives from this sorted file and line map.
  * The four thresholds, their dtypes and the `>=` operator agree between the freeze manifest and the test results.
  * After streaming, the feature table as read must equal the frozen table.
  * All four saved test decisions, both F1 secondaries included, must equal the frozen rule and the recorded alert counts.
  * The sidecar is now published atomically too. Any failure leaves the existing index and sidecar untouched.
* **Query limits.**
  * `hops` must be 1 or 2. `max_edges` must be 0–200 and counts earlier transfers only; the highlighted event is drawn in
    addition. `max_nodes` must be 2–80 and counts every account drawn, payer and payee included, so the event always fits.
  * The HTTP layer accepts only plain decimal digits and returns 400 before any query. `api.case` and `api.context`
    validate again.
  * Paging (`page` ≥ 1, `page_size` 1–200) is rejected when out of range, not clamped. An unknown `source_line` returns 404.

## Demo mode (FNI synthetic data)

`fni explorer-demo` (port 8810; `--build-only` to build and exit) runs the same server and page on a separate,
demo-only database built from the project's own deterministic sample. No IBM file, model, frozen result or network
access is needed.

* **Build** (`src/fni/explorer/demo.py`): `fni.synthetic.generate(seed=20260901)` writes the CSV (byte-identical to
  `data/synthetic/`) into `outputs/explorer-demo/data/`, the normal ingestion rules validate it (358 accepted,
  6 rejected), and `outputs/explorer-demo/explorer-demo.sqlite` is written to a new temporary file and renamed. Before
  any write, outputs are checked against the repository's source and benchmark files (collision guard, protected
  folders, no writing through links).
* **Explicit mode, no fabricated benchmark data.** The database stores `mode = demo` in `meta`. In demo mode the
  server builds its overview from that database only (`api.demo_overview`). It never calls `api.overview`, which
  reads IBM artifacts. The `scored` and `features` tables exist but are empty: no score or decision exists, so
  none is shown. `/api/alerts` answers 404 with an explanation, and listing uses `/api/transactions` (time order,
  label-free).
* **Same context rules as the benchmark:** history strictly before the event's minute, same-minute transfers
  excluded, one edge per transfer (direction, repeats and self-transfers kept), account and transfer limits with
  omission counts, per-currency totals.
* **Labels:** the generator's designed labels sit in the `labels` table behind the same SQLite authorizer; only an
  explicit, retrospective reveal reads them.
* **Guided cases** (`GUIDED_CASES`): lines 123 (circular transfers, 2 hops), 174 (collection hub) and 348 (payroll-like
  distribution). The build verifies that each case's structure lines appear in its bounded context. They are authored
  examples, not detections.
* **Case report** (`src/fni/explorer/report.py`; `/api/report/<line>.json|.html`, both modes): dataset identity,
  selected transaction with its source line, the model decision (or "not available"), earlier transfers, limits and
  omission counts, per-currency summary, and a statement that the report contains observations, not conclusions.
  The HTML is printable, has no JavaScript, and escapes every value.
  * **Labels:** none by default, in either format. With `reveal_labels=1`, which the page offers only after the label
    has been revealed, **both** the HTML and the JSON include them in a separate retrospective section after the
    conclusions.
  * **Provenance:** each hash is named for its file. The demo reports the SHA-256 of the demo CSV. A benchmark report
    gives the SHA-256 of `HI-Small_Trans.csv` as recorded in the feature-table manifest (`derived_from.original_sha256`;
    the CSV is not re-read) and, separately, the SHA-256 of the feature table. A missing hash is shown as "not
    available", never replaced by another file's hash.
  * **Licensing:** attribution, license name and official link: IBM data under CDLA-Sharing-1.0
    (<https://cdla.dev/sharing-1-0/>); FNI synthetic data under the project's MIT License
    (<https://spdx.org/licenses/MIT.html>). Only plain `https://` links are rendered as links; anything else is
    shown as escaped text.
  * **Guided cases:** a guided case is only attached to the transaction it was written for. Any other combination
    is HTTP 400.
* **Rebuilds:** the CSV, ground truth, database and manifest are prepared and validated in a private staging folder
  and moved into place only after every check passes. A failure during preparation or validation leaves the
  previous demo complete. Publication replaces four files separately; an interruption between replacements
  can leave a mixed set, which requires rebuilding the demo. The guided cases are authored for the line numbers
  of seed 20260901; this is the supported seed, and other seeds may fail case validation.
