# Processing time and memory

## Method

`scripts/benchmark.py` (raw results: `docs/benchmark_results.json`):

* Inputs are synthetic files from `fni.synthetic.generate(seed=7, n_background=N, n_accounts=N//5)`,
  so each file has N background transfers plus about 58 fixed pattern and look-alike rows.
* Each size runs the full `fni.pipeline.run` (ingest → analyze → graph → views/HTML)
  in a **fresh Python subprocess**.
* Time is measured per stage with `time.perf_counter()`.
* Memory is the peak RSS of the process from `resource.getrusage(RUSAGE_SELF).ru_maxrss`.
  This includes the interpreter and imports. The baseline after imports was 42–43 MiB.
* Machine: Apple Silicon (arm64), 10 CPU cores, 16 GiB RAM, macOS 26.5, Python 3.14.0.
  The runs used a single core.
* **Each size was run once.** Run-to-run variation was **not measured**, so no
  error margin is given. Treat small differences as unknown, not as signal.
* Measured on code version 0.1.0 (delivery 1). Delivery 1.1 changed the ego-view
  selection (edge budget), and the bounded view stage was not re-measured.

## Measured (2026-11-27)

| Transfers (edges) | Accounts (nodes) | CSV size | Ingest | Analyze | Graph | Views + HTML | Total | Peak RSS |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,058 | 228 | 0.09 MiB | 0.008 s | 0.001 s | 0.002 s | 0.09 s | 0.11 s | 119 MiB |
| 10,058 | 2,028 | 0.83 MiB | 0.06 s | 0.01 s | 0.02 s | 0.10 s | 0.21 s | 135 MiB |
| 100,058 | 20,027 | 8.2 MiB | 0.57 s | 0.22 s | 0.32 s | 0.18 s | 1.37 s | 309 MiB |
| 300,058 | 60,024 | 24.7 MiB | 1.78 s | 0.88 s | 1.21 s | 0.21 s | 4.31 s | 689 MiB |

Observed over these four points: time and RSS grew roughly linearly, about 14 µs and
about 2.2 KB of RSS per transfer between 100k and 300k.

## Extrapolated, NOT measured

Linear extrapolation from the 300k point gives about 1 M transfers → about 2.2 GB and
about 15 s, and about 5 M → about 11 GB. These figures are **not validated**.
Above 300,000 transfers, behaviour (memory, swapping, layout time for dense ego
views) is unknown. IBM `HI-Small` is reported to have about 5 M rows (not
verified locally). Until a run is measured, treat any volume above 300k as unvalidated.

## Caveats

* **30 nodes do not mean few edges.** `max_nodes` bounds accounts, not transfers:
  two accounts can carry hundreds of parallel transfers, and the synthetic files
  are much sparser than real hubs. Delivery 1.1 adds `max_edges` (default 60) for
  the drawing. The views stage was nearly constant here **because the synthetic
  ego networks were small**. On data with heavy hubs, the cost of selecting and laying out a
  view depends on the size of the hub's neighbourhood, which this benchmark did
  not exercise.
* **Columnar reading alone does not remove the memory cost.** Polars or pyarrow
  would shrink the parsed-table part. But the current pipeline also keeps one
  Python `Transaction` object per row, `Decimal` amounts, a set of every row for
  duplicate detection, per-account activity dictionaries and a NetworkX
  multigraph with an attribute dict per edge. Each of these scales with the number
  of transfers. A real reduction needs those structures redesigned too: e.g.
  hashed duplicate keys, integer account ids, a graph built only for the windows or
  ego networks under study, and amounts as scaled integers.

## Recommendation

* Stay at or below **300,000 transfers per run** (the largest measured point) with
  `--limit`.
* Before processing IBM `HI-Small` in full, redesign the in-memory structures listed
  above and **measure again with this script**. Then add the measured sizes to the
  table, instead of relying on extrapolation.

## Real data: IBM HI-Small (measured 2026-11-30)

The streaming and on-disk steps on the real 5.08M-row file (details in MODELING_BASE.md §4):

| Step | Wall time | Peak RSS |
|---|---:|---:|
| `profile` (streaming, whole file) | 39.6 s | 175 MiB |
| `sort-file` | 24.9 s | 187 MiB |
| `build-features` | 61.1 s | 297 MiB |
| `demo` on the 98,395-row window | 1.8 s | 366 MiB |

The in-memory `demo` path is still **not validated above 300k transfers** and is not used for modeling.
