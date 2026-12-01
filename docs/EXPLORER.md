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
