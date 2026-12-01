"""CLI wrappers for the modeling base: provenance manifests and collision checks."""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .ingest import sha256_of
from .modeling import FEATURES, ID_COLUMNS, TARGET, build_features, external_sort, partition_bounds
from .safety import assert_no_collision


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sort_command(src: str, dest: str, chunk_rows: int) -> dict:
    src_p, dest_p = Path(src), Path(dest)
    linemap = dest_p.with_suffix(".linemap.csv")
    manifest_p = dest_p.with_suffix(".sort.json")
    assert_no_collision([src_p], [dest_p, linemap, manifest_p])
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_csv = dest_p.with_name(f".{dest_p.name}.tmp")
    tmp_map = linemap.with_name(f".{linemap.name}.tmp")
    try:
        stats = external_sort(src_p, tmp_csv, tmp_map, chunk_rows=chunk_rows)
        os.replace(tmp_csv, dest_p)   # publish only after the whole sort succeeded
        os.replace(tmp_map, linemap)
    except BaseException:
        tmp_csv.unlink(missing_ok=True)
        tmp_map.unlink(missing_ok=True)
        raise
    m = {"derived_from": {"path": str(src_p), "sha256": sha256_of(src_p)},
         "output": {"path": str(dest_p), "sha256": sha256_of(dest_p), "bytes": dest_p.stat().st_size},
         "linemap": {"path": str(linemap), "sha256": sha256_of(linemap), "bytes": linemap.stat().st_size,
                     "rows": stats["rows"]},
         "order": "timestamp text, then source line (stable); lines copied verbatim",
         "stats": stats, "created_at": _now(), "tool": f"fni {__version__}"}
    _write_json_atomic(manifest_p, m)
    return m


def _write_json_atomic(path: Path, obj: dict) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=2) + "\n")
    os.replace(tmp, path)


def features_command(sorted_csv: str, profile_dir: str, out_csv: str, fractions, primary_end) -> dict:
    sp, out = Path(sorted_csv), Path(out_csv)
    linemap = sp.with_suffix(".linemap.csv")
    sort_manifest = json.loads(sp.with_suffix(".sort.json").read_text())
    prof = json.loads((Path(profile_dir) / "profile.json").read_text())
    if prof["source_sha256"] != sort_manifest["derived_from"]["sha256"]:
        raise ValueError("profile and sorted file come from different source files (SHA-256 mismatch)")
    manifest_p = out.with_suffix(".manifest.json")
    prof_dir = Path(profile_dir)
    inputs = [sp, linemap, sp.with_suffix(".sort.json"), prof_dir / "profile.json", prof_dir / "per_minute.csv"]
    assert_no_collision(inputs, [out, manifest_p, manifest_p.with_name(f".{manifest_p.name}.tmp")])
    with open(Path(profile_dir) / "per_minute.csv", newline="") as fh:
        r = csv.reader(fh)
        next(r)
        per_minute = [[m, int(n), int(l1)] for m, n, l1 in r]
    bounds = partition_bounds(per_minute, fractions, primary_end)
    out.parent.mkdir(parents=True, exist_ok=True)
    expected = {"sorted_csv_sha256": sort_manifest["output"]["sha256"],
                "linemap_sha256": sort_manifest.get("linemap", {}).get("sha256"),
                "rows": sort_manifest["stats"]["rows"],
                "source_lines_not_in_map": sort_manifest["stats"].get("unplaceable_rows", 0)}
    if expected["linemap_sha256"] is None:
        raise ValueError("sort manifest has no line-map hash; re-run `fni sort-file`")
    stats = build_features(sp, linemap, out, bounds, expected=expected)
    m = {"derived_from": {"original_sha256": prof["source_sha256"], "sorted_csv": str(sp),
                          "sorted_sha256": sort_manifest["output"]["sha256"]},
         "linemap_sha256": stats["inputs_as_read"]["linemap_sha256"],
         "output": {"path": str(out), "sha256": sha256_of(out), "bytes": out.stat().st_size},
         "bounds": bounds, "stats": stats,
         "columns": {"ids": ID_COLUMNS, "features": FEATURES, "target": TARGET},
         "rules": ["features use only rows with timestamp strictly before the row's minute",
                   "rows of the same minute are one batch; no intra-minute order",
                   "labels are written to the target column only and never read by feature code",
                   "no global (whole-file) statistic is used"],
         "created_at": _now(), "tool": f"fni {__version__}"}
    _write_json_atomic(manifest_p, m)
    return m
