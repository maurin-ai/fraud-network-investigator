"""Run the frozen HGB grid SEQUENTIALLY, one measured process per configuration, then select.

Usage: python scripts/run_hgb_grid.py [--config outputs/ibm-hi-small/hgb/config.json]
Progress lines carry a UTC timestamp and are flushed immediately.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone

PY = ".venv/bin/python"


def log(msg):
    print(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {msg}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="outputs/ibm-hi-small/hgb/config.json")
    ap.add_argument("--grid-dir", default="models/hgb_v1")
    ap.add_argument("--log", default="outputs/ibm-hi-small/measurements_modeling.jsonl")
    ap.add_argument("--out-json", default="outputs/ibm-hi-small/hgb/results.json")
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    configs = [(lr, it) for lr in cfg["grid"]["learning_rate"] for it in cfg["grid"]["max_iter"]]
    for n, (lr, it) in enumerate(configs, 1):
        cid = f"lr{lr:g}_it{it}"
        log(f"config {n}/{len(configs)} {cid}: START")
        rc = subprocess.call([PY, "scripts/measure.py", "--label", f"hgb-fit {cid}", "--log", a.log, "--",
                              PY, "-W", "default", "-m", "fni", "hgb-fit", "--config", a.config,
                              "--learning-rate", str(lr), "--max-iter", str(it), "--out", a.grid_dir])
        log(f"config {n}/{len(configs)} {cid}: END (exit {rc})")
        if rc != 0:
            log("stopping: a configuration failed; the grid is not changed or continued silently")
            return rc
    log("selection: START")
    rc = subprocess.call([PY, "scripts/measure.py", "--label", "hgb-select", "--log", a.log, "--",
                          PY, "-W", "default", "-m", "fni", "hgb-select", "--config", a.config,
                          "--grid-dir", a.grid_dir, "--logreg-dir", "outputs/ibm-hi-small/baseline_logreg",
                          "--logreg-model", "models/logreg_v1/pipeline.joblib", "--out-json", a.out_json,
                          "--measurements", a.log])
    log(f"selection: END (exit {rc})")
    return rc


if __name__ == "__main__":
    sys.exit(main())
