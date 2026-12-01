# Getting only `HI-Small_Trans.csv` (no full 7.6 GB download)

**Status on 2026-12-01: done.** The file was obtained on 2026-11-30 (475,664,283 bytes, SHA-256
`b19d39f515523373f991b689c07e11e7b0b95c17a2c27a87d91584ae16c5b040`) and the full first experiment ran on it.
See [REPRODUCING.md](REPRODUCING.md) for the complete path. The download still requires a Kaggle account.

## Download a single file

Dataset page: <https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml>
(license CDLA-Sharing-1.0. Accept the terms on the page first.)

**Option A: browser.** Sign in, open the dataset page and go to the *Data* tab.
In the file list on the left, click `HI-Small_Trans.csv`. Use the download icon
on that file's preview (not the dataset-level *Download* button, which fetches
the whole archive). Kaggle may deliver it zipped.

**Option B: Kaggle CLI** (one file, using your own API token):

```bash
.venv/bin/pip install kaggle            # not a project dependency; optional
# Kaggle → Settings → API → "Create New Token" → save as ~/.kaggle/kaggle.json, then:
chmod 600 ~/.kaggle/kaggle.json
mkdir -p data/raw/ibm
.venv/bin/kaggle datasets download ealtman2019/ibm-transactions-for-anti-money-laundering-aml \
    -f HI-Small_Trans.csv -p data/raw/ibm
```

Then, in either case:

```bash
mkdir -p data/raw/ibm            # with option A, move the downloaded file here
cd data/raw/ibm && { [ -f HI-Small_Trans.csv.zip ] && unzip HI-Small_Trans.csv.zip || true; } && cd -
shasum -a 256 data/raw/ibm/HI-Small_Trans.csv       # record this hash in the next report
```

`data/raw/` is git-ignored. Never edit the file. The tools only read it, and they
refuse to write any output on top of it.

## One-command validation (after the download)

```bash
scripts/validate_hi_small.sh                       # searches data/raw/ibm/ then ~/Downloads/
scripts/validate_hi_small.sh ~/Downloads/HI-Small_Trans.csv.zip   # or an explicit path
```

The script **copies** the file (or unzips it with `-n`) into `data/raw/ibm/` and
leaves the original download untouched. It records origin, size and SHA-256 in
`outputs/ibm-hi-small/source.json`, then runs the following steps, each one in its
own measured process: ingest of the first 1,000 rows, a streaming profile of the whole
file, the pre-registered `w100k` window, and demo and split on that window. Exit code 3
means the file was not found.

## First runs by hand (do not process the whole file yet)

Runs above 300,000 transfers have **not been validated** for memory (see `BENCHMARK.md`).

```bash
export PYTHONPATH=src
NAME="IBM AML-Data HI-Small_Trans.csv (CDLA-Sharing-1.0)"
# 1. Schema check on a small slice (fails loudly if the header differs)
.venv/bin/python -m fni ingest data/raw/ibm/HI-Small_Trans.csv --out outputs/hi-small-ingest-1k \
    --limit 1000 --dataset-name "$NAME"
# 2. A slice inside the measured range
.venv/bin/python -m fni demo data/raw/ibm/HI-Small_Trans.csv --out outputs/hi-small-demo-300k \
    --limit 300000 --dataset-name "$NAME"
.venv/bin/python -m fni split data/raw/ibm/HI-Small_Trans.csv --out outputs/hi-small-split-300k \
    --limit 300000 --dataset-name "$NAME"
```

**Correction (2026-11-30):** `--limit` takes the first *physical* rows. The real file is **not**
time-ordered (see DATA_SOURCE.md §6), so on the raw file `--limit` is neither a time window
nor a random sample. Use `fni window`, or `--limit` on the sorted file from `fni sort-file`. Check that the split report
has both classes in every partition.

## What to verify on the real file and report back

1. The header matches `src/fni/schema.py` (step 1 passes).
2. `ingestion_report.json`: rejection reasons, `unknown_currency:*` /
   `unknown_payment_format:*` warnings (these lists were assumed, not observed),
   and the duplicate count.
3. Cross-currency rows: confirm that `Amount Received`/`Receiving Currency`
   belong to the payee (the Kaggle field description says "From account").
4. Label share per split partition.
