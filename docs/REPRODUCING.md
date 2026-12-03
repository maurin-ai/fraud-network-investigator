# Reproducing the project

There are two paths. Only the second one reproduces the machine-learning benchmark.

| | A. Small demo | B. Full IBM HI-Small path |
|---|---|---|
| Data | FNI synthetic sample, **made for this project** (`data/synthetic/`, 36 KB, included) | IBM `HI-Small_Trans.csv`, 475,664,283 bytes, from Kaggle (login, CDLA-Sharing-1.0) |
| Shows | Ingestion and validation, network graph, HTML report, chronological split report | Time-safe features, logistic and HGB models, frozen thresholds, one-time test evaluation, explorer |
| Reproduces the IBM benchmark? | **No** | Yes |
| Time / memory | About a minute, < 200 MiB | Tens of minutes; training peak 4.3 GiB (budget 6 GiB) |

Environment used for every measurement: Python 3.14.0, macOS arm64, pinned `requirements*.txt`.

## Setup (both paths)

```bash
cd fraud-network-investigator
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
export PYTHONPATH=src
```

## A. Small demo (no download)

```bash
.venv/bin/python -m fni generate-synthetic --out /tmp/fni-regen --seed 20260901   # regenerates the sample
shasum -a 256 /tmp/fni-regen/* data/synthetic/*                                   # identical pairs
.venv/bin/python -m fni demo --out outputs/demo-local
open outputs/demo-local/network.html
.venv/bin/python -m fni split data/synthetic/fni-synthetic-v1_trans.csv --out outputs/split-local
.venv/bin/python -m pytest -q
```

**Checked on 2026-12-01** in a clean temporary copy that had no `data/raw`, `data/interim`, `models` or
`outputs/ibm-hi-small`, and a fresh virtual environment:
* the regenerated sample was byte-identical to `data/synthetic/`;
* `demo` wrote `network.html`, `summary.json`, `ingestion_report.json`, `rejected_rows.csv` and `run_manifest.json`
  (358 transfers in the graph, peak 118 MiB);
* `split` completed;
* `pytest`: **196 passed, 4 skipped** at Portfolio v1; after Portfolio v1.1 (same check, re-run): **210 passed, 5 skipped**.

This path does **not** train models, does not use IBM data, and does not start the explorer.

## Test matrix

| Group | Needs IBM files? | In a clean checkout |
|---|---|---|
| Ingestion, schema, synthetic generator, graph, report, split, profile/window, safety (`test_ingest`, `test_synthetic_and_pipeline`, `test_graph`, `test_profile_window`, `test_regressions_1_1`) | No | Run |
| Modeling base, logistic, HGB, final evaluation (`test_modeling`, `test_baseline`, `test_hgb`, `test_final_eval`) | No: small generated tables in temporary folders | Run |
| Explorer v1 / v1.1 on fixtures (`test_explorer` crafted-DB tests, `test_explorer_v1_1`) | No | Run |
| **Optional integrations:** 3 real-index tests in `test_explorer.py` (scores ↔ saved arrays, rows ↔ source file, live server) | Yes: `data/interim/ibm/explorer.sqlite` and the frozen arrays | Skipped |
| Benchmark summary is aggregate and path-free (`test_benchmark_summary`) | No | Run |
| **Optional integrations:** `test_config_fixture_is_identical_to_frozen_config` (configs copy == frozen config) and `test_summary_equals_a_fresh_build_from_the_frozen_sources` | Yes: the frozen `outputs/ibm-hi-small/` JSON files | Skipped |

With every IBM artifact present, the suite ran **215 passed** before the pre-publication fixes; in a clean checkout,
**210 passed, 5 skipped**. With the graph improvements (2026-12-02): **325 tests collected**, **320 passed, 5 skipped** on macOS without the IBM artifacts.
With the browser-demo redesign (published 2026-12-03): **326 tests collected**, **321 passed, 5 skipped** on macOS without the IBM artifacts.
The [Security Print Pages workflow](https://github.com/maurin-ai/fraud-network-investigator/actions/runs/47136077458)
passed **318 tests with 8 skipped** on Ubuntu for commit `32f5c85`, then built and deployed successfully.
The [graph-update Pages verification job](https://github.com/maurin-ai/fraud-network-investigator/actions/runs/46900116241)
passed **317 tests with 8 skipped** on Ubuntu for commit `0b9c58d`.
With the static preview (2026-12-02): **311 tests collected**, **306 passed,
5 skipped** on macOS without the IBM artifacts. The [Pages verification job](https://github.com/maurin-ai/fraud-network-investigator/actions/runs/46887449787) passed **303 tests with 8 skipped** on Ubuntu before a successful static build and deployment. With the explorer demo: **289 tests collected**, **284 passed, 5 skipped** on macOS
without the IBM artifacts. After the pre-publication fixes (2026-12-01): **263 tests collected**, **258 passed, 5 skipped** on macOS
without the IBM artifacts. The explorer-demo Linux CI verified **281 passed, 8 skipped** (see below).
The full suite with IBM artifacts has not been re-run on this copy.

The modeling and final-evaluation tests consume what the real commands write: the logistic baseline's
`verification.json` is produced by `run_baseline` itself (it is no longer written by a test fixture), and the HGB
tests read the versioned `configs/hgb_hi_small_v1.json`.

### GitHub Actions on Linux

The repository includes `.github/workflows/tests.yml`. Before the pre-publication fixes, Ubuntu 26.04 /
Python 3.14.10 reported **208 passed, 7 skipped**, and the synthetic demo completed.
After the fixes, the [run for commit `682aea1`](https://github.com/maurin-ai/fraud-network-investigator/actions/runs/46720439154)
on 2026-12-01 verified **255 passed, 8 skipped**, and generated the synthetic demo successfully on the same
OS/Python series. With the explorer demo, the
[run for commit `aaad2a6`](https://github.com/maurin-ai/fraud-network-investigator/actions/runs/46761061250)
verified **281 passed, 8 skipped** on 2026-12-01 and built both the synthetic HTML report and the self-contained
explorer demo (`explorer-demo --build-only`). Five skips require optional IBM artifacts; three are explicitly
limited to case-insensitive filesystems. CI uses no IBM files and does not run the full benchmark.

## B. Full path with IBM HI-Small

Each heavy step can be wrapped in `scripts/measure.py --label <name> -- <command>` to log its wall time and peak RSS.
The times below come from the original run, or from the 2026-12-01 re-run where marked (†).

```bash
# 0. Get the file (docs/HI_SMALL_SETUP.md) into data/raw/ibm/ and check it
shasum -a 256 data/raw/ibm/HI-Small_Trans.csv
#    expected b19d39f515523373f991b689c07e11e7b0b95c17a2c27a87d91584ae16c5b040

# 1. Streaming profile (per-minute counts used by the split)          † 38 s, 183 MiB
.venv/bin/python -m fni profile data/raw/ibm/HI-Small_Trans.csv --out outputs/ibm-hi-small/profile

# 2. External sort by timestamp + line map                              † 24 s, 187 MiB
.venv/bin/python -m fni sort-file data/raw/ibm/HI-Small_Trans.csv --out-csv data/interim/ibm/hi-small_sorted_trans.csv

# 3. Time-safe feature table, 27 features, chronological 60/20/20 split  † 62 s, 294 MiB
.venv/bin/python -m fni build-features data/interim/ibm/hi-small_sorted_trans.csv \
    --profile outputs/ibm-hi-small/profile --out-csv data/interim/ibm/hi-small_features_v1_1.csv

# 4. Reference + logistic regression (train/validation only)            156 s, 4.3 GiB (original run)
#    Writes results.json, pipeline.joblib, validation_scores.csv and then verification.json: the saved
#    pipeline is reloaded and must reproduce the rows, float32 scores and BOTH frozen decisions (primary
#    and F1) bit for bit; otherwise verification.json is not written and step 6 refuses to run.
.venv/bin/python -m fni train-baseline --table data/interim/ibm/hi-small_features_v1_1.csv \
    --manifest data/interim/ibm/hi-small_features_v1_1.manifest.json \
    --out outputs/ibm-hi-small/baseline_logreg --model-dir models/logreg_v1

# 5. HGB grid (6 configs, one process each) and selection               212 s fitting + 391 s selection
mkdir -p outputs/ibm-hi-small/hgb
cp configs/hgb_hi_small_v1.json outputs/ibm-hi-small/hgb/config.json   # versioned frozen grid (see note)
.venv/bin/python -u scripts/run_hgb_grid.py

# 6. Freeze the candidates (hash every artifact, check verification.json, reproduce validation)  9 s
.venv/bin/python -m fni final-freeze

# 7. Score the TEST partition once (a marker refuses a 2nd run INTO THE SAME --out folder)  262 s, 1.9 GiB
.venv/bin/python -m fni final-score

# 8. Explorer index (refuses incoherent manifests), then the explorer   49 s, 657 MiB; 1.8 GB file
.venv/bin/python -m fni explorer-index
.venv/bin/python -m fni explorer                                       # http://127.0.0.1:8800
```

**Expected data hashes.** These were re-checked on 2026-12-01 in the clean copy (steps 1–3): the outputs
were **byte-identical** to the frozen ones.

| File | SHA-256 |
|---|---|
| `hi-small_sorted_trans.csv` | `d3717620cce35edd233a8ba42f8e76036d8c870f57599772b7aad78d19324d83` |
| `hi-small_sorted_trans.linemap.csv` | `a02da4635a759037a307271bd990e493514303c26534cf67e543d2db66f0fd04` |
| `hi-small_features_v1_1.csv` | `d84d7fb3a1d33e1c6b8ffd538227e3195013ab994001053f1bd5f48d2dcf518a` |

The manifests (`*.sort.json`, `*.manifest.json`) contain creation times, so their own hashes differ between
runs. Later steps bind to the hashes recorded in your run's manifests.

**What was not re-verified.** Steps 4–8 were **not** re-run for this delivery. Re-running training, the freeze
or the test scoring was outside its scope, and the original run's test evaluation must stay one-time. In a
fresh clone, steps 4–7 produce **your own** frozen candidates and **your own** one-time test evaluation. The
seeds (`20261130`) and pinned versions are the same, so matching numbers are expected on the same platform,
but bit-identical models on other platforms or library builds are not guaranteed.

Note on step 5: `configs/hgb_hi_small_v1.json` is a versioned, byte-identical copy of the frozen
`outputs/ibm-hi-small/hgb/config.json`. The frozen file was not moved or changed: the freeze manifest and the HGB
results record its path and hash. For a new run, copy it to that path as shown. `final-freeze` reads it from there
and checks its SHA-256 against the HGB results. It records the table hash `d84d7fb3…`, which matches only if
steps 1–3 reproduce the table byte for byte (they did on 2026-12-01). `final-freeze` also compares the selected
candidates with the frozen expectations (C = 1, HGB `lr0.1_it800` and their thresholds). A run that selects
differently stops there, by design.

**Aggregate summary.** `scripts/make_benchmark_summary.py` rebuilds `reports/benchmark-v1/summary.json` from
the frozen JSON results only. It reads no per-row data, checks that the sources are bound to each other, and
refuses to write a file containing absolute paths or row identifiers.

## What to publish (code release) and what not

This is the split used by the public repository. `.gitignore` enforces the "no" rows.

| Publish? | Path | Size | Why |
|---|---|---:|---|
| Yes | `src/`, `tests/`, `scripts/` | 0.5 MB | Code and tests |
| Yes | `configs/hgb_hi_small_v1.json`, `reports/benchmark-v1/summary.json` | 14 KB | Frozen grid and aggregate evidence; no per-row data, no local paths |
| Yes | `pyproject.toml`, `requirements*.txt`, `.gitignore`, `README.md`, `RELATORIO_*.md` | small | Build and history |
| Yes | `docs/` including `docs/screenshots/` | 0.6 MB | Documentation; screenshots show synthetic IDs only |
| Yes | `data/synthetic/` (2 files) | 36 KB | FNI-made sample; no IBM data |
| Yes | `outputs/demo-synthetic*/`, `outputs/ingest-synthetic/`, `outputs/split-synthetic/` | 14 MB | Example outputs of path A (each HTML embeds Plotly, about 4.7 MB) |
| Optional | the raw frozen JSONs under `outputs/ibm-hi-small/` (`results.json`, `config.json`, `freeze_manifest.json`, `test_results.json`, marker, `explorer_bench.json`) | < 50 KB | Not needed: `reports/benchmark-v1/summary.json` carries their numbers and SHA-256. Still git-ignored |
| No | `data/raw/` (IBM CSV) | 475 MB | Third-party data. Point to Kaggle instead (CDLA-Sharing-1.0) |
| No | `data/interim/` (sorted CSV, line map, features, `explorer.sqlite`) | about 3 GB | Generated from IBM data; reproducible with path B |
| No | `models/` (joblib pipelines, validation scores) | — | Generated models and per-row scores derived from IBM data |
| No | `outputs/ibm-hi-small/final_eval/test_scores/*.npy`, `profile/`, logs, `measurements_*.jsonl`, `source_validation_*.json` | — | Per-row scores and labels; some logs contain local absolute paths |
| No | `.venv/`, `.impeccable/`, caches | — | Local environment and tool state |
