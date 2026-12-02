"""Command line interface: ``python -m fni <command> ...``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .safety import OutputCollisionError
from .synthetic import DEFAULT_SEED, write_dataset


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m fni", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("generate-synthetic", help="write the deterministic FNI synthetic dataset")
    s.add_argument("--out", default="data/synthetic")
    s.add_argument("--seed", type=int, default=DEFAULT_SEED)

    s = sub.add_parser("ingest", help="validate a transactions CSV and write a report")
    s.add_argument("path")
    s.add_argument("--out", default="outputs/ingest")
    s.add_argument("--limit", type=int)
    s.add_argument("--dataset-name")

    s = sub.add_parser("split", help="illustrative chronological split report (no training)")
    s.add_argument("path")
    s.add_argument("--out", default="outputs/split-synthetic")
    s.add_argument("--fractions", default="0.70,0.15,0.15")
    s.add_argument("--limit", type=int)
    s.add_argument("--dataset-name")

    s = sub.add_parser("profile", help="streaming profile of a large file (no graph, no row storage)")
    s.add_argument("path")
    s.add_argument("--out", required=True)
    s.add_argument("--limit", type=int)

    s = sub.add_parser("window", help="copy a whole-minute time window of a file (rows verbatim)")
    s.add_argument("path")
    s.add_argument("--out-csv", required=True, help="destination CSV (keep it under data/interim/)")
    s.add_argument("--max-rows", type=int, default=100_000)
    s.add_argument("--profile", help="profile.json/per_minute.csv folder from `profile` (else recomputed)")

    s = sub.add_parser("sort-file", help="external (on-disk) sort by timestamp; lines copied verbatim")
    s.add_argument("path")
    s.add_argument("--out-csv", required=True)
    s.add_argument("--chunk-rows", type=int, default=500_000)

    s = sub.add_parser("build-features", help="minute-batched historical feature table (no labels in features)")
    s.add_argument("sorted_csv")
    s.add_argument("--profile", required=True, help="profile folder of the ORIGINAL file (per-minute counts)")
    s.add_argument("--out-csv", required=True)
    s.add_argument("--fractions", default="0.60,0.20,0.20")
    s.add_argument("--primary-end", default="2022-09-11 00:00",
                   help="minutes at/after this go to the separate 'tail' partition ('' to disable)")

    s = sub.add_parser("train-baseline", help="reference + L2 logistic regression on train/validation only")
    s.add_argument("--table", required=True)
    s.add_argument("--manifest", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--model-dir", required=True)
    s.add_argument("--n-boot", type=int, default=1000)
    s.add_argument("--no-secondary", action="store_true")

    s = sub.add_parser("hgb-fit", help="fit ONE frozen HGB configuration (train/validation only)")
    s.add_argument("--config", required=True)
    s.add_argument("--learning-rate", type=float, required=True)
    s.add_argument("--max-iter", type=int, required=True)
    s.add_argument("--out", required=True)

    s = sub.add_parser("hgb-select", help="select HGB config, calibrate threshold, compare, verify")
    s.add_argument("--config", required=True)
    s.add_argument("--grid-dir", required=True)
    s.add_argument("--logreg-dir", required=True)
    s.add_argument("--logreg-model", required=True)
    s.add_argument("--out-json", required=True)
    s.add_argument("--measurements", required=True)
    s.add_argument("--n-boot", type=int, default=1000)

    s = sub.add_parser("final-freeze", help="verify frozen candidates and reproduce validation (hashes whole CSV; keeps only validation rows)")
    s.add_argument("--out", default="outputs/ibm-hi-small/final_eval")

    s = sub.add_parser("final-score", help="score the TEST partition ONCE with the frozen candidates")
    s.add_argument("--manifest", default="outputs/ibm-hi-small/final_eval/freeze_manifest.json")
    s.add_argument("--out", default="outputs/ibm-hi-small/final_eval")
    s.add_argument("--n-boot", type=int, default=1000)

    s = sub.add_parser("explorer-index", help="build the explorer's SQLite index from frozen artifacts")
    s.add_argument("--out", default="data/interim/ibm/explorer.sqlite")

    s = sub.add_parser("explorer", help="run the local investigation explorer (read-only)")
    s.add_argument("--db", default="data/interim/ibm/explorer.sqlite")
    s.add_argument("--port", type=int, default=8800)

    s = sub.add_parser("explorer-demo", help="explorer on FNI synthetic demonstration data (no IBM files, no model)")
    s.add_argument("--out", default="outputs/explorer-demo")
    s.add_argument("--port", type=int, default=8810)
    s.add_argument("--build-only", action="store_true", help="build the demo database and exit (no server)")

    s = sub.add_parser("explorer-static", help="static website preview of the explorer demo (for GitHub Pages)")
    s.add_argument("--out", default="outputs/explorer-static")

    s = sub.add_parser("demo", help="full run: ingest, analyze, graph, HTML")
    s.add_argument("path", nargs="?", default="data/synthetic/fni-synthetic-v1_trans.csv")
    s.add_argument("--out", default="outputs/demo-synthetic")
    s.add_argument("--focus", action="append", default=[], metavar="BANK:ACCOUNT",
                   help="extra account to center a network view on (repeatable)")
    s.add_argument("--hops", type=int, default=None,
                   help="neighborhood radius for every view (default: 2 for label-1 groups, 1 otherwise)")
    s.add_argument("--max-nodes", type=int, default=30, help="node budget per network view")
    s.add_argument("--max-edges", type=int, default=60,
                   help="transfer budget per network view (presentation only; the graph is not changed)")
    s.add_argument("--direction", choices=["both", "out", "in"], default="both")
    s.add_argument("--limit", type=int, help="read only the first N data rows")
    s.add_argument("--dataset-name", help="override the data-source label shown in outputs")

    a = p.parse_args(argv)
    try:
        return _dispatch(a)
    except (OutputCollisionError, ValueError, KeyError, FileNotFoundError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def _dispatch(a) -> int:
    if a.cmd == "generate-synthetic":
        csv_path, truth_path = write_dataset(a.out, seed=a.seed)
        print(f"wrote {csv_path}\nwrote {truth_path}")
    elif a.cmd == "ingest":
        from .pipeline import ingest_only
        print(json.dumps(ingest_only(a.path, a.out, limit=a.limit, dataset_name=a.dataset_name),
                         indent=2))
    elif a.cmd == "split":
        from .split import split_report_cli
        fr = tuple(float(x) for x in a.fractions.split(","))
        print(json.dumps(split_report_cli(a.path, a.out, fr, limit=a.limit,
                                          dataset_name=a.dataset_name), indent=2))
    elif a.cmd == "profile":
        from .pipeline import prepare_out_dir
        from .profile import profile_file, write_profile
        out = Path(a.out)
        prepare_out_dir(Path(a.path), out, ("profile.json", "per_minute.csv"))
        prof = profile_file(a.path, limit=a.limit)
        write_profile(prof, out)
        print(json.dumps({k: prof[k] for k in ("rows_read", "accepted", "rejected", "label_1",
                                               "first_timestamp", "last_timestamp", "order")}, indent=2))
    elif a.cmd == "window":
        from .window_cli import window_command
        print(json.dumps(window_command(a.path, a.out_csv, a.max_rows, a.profile), indent=2))
    elif a.cmd == "sort-file":
        from .modeling_cli import sort_command
        print(json.dumps(sort_command(a.path, a.out_csv, a.chunk_rows), indent=2))
    elif a.cmd == "build-features":
        from .modeling_cli import features_command
        fr = tuple(float(x) for x in a.fractions.split(","))
        print(json.dumps(features_command(a.sorted_csv, a.profile, a.out_csv, fr,
                                          a.primary_end or None), indent=2))
    elif a.cmd == "train-baseline":
        from .baseline import run_baseline
        from .safety import assert_no_collision
        assert_no_collision([a.table, a.manifest], [Path(a.out) / "results.json", Path(a.out) / "verification.json",
                                                    Path(a.model_dir) / "pipeline.joblib",
                                                    Path(a.model_dir) / "validation_scores.csv"])
        r = run_baseline(a.table, a.manifest, a.out, a.model_dir, n_boot=a.n_boot,
                         secondary=not a.no_secondary)
        print(json.dumps({k: r[k] for k in ("reference", "logistic_regression_grid", "selected",
                                            "operating_point_validation", "timings_seconds", "verification")},
                         indent=2, default=str))
    elif a.cmd == "hgb-fit":
        from .hgb import fit_one
        r = fit_one(a.config, a.learning_rate, a.max_iter, a.out)
        print(json.dumps({k: r[k] for k in ("config_id", "validation_average_precision", "n_iter_",
                                            "warnings", "timings_seconds")}, indent=2))
    elif a.cmd == "hgb-select":
        from .hgb import select
        r = select(a.config, a.grid_dir, a.logreg_dir, a.logreg_model, a.out_json, a.measurements, a.n_boot)
        print(json.dumps({k: r[k] for k in ("selected", "operating_point_validation", "verification")},
                         indent=2, default=str))
    elif a.cmd == "final-freeze":
        from .final_eval import default_spec, freeze
        m = freeze(default_spec(), a.out)
        print(json.dumps({"status": m["status"], "checks": len(m["checks"]),
                          "validation_reproduction": m["validation_reproduction"]}, indent=2))
    elif a.cmd == "final-score":
        from .final_eval import score_test
        r = score_test(a.manifest, a.out, a.n_boot)
        print(json.dumps({k: r[k] for k in ("status", "rows", "average_precision", "timings_seconds")}, indent=2))
    elif a.cmd == "explorer-index":
        from .explorer.index import build_index
        # build_index itself refuses, before any write, outputs that alias frozen files or lie in
        # frozen directories (index, sidecar, temporaries, SQLite journals) and incoherent manifests
        m = build_index(a.out)
        print(json.dumps({k: m[k] for k in ("rows_tx", "rows_scored", "seconds", "db_bytes",
                                            "validation_alerts", "test_alerts")}, indent=2))
    elif a.cmd == "explorer":
        from .explorer.server import serve
        serve(a.db, ".", a.port)
    elif a.cmd == "explorer-demo":
        from .explorer.demo import DB_NAME, build_demo
        m = build_demo(a.out)
        db = str(Path(a.out) / DB_NAME)
        print(json.dumps({"database": db, "dataset": m["dataset"]["name"], "transactions": m["dataset"]["accepted"],
                          "guided_cases": m["guided_cases"]}, indent=2))
        if not a.build_only:
            from .explorer.server import serve
            serve(db, ".", a.port, label="explorer DEMO (FNI synthetic data, not IBM data)")
    elif a.cmd == "explorer-static":
        from .explorer.static_preview import export_static
        info = export_static(a.out)
        print(json.dumps({"site": a.out, **info, "preview": f"python -m http.server 8820 --directory {a.out}"}, indent=2))
    elif a.cmd == "demo":
        from .pipeline import run
        m = run(a.path, a.out, focus=a.focus, hops=a.hops, max_nodes=a.max_nodes, max_edges=a.max_edges,
                direction=a.direction, limit=a.limit, dataset_name=a.dataset_name)
        print(json.dumps({k: m[k] for k in ("graph", "timings_seconds", "peak_rss_mib")}, indent=2))
        print(f"open {Path(a.out) / 'network.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
