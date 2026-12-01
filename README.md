# Fraud Network Investigator

[![Tests](https://github.com/maurin-ai/fraud-network-investigator/actions/workflows/tests.yml/badge.svg)](https://github.com/maurin-ai/fraud-network-investigator/actions/workflows/tests.yml)

**From transaction logs to ranked alerts and traceable network context.**

A Python machine-learning and data-engineering portfolio project: process transaction logs,
compare models on a later time period, then investigate an alert through its earlier transfers.
Every alert links back to the original source-file line.

| Data processed | Held-out test period | Test average precision |
|---|---|---|
| **5.08 million** synthetic transactions | **1.02 million** transactions | **0.422 HGB** vs **0.073 logistic regression** |

- **Chronological ML:** 27 transaction and historical features, with history computed from earlier minutes only.
- **Investigation interface:** searchable alerts, model scores, and a directed transaction graph backed by SQLite.
- **Reproducible engineering:** pinned dependencies, traceable artifacts, a small included demo, and automated tests.

> The benchmark uses **synthetic IBM AML-Data**, not real customer transactions.
> Scores rank transfers; they are **not calibrated probabilities**. The graph provides investigation
> context, not an explanation of the model's decision.

![Investigate an alert and its earlier transaction network](docs/screenshots/explorer_05_case_context_hop2.jpg)

**Start here:** [small demo and full reproduction](docs/REPRODUCING.md) ·
[versioned benchmark results](reports/benchmark-v1/summary.json) ·
[project walkthrough and exercises, in Portuguese](docs/PROJECT_WALKTHROUGH.md)

## The problem

In a payment network, most transfers are legitimate. A small share (0.11 % of the test period here) is
flagged by the simulator as laundering. The project asks a practical question: **if an analyst can only review
a small budget of transfers, which ones should come first, and what context helps review them?**

To answer it honestly, the project keeps three things apart:

1. **Model decision:** a score and a decision at a threshold frozen on the validation period.
2. **Observed context:** the account's earlier transfers, drawn as a directed graph. This is context for the
   analyst, *not* an explanation of why the model scored the transfer.
3. **Simulator label:** hidden by default and revealed only on request. It is never used to pick, sort or filter
   alerts.

## How the application works

```mermaid
flowchart TB
    A["HI-Small_Trans.csv<br/>5,078,345 transfers<br/>(git-ignored)"] --> B["fni sort-file<br/>external sort + line map"]
    B --> C["fni build-features<br/>27 features: the transfer's own attributes<br/>+ history from earlier minutes only"]
    C --> D["Chronological split<br/>train 60 % · validation 20 % · test 20 %"]
    D --> E["Train on train<br/>logistic regression · HistGradientBoosting"]
    E --> F["Select and set thresholds<br/>on validation only"]
    F --> G["fni final-freeze<br/>hash every artifact"]
    G --> H["fni final-score<br/>test scored ONCE<br/>(run-once marker)"]
    H --> I["fni explorer-index<br/>read-only SQLite,<br/>hash-bound to the freeze"]
    C --> I
    I --> J["fni explorer<br/>127.0.0.1:8800"]
    J --> K["Overview · Alerts · Case details"]
```

```mermaid
flowchart TB
    subgraph Explorer["Explorer (stdlib HTTP server, read-only)"]
        API["/api/alerts · /api/case/&lt;source_line&gt;"] --> Q["SQLite: tx · scored · features"]
        API -. "explicit reveal only" .-> LBL["labels table<br/>(denied by an SQLite authorizer otherwise)"]
        API --> CTX["Context: transfers with minute &lt; event minute<br/>capped by transfer and account budgets"]
    end
```

* **Features.** Each transfer gets 27 model inputs: attributes of the transfer itself (amounts, currencies,
  format, cross-currency, self-transfer, same bank, hour, day of week) and historical attributes of the payer, the
  payee and the pair (counts, counterparties, time since last activity), computed only from earlier minutes.
  Labels are never used as inputs.
* **Alerts** lists the scored validation or test transfers. You can sort by either model's score or by time,
  filter by frozen decision, currency, format or account, and page through the results.
* **Case details** shows one transfer: its traceable `source_line`, both scores and four frozen decisions,
  its 27 model inputs, and a directed graph of the earlier transfers of the payer and payee (1 or 2 hops).
  Direction, self-transfers and repeated transfers are kept. Amounts are summarized per currency and never
  added across currencies.

| Alerts | Case details (context, 2 hops) |
|---|---|
| ![Alerts](docs/screenshots/explorer_02_alerts.jpg) | ![Case context](docs/screenshots/explorer_05_case_context_hop2.jpg) |
| **Case details (label hidden by default)** | **Case details (retrospective label reveal)** |
| ![Case](docs/screenshots/explorer_03_case_label_hidden.jpg) | ![Revealed](docs/screenshots/explorer_06_case_label_revealed.jpg) |

## Main results (IBM HI-Small, frozen first experiment)

Two candidates were tuned and selected on **validation**, frozen with SHA-256 hashes, and scored **once** on the
**test** period. A run-once marker refuses any second test scoring. Full details:
[RELATORIO_AVALIACAO_FINAL.md](RELATORIO_AVALIACAO_FINAL.md) (Portuguese) and [docs/ML_PROTOCOL.md](docs/ML_PROTOCOL.md) §11.
A versioned, aggregate copy of every number below, with the candidates, partitions, thresholds, limitations and
the SHA-256 of each source file, is in [reports/benchmark-v1/summary.json](reports/benchmark-v1/summary.json). The
frozen HGB grid is versioned as [configs/hgb_hi_small_v1.json](configs/hgb_hi_small_v1.json).

| Partition (chronological) | Rows | Simulator label = 1 | Use |
|---|---:|---:|---|
| train, 2022-09-01 to 09-06 13:34 | 3,046,524 | 2,297 | fit (09-01 is burn-in: history only) |
| validation, to 09-08 16:09 | 1,015,295 | 1,082 | choose C / configuration, set thresholds |
| test, to 09-10 23:59 | 1,015,418 | 1,143 | scored once with frozen models |
| tail, 09-11 to 09-18 | 1,108 | 655 | excluded (end-of-simulation anomaly) |

**Average precision (AP)**

| Model | Validation AP | Test AP (approx. 95 % CI, stratified bootstrap) |
|---|---:|---:|
| Constant reference (= positive rate) | 0.001 | 0.001 |
| Logistic regression (L2, C = 1, balanced) | 0.099 | 0.073 [0.063, 0.086] |
| HistGradientBoosting (lr 0.1, 800 iterations, balanced) | 0.471 | 0.422 [0.393, 0.453] |

The paired test difference, HGB minus logistic, is +0.349 with an approximate 95 % CI of [0.321, 0.376].

**Frozen operating points.** The primary threshold is the top 0.5 % of *validation* scores; the secondary
threshold maximizes F1 on validation. Both use `score >= threshold`.

| Operating point | Model | Validation: alerts · precision · recall | Test: alerts · precision · recall |
|---|---|---|---|
| Primary (0.5 % of validation) | Logistic | 5,077 · 8.2 % · 38.5 % | 10,542 · 5.5 % · 50.9 % |
| Primary (0.5 % of validation) | HGB | 5,077 · 13.6 % · 63.7 % | 6,457 · 10.3 % · 58.3 % |
| Secondary (F1-max on validation) | Logistic | 1,810 · 12.9 % · 21.5 % | 3,963 · 7.8 % · 27.1 % |
| Secondary (F1-max on validation) | HGB | 790 · 59.9 % · 43.7 % | 744 · 60.1 % · 39.1 % |

**Why validation and test differ.** Validation was used for every choice: hyper-parameters, model selection
and thresholds, so validation numbers are optimistic. The test period is a later stretch of time that was held
out for the frozen candidates only: it was scored once, after models and thresholds were frozen, and no choice
used it.
The thresholds were frozen as score values, not as alert rates. On test, the "0.5 %" threshold produced a
**1.04 %** alert rate for the logistic model and **0.64 %** for HGB. The score distribution shifted between
periods, which is one more reason to treat scores as rankings rather than probabilities.

## Limitations

* **Synthetic data.** HI-Small comes from a simulator. Results say nothing about real banks, and the labels
  are the simulator's ground truth.
* **Scores are not calibrated.** They are `decision_function` values from class-weighted models (log-odds
  scale), so a score of 2 does not mean a probability. Fixed thresholds drift with the data, as the test alert
  rates show.
* **One test window.** The test is a single continuous window of about 2.3 days. The bootstrap intervals do not
  capture variation between periods or dependence between accounts.
* **The graph is context, not an explanation.** Fan-in, fan-out and cycles also occur in legitimate activity.
  The project includes no attribution method such as SHAP.
* **Scale.** The NetworkX visualization path is validated only up to 300k transfers. The 5M-row modeling path
  streams from disk instead. Measured peaks: features 288 MiB, logistic training 4.3 GiB, explorer queries
  123 MiB.
* **Not production software.** There is no authentication or multi-user support, and it binds to localhost
  only. The full benchmark was measured on Python 3.14.0, macOS arm64. Portable tests and the small demo also pass in GitHub Actions on Ubuntu with Python 3.14.

## Run it

Requires **Python ≥ 3.12, except 3.14.1**.

```bash
cd fraud-network-investigator
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
export PYTHONPATH=src
```

### A. Small demo: FNI synthetic sample, no download (about a minute)

This uses `data/synthetic/fni-synthetic-v1_trans.csv`, a small dataset **made for this project** in the IBM
column layout. **It does not reproduce the IBM machine-learning benchmark or the explorer.** It shows ingestion,
validation, the network graph and the HTML report.

```bash
.venv/bin/python -m fni generate-synthetic --out /tmp/fni-check --seed 20260901   # byte-identical to data/synthetic/
.venv/bin/python -m fni demo --out outputs/demo-local                             # ingest, analyze, graph, HTML
open outputs/demo-local/network.html
.venv/bin/python -m pytest -q                                                     # 210 pass, 5 skip without IBM files
```

### B. Full path: IBM HI-Small, the benchmark and the explorer

This needs the 475 MB `HI-Small_Trans.csv` from Kaggle (login required), about 6 GiB of free memory, and
several minutes per stage. Step-by-step commands, measured times and the expected hashes are in
**[docs/REPRODUCING.md](docs/REPRODUCING.md)**. Once the frozen results exist:

```bash
.venv/bin/python -m fni explorer-index    # ~49 s, builds data/interim/ibm/explorer.sqlite (1.8 GB)
.venv/bin/python -m fni explorer          # http://127.0.0.1:8800
```

### Two-minute demo (explorer)

1. **Overview (30 s).** Point out that the data is synthetic, the split is chronological, HGB beats logistic on
   test (0.422 vs 0.073 AP), and the thresholds were frozen on validation but give a different alert rate on test.
2. **Alerts (30 s).** Sort by HGB score and filter `hgb_f1`. Note the "not probabilities" banner and that labels
   are absent.
3. **Case details (45 s).** Open `source_line` 1928514. Show its line in the source file and both scores. Switch
   the context to 2 hops and point at the limits: earlier transfers only, with the event drawn in addition.
4. **Reveal (15 s).** Click "Reveal label (retrospective)". The simulator says 1, and 17 of the 59 shown context
   transfers are also labeled 1. Stress that this comes *after* the decision and the context.

## Repository guide

```
src/fni/            ingestion, synthetic generator, graph + HTML report, modeling base, models, final evaluation
src/fni/explorer/   SQLite index, read-only API, case graph, local server, single-page UI
tests/              pytest suite (IBM-dependent integrations skip automatically)
scripts/            measurement helpers, HGB grid runner, IBM validation sequence, explorer benchmark
docs/               protocol, decisions, data source, benchmark, explorer, reproduction, walkthrough
configs/            versioned copy of the frozen HGB grid configuration
reports/            versioned aggregate benchmark summary (no per-transaction data)
RELATORIO_*.md      per-delivery reports (Portuguese)
```

| Document | What it covers |
|---|---|
| [docs/REPRODUCING.md](docs/REPRODUCING.md) | Small demo vs full IBM path, test matrix, what to publish |
| [docs/PROJECT_WALKTHROUGH.md](docs/PROJECT_WALKTHROUGH.md) | Guided tour with exercises (Portuguese) |
| [docs/ML_PROTOCOL.md](docs/ML_PROTOCOL.md) | Evaluation protocol: split, selection, thresholds, one-time test |
| [docs/EXPLORER.md](docs/EXPLORER.md) | Explorer architecture, safeguards, measured latency |
| [docs/MODELING_BASE.md](docs/MODELING_BASE.md) | Sort and time-safe features for HI-Small |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log (D1 to D48) |
| [docs/DATA_SOURCE.md](docs/DATA_SOURCE.md) | Source, licenses, fields, label caveats |
| [docs/BENCHMARK.md](docs/BENCHMARK.md) | Graph-path time and memory measurements |
| [docs/HI_SMALL_SETUP.md](docs/HI_SMALL_SETUP.md) | Downloading only `HI-Small_Trans.csv` |

### Other commands (graph / report path)

```bash
.venv/bin/python -m fni ingest data/synthetic/fni-synthetic-v1_trans.csv --out outputs/ingest-local
.venv/bin/python -m fni demo --focus 900:F00SHARED --hops 1 --direction out --max-nodes 25 --max-edges 40 --out outputs/demo-focus
.venv/bin/python -m fni split data/synthetic/fni-synthetic-v1_trans.csv --out outputs/split-local
```

Every command checks its planned outputs against its inputs **before writing anything**, including symlinks,
hard links and case variants. On a collision it exits with code 2 and writes nothing. Each output carries a
`provenance` block with the source path, the SHA-256 of the source bytes and the tool version.
In the HTML report, a node is a `bank:account` and each arrow is one transfer. Orange marks the dataset's
label, **not a prediction**. Each view is capped by account and transfer budgets that never look at labels.

## Continuous integration

[GitHub Actions](https://github.com/maurin-ai/fraud-network-investigator/actions/workflows/tests.yml)
installs the pinned dependencies, runs pytest, and builds the included synthetic demo on Linux.
It does not download the IBM dataset or reproduce the full ML benchmark.

Verified on Ubuntu 26.04 / Python 3.14.10: **208 passed, 7 skipped**. Five skips require the optional IBM
artifacts; two require a case-insensitive filesystem. On the clean macOS checkout the corresponding
result was **210 passed, 5 skipped**. The complete local suite with IBM artifacts has **215 tests**.

## Development note

This project was built with AI assistance (Claude Code) under a review loop. A second assistant (ChatGPT)
reviewed each delivery, and the author decided what to accept. Every number above comes from a saved artifact
(aggregated in `reports/benchmark-v1/summary.json`), and the Portuguese `RELATORIO_*.md` reports record what was implemented, tested or only planned
at each step.

## License

The project code is distributed under the [MIT License](LICENSE). IBM AML-Data has its own
**CDLA-Sharing-1.0** data license and is not included in this repository. The included FNI sample
was generated specifically for this project. See [data sources](docs/DATA_SOURCE.md).
