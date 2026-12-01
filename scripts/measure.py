"""Run one command in a separate process and report wall time and its peak memory.

Usage: python scripts/measure.py --label NAME --log docs/measurements.jsonl -- <command ...>

Method: subprocess.run; wall time from time.perf_counter around it; peak memory from
resource.getrusage(RUSAGE_CHILDREN).ru_maxrss after the child exits (largest peak RSS
of any child waited for by this script, here exactly one). ru_maxrss is bytes on
macOS and KiB on Linux. One run per invocation: no variance is estimated.
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import subprocess
import sys
import time
from datetime import datetime, timezone


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--log", default="docs/measurements.jsonl")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    t0 = time.perf_counter()
    proc = subprocess.run(cmd)
    wall = time.perf_counter() - t0
    r = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    peak = r / 2**20 if sys.platform == "darwin" else r / 1024
    rec = {"label": a.label, "command": cmd, "exit_code": proc.returncode,
           "wall_s": round(wall, 3), "peak_rss_mib": round(peak, 1),
           "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "python": platform.python_version(), "platform": platform.platform()}
    with open(a.log, "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    print(json.dumps(rec), file=sys.stderr)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
