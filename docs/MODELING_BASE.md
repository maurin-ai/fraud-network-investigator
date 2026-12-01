# Modeling base for the first experiment (IBM HI-Small)

Status (updated 2026-11-30): base v1.1 built, verified and measured. The reference, the logistic baseline and HistGradientBoosting were trained and selected on validation, and the frozen candidates were evaluated ONCE on test (`RELATORIO_AVALIACAO_FINAL.md`: test AP 0.073 logistic, 0.422 HGB). The protocol it
serves is ML_PROTOCOL.md §11, an exploratory revision (not pre-registered).

The data are **IBM AML-Data HI-Small**: synthetic, from IBM's simulator, licensed CDLA-Sharing-1.0.
This is *not* the project's own FNI synthetic sample, which remains for tests and demos only.

## 1. Design: a modeling table separate from the visualization graph

```
HI-Small_Trans.csv (raw, read-only, 5.08M rows, NOT time-ordered)
   │  fni sort-file      on-disk chunked sort (500k rows/chunk) + k-way merge; lines verbatim
   ▼
hi-small_sorted_trans.csv  + .linemap.csv (sorted line → source line) + .sort.json (SHA-256s, stats)
   │  fni build-features streaming, one minute at a time; compact per-account state
   ▼
hi-small_features_v1_1.csv   + .manifest.json (bounds, counts per partition, feature list, rules)
   │  (next delivery) load per partition → preprocessing fit on train-fit → models
   ▼
(not yet) baseline vs conventional model
```

* **No NetworkX in the modeling path.** The full `MultiDiGraph` would cost about 2.2 KB per
  transfer, about 11 GB for HI-Small by extrapolation (BENCHMARK.md). The first model is
  tabular. Graph information enters only through counts kept in compact state (counterparties,
  pair and reverse-pair history). The visualization graph stays limited to small windows
  and ego networks.
* **Why stdlib streaming rather than a columnar engine for this step.** History features
  are inherently sequential: each minute's features depend on the state left by every
  earlier minute, and same-minute rows must be processed as one batch. A columnar engine
  (Polars/pyarrow) would help with loading and with window aggregations, but this per-minute
  state machine would still be a row loop. It would also add a dependency that the
  measurements below show is not needed for this step. Columnar storage
  (Parquet via pyarrow) is planned for the **training** step, where partitions are loaded
  column by column.
* **Explicit budget:** at most 2 GiB of peak RSS for any preparation step, and about 4 GB of disk
  for interim files. Measured: below 300 MiB and 1.2 GB (section 4).

## 2. Feature table `hi-small_features_v1_1.csv`

* One row per transaction (5,078,345), in time order.
* Columns:
  * identifiers: `source_line`, `timestamp`, `minute_index`, `partition`;
  * 27 features (`fni.modeling.FEATURES`);
  * `target_is_laundering`.
* Leakage rules are enforced by code and tests (`tests/test_modeling.py`):
  * rows of the same minute never see each other;
  * a row's features do not change when future rows are added or altered;
  * features are identical when every label is flipped;
  * the target is not among the features.
* `source_line` plus the line map give full traceability to the original file.
* Exact duplicates: 9 rows, an exact count. They are **kept** and flagged in the manifest (D24).

## 3. Historical coverage, the tail and rare positives

| Day | Rows | Payers new to the file | Payees new to the file | Pair seen before |
|---|---:|---:|---:|---:|
| 09-01 | 1,114,921 | 32.7 % | 33.0 % | 38.5 % |
| 09-02 | 754,449 | 8.9 % | 0.9 % | 75.6 % |
| 09-03 → 09-10 | 207k–654k per day | ≤ 0.3 % | ≤ 0.1 % | 89–98 % |
| 09-11 → 09-18 (tail) | 11–396 per day | 0–1.7 % | 0–9 % | 27–48 % |

* **Cold start.** The file starts with no history, so on Sep 1 a third of the accounts look
  "new". The protocol uses Sep 1 as **burn-in**: it builds history but is not used to fit
  the models (§11.4). Even after burn-in, history means "since 2022-09-01 00:00", not the
  account's true past in the simulated world.
* **Tail.** It has 1,108 rows, 59 % labeled 1, and lies after the primary period. It forms a
  separate `tail` partition, excluded from fitting and from headline metrics (§11.3).
  This is stated openly: the tail is neither dropped silently nor folded into test.
* **Rare positives.** About 1 positive per 1,000 rows in train-fit, validation and test (about 2,000 /
  1,100 / 1,100 positives). Evaluation will rely on PR-AUC and alert-budget metrics,
  with counts. Accuracy is meaningless here: always answering 0 gives 99.9 %.
* **Sampling.** The base uses **all** rows and does no sampling. If training needs it,
  negatives may be subsampled in train-fit only (§11.11). Validation and test always keep the
  real class ratio.

## 4. Measured resources

One run per step, each in its own process, timed by `scripts/measure.py`. Peak RSS includes the
interpreter. No variance is estimated. Machine: Apple Silicon arm64, 10 cores, 16 GiB,
macOS 26.5.2, Python 3.14.0. Logs are in `outputs/ibm-hi-small/measurements_*.jsonl`.

| Step | Input | Wall time | Peak RSS | Output on disk |
|---|---|---:|---:|---:|
| Streaming profile (validation run of 2026-11-30) | 5.08M rows | 39.6 s | 175 MiB | 1 MB |
| `sort-file` (11 chunks of 500k) | 5.08M rows | 24.9 s | 187 MiB | 476 MB + 79 MB map (+ 476 MB temporary, deleted) |
| `build-features` | 5.08M rows | 61.1 s | 297 MiB | 687 MB |

State held by `build-features`: 515,088 accounts in 8 int64 arrays (about 33 MB), the
account-id dict, and a dict of 1,015,736 pair keys. All of it fits in under 300 MiB in total.

## 5. Estimate for the training step (NOT measured)

* Train-fit has 1.93M rows × 27 features. As float32 that is about 0.21 GB, and validation plus
  test is about 0.22 GB. Loading through pandas with categorical dtypes should peak at
  **about 1.5–3 GB**. Reading Parquet column by column (pyarrow) should be lower.
* HistGradientBoosting bins features to uint8 (about 50 MB for train-fit). A fit of 200–800
  iterations on 10 cores is **expected to take minutes**, and a 6-configuration grid
  **tens of minutes**. Logistic regression on about 60 one-hot/scaled columns should take
  about a minute per value of C.
* All of these are estimates, to be **replaced by measurements** in the training report.
  The budget for training is 6 GiB peak RSS. If that is exceeded, subsample
  negatives in train-fit (§11.11) and report it.
* New dependencies needed next: scikit-learn, pandas, pyarrow (pinned when installed).

## 6. Limitations

* `Amount Received` / `Receiving Currency` semantics are unresolved (D30). There is no conversion,
  and amounts are modeled as a log value together with the currency.
* History features have no time decay and cover at most about 10 days. "New account" is relative
  to the file.
* Weekday and hour may act as period proxies over a 10-day span, so an ablation is planned.
* The partition counts and per-day rates were seen before the protocol was fixed, so
  §11 is exploratory, not pre-registered.
* Everything here is simulator output. Patterns learned may reflect IBM's generator, not
  real-world laundering.
