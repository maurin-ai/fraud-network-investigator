# LinkedIn Projects entry

Draft for the public repository. The explorer demo runs locally after installation; it is not a hosted website.

**Title**

Fraud Network Investigator | Machine Learning & Graph Analytics

**Description**

> Built an end-to-end Python project for investigating suspicious transfers in IBM's synthetic AML-Data HI-Small: 5.08 million transactions, from data ingestion to a local investigation interface.
>
> • Engineered 27 transaction and historical features, using earlier minutes only for account and pair history.
> • Compared logistic regression and HistGradientBoosting with chronological train/validation/test partitions. On 1.02 million held-out transactions, test average precision was 0.422 for HGB versus 0.073 for logistic regression.
> • Built a read-only SQLite explorer with searchable alerts, frozen model decisions, source-file traceability and bounded transaction graphs. Simulator labels remain hidden until explicitly revealed.
> • Added 289 automated tests and GitHub Actions CI. The Linux workflow runs the portable tests and builds the included synthetic demos without the IBM dataset.
>
> Developed with Claude Code assistance and ChatGPT review. I defined requirements, reviewed deliveries and accepted changes. The data is synthetic; model scores are rankings, not calibrated probabilities.
>
> Code: https://github.com/maurin-ai/fraud-network-investigator

**Skills**

Python · Machine Learning · Feature Engineering · Data Engineering · scikit-learn · SQLite · Graph Analysis · Software Testing

## Where each claim is checked

| Claim | Evidence |
|---|---|
| 5.08M transactions, 27 features (own attributes + history from earlier minutes) | `reports/benchmark-v1/summary.json` (`dataset.rows`, `features`); `src/fni/modeling.py` `FEATURES`; walkthrough exercise 1 |
| 294 MiB, byte-identical on re-run | `RELATORIO_PORTFOLIO_V1.md` (re-run of 2026-12-01: SHA-256 `d84d7fb3…`) |
| Test AP 0.073 / 0.422, difference +0.349 [0.321, 0.376] | `reports/benchmark-v1/summary.json` → `test`; source `test_results.json` (its SHA-256 is recorded there); `RELATORIO_AVALIACAO_FINAL.md` |
| Test scored once, hashed freeze manifest | `final_eval/freeze_manifest.json`, `TEST_SCORING.marker.json`; `tests/test_final_eval.py` |
| Alert rate 0.64 % / 1.04 % on test | `reports/benchmark-v1/summary.json` → `test.operating_points.*.alert_rate` |
| Labels blocked unless revealed | `src/fni/explorer/api.py` (`connect`, SQLite authorizer); `tests/test_explorer.py` |
| Reload check before freezing | `src/fni/baseline.py` `verify_baseline`; `tests/test_baseline.py`, `tests/test_final_eval.py` |
| 289 tests collected; macOS without IBM artifacts: 284 pass, 5 skip; Linux CI: 281 pass, 8 skip | `docs/REPRODUCING.md`; `tests/test_explorer_demo.py`; [verified explorer-demo CI run](https://github.com/maurin-ai/fraud-network-investigator/actions/runs/46761061250) |

## Wording to avoid

* "Detects money laundering" or "fraud detection system". The data is synthetic and was not validated on real
  transactions.
* "Probability of fraud". The scores are not calibrated.
* "The graph explains why a transfer was flagged". The project has no attribution method.
* "Production-ready". It is local only, with no authentication.
