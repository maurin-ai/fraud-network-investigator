"""End-to-end run: ingest -> analyze -> graph -> HTML, with provenance and timings."""

from __future__ import annotations

import json
import platform
import resource
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx

from . import __version__
from .analysis import summarize
from .graph import build_graph, neighborhood
from .ingest import IngestResult, load_transactions, write_rejections_csv
from .safety import assert_no_collision
from .synthetic import DATASET_NAME, DATASET_VERSION
from .visualize import network_figure, render_report


def _json_default(o):
    return str(o)


DEMO_OUTPUTS = ("network.html", "summary.json", "ingestion_report.json", "rejected_rows.csv",
                "run_manifest.json")
INGEST_OUTPUTS = ("ingestion_report.json", "rejected_rows.csv")


def make_provenance(src: Path, result: IngestResult, dataset_name: str | None,
                    limit: int | None) -> dict:
    return {
        "dataset": detect_dataset(src, dataset_name),
        "source_path": str(src),
        "source_sha256": result.source_sha256,
        "source_bytes": result.source_bytes,
        "rows_limit": limit,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": f"fni {__version__}",
    }


def prepare_out_dir(src: Path, out: Path, names: tuple[str, ...]) -> None:
    """Check every planned output against the input BEFORE creating or writing anything."""
    assert_no_collision([src], [out / n for n in names])
    out.mkdir(parents=True, exist_ok=True)


def ingest_only(path: str, out_dir: str, limit: int | None = None,
                dataset_name: str | None = None) -> dict:
    src, out = Path(path), Path(out_dir)
    prepare_out_dir(src, out, INGEST_OUTPUTS)
    result = load_transactions(src, limit=limit)
    report = {"provenance": make_provenance(src, result, dataset_name, limit), **result.report()}
    write_rejections_csv(result, out / "rejected_rows.csv")
    (out / "ingestion_report.json").write_text(json.dumps(report, indent=2, default=_json_default) + "\n")
    return report


def detect_dataset(path: Path, override: str | None) -> str:
    if override:
        return override
    sidecar = path.with_name(path.name.replace("_trans.csv", "_ground_truth.json"))
    if path.name.startswith(DATASET_VERSION) and sidecar.exists():
        return DATASET_NAME
    return ("User-supplied file in the IBM AML-Data transaction layout "
            "(origin not verified by this tool)")


def peak_rss_mib() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # ru_maxrss is bytes on macOS, kilobytes on Linux
    return r / (1024 * 1024) if sys.platform == "darwin" else r / 1024


def choose_focus(summary: dict, g, extra: list[str]) -> list[tuple[str, str, str]]:
    """Pick focus accounts for the network views: (account, reason, kind).

    kind "hub" / "requested" -> shown at 1 hop by default (hubs explode at 2 hops);
    kind "label" -> the best-connected account of each of the 3 largest connected
                    groups of label-1 transfers (shown at 2 hops so short chains/cycles fit).
    Selection uses only the transactions and their dataset labels, never the
    synthetic ground-truth file.
    """
    picks: list[tuple[str, str, str]] = [(a, "requested with --focus", "requested") for a in extra]
    for row in summary["top_accounts_by_unique_counterparties"][:2]:
        picks.append((row["account"], f"{row['unique_counterparties']} counterparties", "hub"))
    for row in summary["top_accounts_by_transaction_count"][:1]:
        picks.append((row["account"], f"{row['total_tx']} transfers", "hub"))
    lab = nx.Graph()
    lab.add_edges_from((u, v) for u, v, d in g.edges(data=True) if d["label"] == 1 and u != v)
    comps = sorted(nx.connected_components(lab), key=lambda c: (-len(c), min(c)))[:3]
    for comp in comps:
        best = sorted(comp, key=lambda n: (-lab.degree(n), n))[0]
        picks.append((best, f"group of {len(comp)} accounts linked by label-1 transfers", "label"))
    seen, out = set(), []
    for a, why, kind in picks:
        if a not in seen:
            seen.add(a)
            out.append((a, why, kind))
    return out


def run(path: str, out_dir: str, focus: list[str] | None = None, hops: int | None = None,
        max_nodes: int = 30, max_edges: int = 60, direction: str = "both", limit: int | None = None,
        dataset_name: str | None = None) -> dict:
    src = Path(path)
    out = Path(out_dir)
    prepare_out_dir(src, out, DEMO_OUTPUTS)
    timings: dict[str, float] = {}

    t0 = time.perf_counter()
    result = load_transactions(src, limit=limit)
    timings["ingest_s"] = time.perf_counter() - t0

    provenance = make_provenance(src, result, dataset_name, limit)
    report = result.report()

    t0 = time.perf_counter()
    summary = summarize(result)
    timings["analyze_s"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    g = build_graph(result.accepted)
    timings["graph_build_s"] = time.perf_counter() - t0

    missing = [a for a in (focus or []) if a not in g]
    if missing:
        raise KeyError(f"--focus account(s) not in graph: {missing}. Use the form BANK:ACCOUNT.")

    t0 = time.perf_counter()
    views, view_meta = [], []
    for acct, why, kind in choose_focus(summary, g, focus or []):
        h = hops if hops is not None else (2 if kind == "label" else 1)
        sub, info = neighborhood(g, acct, hops=h, max_nodes=max_nodes, max_edges=max_edges,
                                 direction=direction)
        views.append((f"{acct} — {why}", network_figure(sub, info, g)))
        view_meta.append({**info, "reason": why})
    rejected_preview = [{"line_no": r.line_no, "reasons": ";".join(r.reasons), "raw_cells_json": json.dumps(r.raw, ensure_ascii=False)}
                        for r in result.rejected[:50]]
    page = render_report(summary, report, provenance, views, rejected_preview)
    (out / "network.html").write_text(page, encoding="utf-8")
    timings["visualize_s"] = time.perf_counter() - t0

    write_rejections_csv(result, out / "rejected_rows.csv")
    (out / "ingestion_report.json").write_text(
        json.dumps({"provenance": provenance, **report}, indent=2, default=_json_default) + "\n")
    (out / "summary.json").write_text(
        json.dumps({"provenance": provenance, **summary}, indent=2, default=_json_default) + "\n")
    manifest = {
        "provenance": provenance,
        "parameters": {"hops": hops if hops is not None else "auto (label-group views 2, others 1)",
                       "max_nodes": max_nodes, "max_edges": max_edges, "direction": direction, "focus": focus or []},
        "graph": {"nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
                  "type": "networkx.MultiDiGraph (one edge per transfer, key = tx_id)"},
        "views": view_meta,
        "timings_seconds": {k: round(v, 4) for k, v in timings.items()},
        "peak_rss_mib": round(peak_rss_mib(), 1),
        "measurement_method": "time.perf_counter per stage; peak RSS via resource.getrusage(RUSAGE_SELF)"
                              ".ru_maxrss (whole process, includes interpreter and imports)",
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "outputs": list(DEMO_OUTPUTS),
    }
    (out / "run_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
