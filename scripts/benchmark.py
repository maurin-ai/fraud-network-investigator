"""Measure processing time and memory at increasing input sizes.

Method
------
* Inputs: synthetic files from ``fni.synthetic.generate`` with
  ``n_background`` = N and ``n_accounts`` = N // 5 (written to a temp dir).
* Each size runs in a FRESH Python subprocess, so the peak-memory figure is
  not polluted by earlier runs.
* Inside the subprocess, each stage is timed with ``time.perf_counter``:
  ingest (parse + validate), analyze (summary), graph (MultiDiGraph build),
  views (ego networks + Plotly layout + HTML, bounded by max_nodes=30).
* Memory: ``resource.getrusage(RUSAGE_SELF).ru_maxrss`` = peak resident set
  size of the whole process (interpreter + imports + data). A baseline after
  imports is also reported, so the data-dependent part is peak - baseline.

Usage: python scripts/benchmark.py 1000 10000 100000 [--out docs/benchmark_results.json]
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

CHILD = r"""
import json, resource, sys, time
from pathlib import Path
from fni.pipeline import peak_rss_mib, run
base = peak_rss_mib()
path, out = sys.argv[1], sys.argv[2]
t0 = time.perf_counter()
m = run(path, out)
total = time.perf_counter() - t0
print(json.dumps({"baseline_rss_mib": round(base, 1), "peak_rss_mib": round(peak_rss_mib(), 1),
                  "total_s": round(total, 3), "timings": m["timings_seconds"],
                  "nodes": m["graph"]["nodes"], "edges": m["graph"]["edges"]}))
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sizes", nargs="+", type=int)
    ap.add_argument("--out", default="docs/benchmark_results.json")
    a = ap.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "src"))
    from fni.synthetic import generate

    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for n in a.sizes:
            text, _ = generate(seed=7, n_background=n, n_accounts=max(n // 5, 60))
            f = Path(tmp) / f"bench_{n}_trans.csv"
            f.write_text(text)
            proc = subprocess.run([sys.executable, "-c", CHILD, str(f), str(Path(tmp) / f"out_{n}")],
                                  capture_output=True, text=True, check=True,
                                  env={"PYTHONPATH": str(root / "src"), "PATH": ""})
            r = json.loads(proc.stdout.strip().splitlines()[-1])
            r.update({"n_background": n, "file_mib": round(f.stat().st_size / 2**20, 2)})
            results.append(r)
            print(json.dumps(r))
    doc = {"method": __doc__.split("Usage:")[0].strip(),
           "environment": {"python": platform.python_version(), "platform": platform.platform(),
                           "machine": platform.machine()},
           "results": results}
    Path(a.out).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
