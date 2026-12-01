#!/usr/bin/env bash
# Validate IBM HI-Small_Trans.csv before any training. Read-only on the original download.
#
# Usage: scripts/validate_hi_small.sh [PATH_TO_HI-Small_Trans.csv or HI-Small_Trans.csv.zip]
# Default search: data/raw/ibm/, then ~/Downloads/ (file or its single-file zip).
#
# Steps: copy (never move) into data/raw/ibm/ and verify SHA-256 -> header + ingest of first
# 1,000 rows -> streaming profile of the whole file -> pre-registered 100k whole-minute window
# -> demo + split on the window. Every step after the copy runs in its own process via
# scripts/measure.py (wall time, peak RSS) and is logged to outputs/ibm-hi-small/measurements.jsonl.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=src
PY=.venv/bin/python
RAW=${FNI_RAW:-data/raw/ibm}                  # overridable only for dry runs/tests
OUT=${FNI_OUT:-outputs/ibm-hi-small}
WIN=${FNI_INTERIM:-data/interim/ibm}/hi-small_w100k_trans.csv
SEARCH_DOWNLOADS=${FNI_SEARCH_DOWNLOADS:-1}
NAME="IBM AML-Data HI-Small_Trans.csv (synthetic, CDLA-Sharing-1.0)"
WNAME="IBM AML-Data HI-Small_Trans.csv, window w100k (synthetic, CDLA-Sharing-1.0)"
SRC="${1:-}"
if [ -z "$SRC" ]; then
  CANDIDATES=("$RAW/HI-Small_Trans.csv")
  [ "$SEARCH_DOWNLOADS" = 1 ] && CANDIDATES+=(~/Downloads/HI-Small_Trans.csv ~/Downloads/HI-Small_Trans.csv.zip)
  for c in "${CANDIDATES[@]}"; do
    [ -f "$c" ] && SRC="$c" && break
  done
fi
if [ -z "$SRC" ] || [ ! -f "$SRC" ]; then
  echo "MISSING: HI-Small_Trans.csv (or HI-Small_Trans.csv.zip) not found in $RAW or ~/Downloads." >&2
  echo "See docs/HI_SMALL_SETUP.md for the single-file download." >&2
  exit 3
fi

mkdir -p "$RAW" "$OUT" "$(dirname "$WIN")"
ORIG_SHA=$(shasum -a 256 "$SRC" | cut -d' ' -f1)
ORIG_BYTES=$(stat -f %z "$SRC" 2>/dev/null || stat -c %s "$SRC")
if [ "$(cd "$(dirname "$SRC")" && pwd)/$(basename "$SRC")" != "$(cd "$RAW" && pwd)/HI-Small_Trans.csv" ]; then
  case "$SRC" in
    *.zip) unzip -n -q "$SRC" HI-Small_Trans.csv -d "$RAW" ;;   # -n: never overwrite
    *)     [ -e "$RAW/HI-Small_Trans.csv" ] || cp -p "$SRC" "$RAW/HI-Small_Trans.csv" ;;
  esac
fi
CSV="$RAW/HI-Small_Trans.csv"
CSV_SHA=$(shasum -a 256 "$CSV" | cut -d' ' -f1)
case "$SRC" in *.zip) ;; *) [ "$CSV_SHA" = "$ORIG_SHA" ] || { echo "copy SHA mismatch" >&2; exit 4; } ;; esac
cat > "$OUT/source.json" <<JSON
{"origin_path": "$SRC", "origin_bytes": $ORIG_BYTES, "origin_sha256": "$ORIG_SHA",
 "working_copy": "$CSV", "working_copy_bytes": $(stat -f %z "$CSV" 2>/dev/null || stat -c %s "$CSV"),
 "working_copy_sha256": "$CSV_SHA", "recorded_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"}
JSON
head -1 "$CSV" > "$OUT/header.txt"

M="$PY scripts/measure.py --log $OUT/measurements.jsonl --label"
$M "ingest first 1000 rows" -- $PY -m fni ingest "$CSV" --out "$OUT/ingest-1k" --limit 1000 --dataset-name "$NAME" > /dev/null
$M "streaming profile, whole file" -- $PY -m fni profile "$CSV" --out "$OUT/profile"
$M "window w100k" -- $PY -m fni window "$CSV" --out-csv "$WIN" --max-rows 100000 --profile "$OUT/profile" > /dev/null
$M "demo on w100k" -- $PY -m fni demo "$WIN" --out "$OUT/demo-w100k" --dataset-name "$WNAME" > /dev/null
$M "split on w100k" -- $PY -m fni split "$WIN" --out "$OUT/split-w100k" --dataset-name "$WNAME" > /dev/null
echo "done: $OUT"
