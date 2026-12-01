"""Latency and memory of the explorer's query layer (what the HTTP handlers call), read-only.

Run inside scripts/measure.py so peak RSS is that of this process alone:
  python scripts/measure.py --label explorer-bench -- .venv/bin/python scripts/explorer_bench.py

Workload (deterministic, label-free choice of cases):
* 80 alert queries: both partitions × 4 sorts × 5 filter combinations × (page 1, a middle page).
* 60 cases: the 20 top-scored test transactions (HGB), the 20 transactions of the 10 busiest payers in
  the test partition, and 20 evenly spaced test rows; each case with hops=1 (60 edges / 30 nodes)
  and hops=2 at the maximum UI budget (200 edges / 80 nodes), including the Plotly figure.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fni.explorer import api  # noqa: E402
from fni.explorer.graphview import figure  # noqa: E402

DB = "data/interim/ibm/explorer.sqlite"


def timed(fn):
    t = time.perf_counter()
    r = fn()
    return r, 1000 * (time.perf_counter() - t)


def main() -> int:
    con = api.connect(DB)
    lat_alerts = []
    filters = [{}, {"decision": "hgb_primary"}, {"decision": "lr_f1"}, {"pay_ccy": "Euro"},
               {"decision": "hgb_primary", "fmt": "ACH"}]
    for part in ("test", "validation"):
        for sort in api.SORTS:
            for f in filters:
                r, ms = timed(lambda: api.alerts(con, part, sort, page=1, page_size=50, **f))
                lat_alerts.append(ms)
                deep = max(1, r["pages"] // 2)
                _, ms = timed(lambda: api.alerts(con, part, sort, page=deep, page_size=50, **f))
                lat_alerts.append(ms)
    top = [r["source_line"] for r in api.alerts(con, "test", "score_hgb_desc", page_size=20)["rows"]]
    busy = [r[0] for r in con.execute(
        "SELECT src FROM scored WHERE partition='test' GROUP BY src ORDER BY COUNT(*) DESC, src LIMIT 10")]
    busy_lines = [r[0] for a in busy for r in con.execute(
        "SELECT source_line FROM scored WHERE partition='test' AND src=? ORDER BY source_line LIMIT 2", (a,))]
    n = con.execute("SELECT COUNT(*) FROM scored WHERE partition='test'").fetchone()[0]
    spaced = [r[0] for r in con.execute(
        "SELECT source_line FROM scored WHERE partition='test' ORDER BY source_line LIMIT 20 OFFSET 0")][:0]
    step = n // 20
    for i in range(20):
        spaced.append(con.execute("SELECT source_line FROM scored WHERE partition='test' ORDER BY minute, source_line "
                                  "LIMIT 1 OFFSET ?", (i * step,)).fetchone()[0])
    lat_case = {"hops1": [], "hops2_max": []}
    worst = None
    for line in top + busy_lines + spaced:
        for key, kw in (("hops1", dict(hops=1, max_edges=60, max_nodes=30)),
                        ("hops2_max", dict(hops=2, max_edges=200, max_nodes=80))):
            def run():
                c = api.case(DB, line, **kw)
                figure(c["context"]).to_json()
                return c
            c, ms = timed(run)
            lat_case[key].append(ms)
            tot = c["context"]["counts"]["hop1_history_total"]
            if worst is None or tot > worst[1]:
                worst = (line, tot, c["context"]["counts"])

    def stats(v):
        v = sorted(v)
        return {"n": len(v), "p50_ms": round(statistics.median(v), 1),
                "p95_ms": round(v[int(0.95 * (len(v) - 1))], 1), "max_ms": round(v[-1], 1)}
    out = {"alerts": stats(lat_alerts), "case_hops1": stats(lat_case["hops1"]),
           "case_hops2_max_budget": stats(lat_case["hops2_max"]),
           "largest_history_case": {"source_line": worst[0], "hop1_history_total": worst[1], "counts": worst[2]}}
    Path("outputs/ibm-hi-small/explorer_bench.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
