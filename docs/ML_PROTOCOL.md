# ML evaluation protocol

Status (updated 2026-11-30): **§11 is the protocol in force** (an exploratory revision).
Implemented: the chronological split report (`fni split`), the on-disk sort and the historical
feature table (`fni sort-file`, `fni build-features`, `src/fni/modeling.py`), and the
reference plus logistic-regression baseline on **train and validation only**
(`fni train-baseline`, `src/fni/baseline.py`). Not implemented yet: HistGradientBoosting and
the single final test evaluation. §§0–10 are kept for history. Where they conflict with §11,
§11 wins.

## 0. Prediction unit and data

* **Unit: one transaction (one row = one transfer).** The target is the dataset
  column `Is Laundering` (0/1).
* **The FNI synthetic sample is for testing and demonstration only.** It must not
  be used to train a model or to claim detection performance. Its illustrative
  70/15/15 chronological split (`outputs/split-synthetic/split_report.json`) is:

  | Partition | Transactions | Label 1 | Dates |
  |---|---:|---:|---|
  | train | 251 | 21 | 2022-09-01 00:49 → 2022-09-10 17:24 |
  | validation | 54 | 4 | 2022-09-10 19:08 → 2022-09-12 22:19 |
  | test | 53 | **0** | 2022-09-12 23:22 → 2022-09-14 23:27 |

  The test partition has no positive class, so recall, precision and PR-AUC
  are undefined there, and the split is flagged `insufficient_for_evaluation`.
  Four positives in validation are also far too few to choose a threshold.
  (The reviewer's split gave 250/54/54. Ours gives 251/54/53 because of rule 1.1:
  a pair of transactions at the same minute on the train/validation boundary
  stays together in train.)
* Real modelling is planned on IBM `HI-Small_Trans.csv` (see `HI_SMALL_SETUP.md`),
  starting with a time-bounded slice.

## 1. Chronological split

1.1 Sort by timestamp. **All transactions with the same timestamp go to the same
    partition.** The source has minute resolution and no ordering within a minute,
    so cutting inside a minute would invent an order.
1.2 Default fractions are 70/15/15 by transaction count. A timestamp group goes to
    the partition whose quota was not yet full when the group starts, so the final
    sizes can deviate slightly. The report shows the actual sizes.
1.3 Boundaries are strict: last train time < first validation time < first test
    time. `timestamps_shared_across_partitions` must be 0.
1.4 No shuffling and no random split, at any stage (including cross-validation:
    use expanding-window, time-ordered folds inside train only).
1.5 Optional gap: if features use a look-back window W, the evaluation is
    still valid without a gap, because features only look backwards (§3). A gap
    is needed only if labels could be revealed with delay, which is not the case
    in this dataset.

## 2. Per-partition report (implemented)

For each partition, `split_report.json` lists the transaction count, label 0,
label 1, unlabeled, share of label 1, first and last timestamp, number of
distinct timestamps, `has_both_classes` and `metrics_allowed`. It also gives an
overall `status` and the list of partitions without both classes. The file
`split_assignments.csv` maps `tx_id`/`line_no` to a partition, and contains no
labels and no features.

## 3. Duplicates across partitions

* **Exact duplicate rows** (identical in every field) share a timestamp, so
  rule 1.1 keeps them in one partition. The report counts
  `exact_duplicates_crossing_partitions`, which must be 0.
* **Repeated transfers** (same payer, payee, amounts, currencies and format at
  different times, e.g. monthly rent) are legitimate separate events. They are
  **kept**, and the ones whose occurrences fall in different partitions are counted
  (`repeated_transfers_crossing_partitions`: 1 in the synthetic sample, the rent).
  Features may use earlier occurrences, never later ones (§4).
* **Deduplication policy (approved, D24): exact duplicates are kept and flagged.** HI-Small
  has 9, an exact count after sorting. They share a timestamp, so they can never cross a
  partition boundary.

## 4. Features: only information available at prediction time

For a transaction at time *t*:

4.1 Allowed inputs are the transaction's own fields (amounts, currencies, format,
    banks, the time-of-day/day-of-week of *t*) and history **strictly before *t***:
    per-account counts, sums per currency, distinct counterparties, time since
    the account's last transfer, and graph features over a past window
    `[t − W, t)`.
4.2 **Same-timestamp events never see each other.** Transactions sharing the
    minute *t* are computed as one batch from the state at `t⁻`. File order
    (line number) must not be used as a causal order. History is updated
    once, after the whole batch.
4.3 History windows cross partition boundaries only backwards. Validation and test
    features may use train-period history, as would happen in production, but
    never the other way round.
4.4 Forbidden: anything computed over the full file (e.g. a global degree of an
    account, global PageRank), future transactions, the line number as a
    feature, and the synthetic ground-truth file.

## 5. Preprocessing fitted on train only

Scalers, encoders (e.g. category → index for currencies/formats), imputation
values, frequency caps and any feature selection are **fit on train**, then applied
unchanged to validation and test. Categories unseen in train get no column of
their own. In the implemented one-hot encoding (`handle_unknown="ignore"`) they become an
all-zero vector, which acts as the implicit "unknown" value. Class re-weighting or resampling is applied to train only. It
is never applied to validation or test.

## 6. Labels and label-derived attributes

`Is Laundering` and **anything derived from it** are allowed only for training
targets, evaluation, and retrospective exploration in the HTML report. This
includes "account touched a label-1 transfer", `n_label_1_edges`, label-1
connected groups, the label-based view selection in the demo, and the IBM
`Patterns.txt` file.
They must **never** be features. This holds even for past label-1 transfers of
the same account, because in practice labels arrive late and not for every case.
Enforced: `tests/test_modeling.py::test_features_never_depend_on_labels` checks that every
feature is identical when all labels are flipped, and that the target is not a feature.

## 7. Metrics

Reported per partition, with counts so they can be re-derived:

* **PR-AUC** (average precision) is the primary metric for a rare positive class. The
  report also gives the positive rate, which is the PR-AUC of a random scorer.
* **Precision, recall and false positives** at the chosen threshold, plus false
  positives per 1,000 transactions (alert workload).
* **Confusion matrix** (TP, FP, TN, FN) at the chosen threshold.
* ROC-AUC may be shown, but it is secondary and is never the headline metric.

## 8. Threshold and use of the test set

* The threshold is chosen **on validation only**, with the rule fixed in advance
  (e.g. maximise recall subject to precision ≥ P, or a fixed alert budget).
* The test set is used **once**, for the final evaluation of the already chosen
  model and threshold. No tuning, feature selection or model choice may look at
  test results. Any re-run after looking at test is reported as such.

## 9. When a partition lacks one of the classes

* `split_report.json` has `status: insufficient_for_evaluation`, and the affected
  partitions are listed with `metrics_allowed: false`.
* **Train without both classes:** abort training.
* **Validation without both classes** (or with too few positives to set a threshold
  meaningfully): do not choose a threshold. Re-split with a later or longer window,
  or stop.
* **Test without both classes:** report PR-AUC, precision and recall as
  **undefined** (`null`, with the reason). Do not report 0 and do not report
  accuracy as a substitute. False positives and the confusion matrix may be shown,
  marked as "no positives present".
* No result from an insufficient partition may be described as detection
  performance.

## 10. IBM HI-Small: window and sufficiency rules (pre-registered 2026-11-28)

These rules were written **before the IBM file was available**, so they cannot have
been tuned on its labels. Any later change must be justified in writing, and the
original rule must still be reported.

10.1 **Initial window `w100k`.** Start at the first minute present in the file. Add whole
     minutes in chronological order, and stop before the minute that would take the window
     above 100,000 accepted rows. The rule is implemented by `python -m fni window
     --max-rows 100000`. It uses timestamps only, never labels.
10.2 **Split** of the window: chronological 70/15/15 by §1. IBM's Kaggle page suggests
     60/20/20 for its datasets. (Superseded: §11 adopted 60/20/20 for the full period.)
10.3 **Sufficiency.** A validation or test partition is *usable for evaluation* only
     if it has **≥ 30 positives and ≥ 30 negatives**. With 30 positives, a recall of 0.5
     has a binomial standard error of about 0.09. Results will still be noisy, and are
     reported with counts.
10.4 **Expected outcome (computed from IBM's published rate, before seeing data).** HI-Small
     reports about 1 laundering transaction per 981, so `w100k` has about 100 positives and about 15 each
     in validation and test. This is **expected to be insufficient**. Positives are not uniform
     in time, so the real numbers may differ either way.
10.5 **Expansion if insufficient.** The next window is `w300k`: same start, same rule,
     `--max-rows 300000`. 300k is the largest size measured for the in-memory pipeline,
     and it gives an expected 45 positives per evaluation partition. No other parameter
     changes. If `w300k` is still insufficient, stop. A larger window requires the
     memory redesign in BENCHMARK.md first.
10.6 Windows are never shifted, trimmed or extended to include or exclude particular
     labeled transactions.
10.7 Known source caveat: IBM notes that transactions after the "primary" period (Sep
     1–10 for HI-Small) exist and are all laundering (observed later: 655 of 1,108 are, see §11). A window that starts at the first
     minute and holds ≤ 300k rows is not expected to reach them. The profile reports
     the per-day label counts to confirm this.

## 11. Protocol v2 for the first experiment: EXPLORATORY REVISION (fixed 2026-11-30)

**Status.** This revision was written **after** inspecting the HI-Small profile (per-day volumes
and label rates), the feature coverage per day (share of new accounts, computed without labels)
and the partition counts below. It is **not pre-registered**. It was fixed **before any model
was trained or any score was computed**, so no model result could influence it. From here on,
any change must be logged as a further revision, with its reason.

11.1 **Outcome of §10.** `w100k` covered 2022-09-01 00:00–00:08 (98,395 rows) and had 7
     positives, and validation and test had 0. It was insufficient, as §10.4 predicted.
     Rule 10.5 (`w300k`) was **not executed**. The first minutes of Sep 1 hold about 11k rows
     per minute (98,395 rows in 9 minutes), and Sep 1 alone has 1.11M rows. A window of
     300k rows or fewer would therefore cover only a fraction of the first day, with no
     daily cycle and almost no history, which is unsuitable for any model. The memory limit that motivated small windows no longer applies
     because the modeling base is now built by streaming (MODELING_BASE.md: peak below 300 MiB).
     §10 is therefore superseded by this section.
11.2 **Data and partitions.** The full HI-Small file, sorted by time on disk. The
     **primary period** is 2022-09-01 00:00 to 2022-09-10 23:59, split chronologically
     **60/20/20** with whole minutes. This replaces the 70/15/15 of §1.2, for comparability
     with IBM's recommendation. Validation starts at 2022-09-06 13:35 and test at
     2022-09-08 16:10.

     | Partition | Rows | Label 1 | Label 1 rate | Period |
     |---|---:|---:|---:|---|
     | train (all) | 3,046,524 | 2,297 | 0.75 ‰ | 09-01 00:00 → 09-06 13:34 |
     | ↳ burn-in (Sep 1) | 1,114,921 | 322 | 0.29 ‰ | history only (11.4) |
     | ↳ train-fit | 1,931,603 | 1,975 | 1.02 ‰ | 09-02 00:00 → 09-06 13:34 |
     | validation | 1,015,295 | 1,082 | 1.07 ‰ | 09-06 13:35 → 09-08 16:09 |
     | test | 1,015,418 | 1,143 | 1.13 ‰ | 09-08 16:10 → 09-10 23:59 |
     | tail (excluded) | 1,108 | 655 | 591 ‰ | 09-11 00:05 → 09-18 16:18 |

     Every evaluation partition has far more than 30 positives (§10.3). That still means only
     about 1,100 positives, so results carry sampling noise and are reported with counts.
11.3 **Tail after Sep 10.** A separate `tail` partition. It is excluded from fitting,
     preprocessing, threshold choice and every headline metric. The reasons are IBM's note that
     post-period transactions are anomalous, a volume collapse (about 140 rows per day) and a label
     rate about 600× higher. Evaluating there would reward detecting the end of the simulation,
     not laundering. The tail is reported descriptively and kept in the feature table. It
     may get a clearly labeled out-of-period score summary, which is never combined with test.
11.4 **Burn-in.** Rows from Sep 1 update the history state but are **not used to fit** the
     primary models. On Sep 1, 33 % of payers and payees have no history (Sep 2: 9 %;
     from Sep 3: below 0.5 %), and the day is an outlier in volume (1.11M) and label rate.
     As a secondary sensitivity check, the same models are also fit on all train rows.
11.5 **Features v1** (`fni.modeling.FEATURES`, 27 columns). They cover the transaction's own fields
     (log amounts, both currencies, format, cross-currency/self/same-bank flags, hour,
     weekday), plus the payer, payee and pair history **strictly before the row's minute**
     (counts, distinct counterparties, minutes since last activity and since first seen,
     is-new flags, and previous transfers on the pair and on the reverse pair).
     * Excluded: labels and anything derived from them; same-minute aggregates; whole-file
       statistics; `timestamp`, `minute_index` and `source_line`, which are identifiers only;
       and any currency conversion (D30).
     * "New" means "first seen in this file", not "new in the simulated world".
     * Secondary ablation: without `day_of_week` and `hour`, because 10 days with distinct
       weekday composition could make them proxies for the period.
11.6 **Preprocessing** is fitted on train-fit only: category → index with an explicit
     "unknown" value, imputation of missing "minutes since" values plus a missing
     indicator, and standardization (for the linear model). It is then applied unchanged
     to validation, test and tail.
11.7 **Models, in this order.**
     * (0) A constant reference. Its PR-AUC equals the positive rate.
     * (1) **Baseline:** logistic regression (L2, `class_weight="balanced"`), with C chosen
       from {0.01, 0.1, 1} on validation PR-AUC.
     * (2) **Conventional model:** `sklearn` HistGradientBoostingClassifier with native
       categoricals, **early stopping off**, and a grid of at most 6 configurations
       (learning rate {0.05, 0.1} × max_iter {200, 400, 800}), chosen on validation PR-AUC.
     * Seeds are fixed. No GNN until (1) and (2) are reported.
11.8 **Metrics** as in §7, per partition, with counts. PR-AUC also gets a 95 % stratified
     bootstrap interval (1,000 resamples). This is approximate, because transactions are not
     independent.
11.9 **Operating threshold, fixed now.** It is an alert budget of the **top 0.5 % of transactions
     by score on validation**: about 5,000 alerts per 1M rows, about 5× the validation
     prevalence. The threshold is that validation score quantile, applied unchanged to test.
     At it we report precision, recall, false positives, false positives per 1,000 and the
     confusion matrix. A secondary operating point is the F1-maximizing threshold on
     validation, also applied unchanged to test.
11.10 The **test partition is scored once**, after model, hyperparameters and threshold are frozen.
     The output files are then frozen. Any later re-run is reported as such.
11.11 If memory or time require it, negatives may be **subsampled in train-fit only**, with the
     ratio stated and seed fixed. Validation and test are never subsampled.
     PR-AUC is computed on the untouched partitions.
11.12 §9 (missing class) still applies. The current counts satisfy it.
11.13 **Baseline implementation details**, fixed before the first fit and before any
     validation score was seen. They refine 11.6–11.9:
     * Inputs are exactly `fni.modeling.FEATURES`. The feature table is `hi-small_features_v1_1.csv`,
       which corrects the self-transfer counterparty count; its SHA-256 is checked while reading.
     * Logistic regression gets one-hot currencies and format (`handle_unknown="ignore"`).
       Counts and "minutes since" columns get `log1p` (stateless) → median imputation with a
       missing indicator → standardization. Other numeric columns get imputation with an
       indicator → standardization. All of this is fit on train-fit only.
     * `LogisticRegression(C, class_weight="balanced", solver="lbfgs", max_iter=1000)` uses the
       default L2 penalty, and its seed is recorded. Selection is the maximum validation Average
       Precision. On a tie, the smaller C wins.
     * Scores are `decision_function` values: ranking scores, **not calibrated probabilities**.
     * Operating point: **alert iff score ≥ t**, where t is the k-th highest validation score and
       k = ⌈0.005·n_validation⌉. All rows tied at t are alerted, and the realized rate and the tie
       count are reported. t is stored as an exact float (and its hex form). The pipeline emits
       **float32** scores, so future comparisons cast t to float32. It is applied
       unchanged to future data, and its quantile is never recomputed there.
     * Test and tail rows are discarded inside each CSV chunk as it is read. They are never kept,
       transformed or scored in this step.
11.14 **HistGradientBoosting configuration, frozen before any HGB fit** (2026-11-30; full
     record in `outputs/ibm-hi-small/hgb/config.json`, with its SHA-256 next to it):
     * Same table (SHA-256 checked while reading), same 27 FEATURES, same train-fit
       (burn-in excluded) and validation rows. Test and tail are never kept or scored.
     * **Class weighting fixed in advance: `class_weight="balanced"`.**
     * Grid: learning_rate ∈ {0.05, 0.1} × max_iter ∈ {200, 400, 800}, run **sequentially**, six
       configurations, `early_stopping=False`, `random_state=20261130`. All other parameters
       are explicitly the sklearn 1.9.1 defaults (max_leaf_nodes 31, min_samples_leaf 20,
       l2_regularization 0, max_bins 255, max_features 1.0, …).
     * Categorical inputs use the native categorical support. An `OrdinalEncoder` fit on train-fit
       only builds the vocabulary. Unknown categories are encoded as NaN, so HGB treats them as
       missing. Numeric columns pass through unchanged (no scaling or imputation). The
       logistic preprocessing is **not** reused.
     * Selection is the maximum validation AP. Exact ties go to the smaller max_iter, then the
       smaller learning_rate. The operating point follows the same rule as §11.13.
     * Budget: 6 GiB peak RSS per process. If it is breached, stop and document. The grid is not
       changed or extended silently.
11.15 **Final evaluation procedure** (implemented in `src/fni/final_eval.py`; written before any
     test result was seen):
     * Candidates are frozen as they are: the constant reference, logistic C=1 and HGB
       lr 0.1 · 800. Primary thresholds (`>=`): logistic `0x1.0d61300000000p+2` in float32,
       HGB `-0x1.8c7571179d51ap+1` in float64. The secondary F1 thresholds come from
       validation. **No threshold or quantile is recomputed on test.**
     * `fni final-freeze` reads the whole CSV once to verify its SHA-256 (test rows are parsed and immediately discarded); only validation rows are retained, to reproduce the saved scores. Test rows are never kept, transformed, scored or used for any choice.
       (Correction 2026-11-30: an earlier wording said it "never reads test rows".) It hashes every artifact, checks the
       metadata (table hash, selected configuration, parameters, feature order, score
       dtypes), and re-scores validation, requiring exact reproduction of the scores, row
       order and alert counts at all four thresholds. Any divergence stops the process before test.
     * `fni final-score` runs **once**. An exclusive marker refuses any second run into the same output folder,
       including after a partial run. (Clarification 2026-12-01: the marker protects one output folder; it does not
       stop a deliberate re-run into another folder. The one-time use of the test is a protocol commitment.) Artifacts are re-hashed first. Only test rows are kept (the tail is
       dropped while reading). The SHA-256 of the bytes read is checked before scoring. Scoring
       uses `decision_function` only, with no fit or refit, and the test set is not subsampled.
     * Reported: AP (reference, logistic, HGB) and, at both frozen operating points, precision,
       recall, TP/FP/TN/FN, the number and realized rate of alerts and false positives per
       1,000. Intervals use 1,000 stratified resamples with seed 20261130, paired across models.
     * Test results must not be used to choose models, features or thresholds. Anything that follows
       is a new experiment on a new protocol revision.
