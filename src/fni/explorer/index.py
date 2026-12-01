"""Build the explorer's on-disk SQLite index from FROZEN artifacts (read-only inputs).

One streaming pass over the sorted transactions, the line map and the feature table (row i of each
describes the same transaction; ``source_line`` equality is checked on every row). Saved scores are
attached by ``source_line``. Nothing is re-scored: test scores and decisions come from the saved
arrays, and validation decisions are re-derived from saved scores with the frozen hex thresholds and
must reproduce the frozen alert counts.

v1.1 safeguards (both run BEFORE anything is created, removed or written):
* ``protect_outputs``: every file the build would touch (index, its ``.json`` sidecar, their temporary
  files and SQLite journals) is checked against every frozen input, every artifact named by the
  freeze manifest, every file of the final-evaluation directory (including ``test_scores/``) and the
  directories that hold frozen model/evaluation artifacts. Aliases, symlinks and hard links are caught
  by ``safety.assert_no_collision``.
* ``check_frozen_bindings``: the feature table, its manifest, the freeze manifest, the test results and
  the run-once marker must all name the same table and each other (hash equality); the four frozen
  thresholds must agree between the freeze manifest and the test results.

Tables
  tx        every transaction (5.08M): time, accounts, amounts/currencies as source text, format, partition
  scored    validation + test rows: display columns + both scores + four frozen decisions
  features  the 27 model inputs of the scored rows (as stored in the feature table)
  labels    simulator label per transaction: read ONLY by explicit reveal (authorizer, see api.py)
  meta      provenance
"""

from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import time
from pathlib import Path

import numpy as np
import pandas as pd

from ..final_eval import MARKER, apply_threshold, sha256_file
from ..modeling import FEATURES, _HashingReader
from ..safety import OutputCollisionError, _same, assert_no_collision

DEFAULT_PATHS = {
    "sorted_csv": "data/interim/ibm/hi-small_sorted_trans.csv",
    "linemap": "data/interim/ibm/hi-small_sorted_trans.linemap.csv",
    "sort_manifest": "data/interim/ibm/hi-small_sorted_trans.sort.json",
    "features": "data/interim/ibm/hi-small_features_v1_1.csv",
    "features_manifest": "data/interim/ibm/hi-small_features_v1_1.manifest.json",
    "freeze_manifest": "outputs/ibm-hi-small/final_eval/freeze_manifest.json",
    "test_results": "outputs/ibm-hi-small/final_eval/test_results.json",
    "test_scores_dir": "outputs/ibm-hi-small/final_eval/test_scores",
    "marker": f"outputs/ibm-hi-small/final_eval/{MARKER}",
}
DATA_KEYS = ("sorted_csv", "linemap", "sort_manifest", "features", "features_manifest")
# (explorer decision key, freeze-manifest model, threshold key, test_results operating point, test array)
DECISION_SPEC = (
    ("lr_primary", "logreg", "primary_hex", "logreg_primary", "decision_logreg_primary"),
    ("lr_f1", "logreg", "f1_secondary_hex", "logreg_f1_secondary", "decision_logreg_f1_secondary"),
    ("hgb_primary", "hgb", "primary_hex", "hgb_primary", "decision_hgb_primary"),
    ("hgb_f1", "hgb", "f1_secondary_hex", "hgb_f1_secondary", "decision_hgb_f1_secondary"),
)
SCORE_ARRAY = {"logreg": ("score_logreg", "float32"), "hgb": ("score_hgb", "float64")}
DECISIONS = ("lr_primary", "lr_f1", "hgb_primary", "hgb_f1")
SCHEMA = f"""
CREATE TABLE tx (source_line INTEGER PRIMARY KEY, minute INTEGER NOT NULL, ts TEXT NOT NULL,
  src TEXT NOT NULL, dst TEXT NOT NULL, amount_paid TEXT, pay_ccy TEXT, amount_received TEXT,
  recv_ccy TEXT, fmt TEXT, partition TEXT NOT NULL);
CREATE TABLE scored (source_line INTEGER PRIMARY KEY, partition TEXT NOT NULL, minute INTEGER, ts TEXT,
  src TEXT, dst TEXT, amount_paid TEXT, pay_ccy TEXT, amount_received TEXT, recv_ccy TEXT, fmt TEXT,
  score_lr REAL NOT NULL, score_hgb REAL NOT NULL, lr_primary INTEGER, lr_f1 INTEGER,
  hgb_primary INTEGER, hgb_f1 INTEGER);
CREATE TABLE features (source_line INTEGER PRIMARY KEY, {", ".join(f'"{f}" TEXT' for f in FEATURES)});
CREATE TABLE labels (source_line INTEGER PRIMARY KEY, label INTEGER NOT NULL);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""
INDEXES = """
CREATE INDEX tx_src_minute ON tx(src, minute, source_line);
CREATE INDEX tx_dst_minute ON tx(dst, minute, source_line);
CREATE INDEX scored_part_hgb ON scored(partition, score_hgb);
CREATE INDEX scored_part_lr ON scored(partition, score_lr);
CREATE INDEX scored_part_minute ON scored(partition, minute, source_line);
CREATE INDEX scored_src ON scored(src);
CREATE INDEX scored_dst ON scored(dst);
"""


class IndexError_(RuntimeError):
    pass


def _check(cond, msg):
    if not cond:
        raise IndexError_(msg)


def _resolve(root, path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else Path(root) / path


def output_files(out_db: str | Path) -> list[Path]:
    """Every path build_index may create, remove or write for ``out_db``."""
    out_db = Path(out_db)
    tmp = out_db.with_name(f".{out_db.name}.tmp")
    side = Path(str(out_db) + ".json")
    side_tmp = side.with_name(f".{side.name}.tmp")
    return [out_db, side, tmp, side_tmp] + [Path(str(tmp) + x) for x in ("-journal", "-wal", "-shm")]


def protected_paths(p: dict, root: str | Path = ".") -> tuple[list[Path], list[Path]]:
    """(files, directories) that the explorer build must never create, remove or write."""
    files = [Path(v) for k, v in p.items() if k != "test_scores_dir"]
    fe_dir = Path(p["freeze_manifest"]).parent
    dirs = [Path(p["test_scores_dir"]), fe_dir]
    for d in dirs:  # every file of the final-evaluation directory, test_scores/ included
        if d.is_dir():
            files += [x for x in d.rglob("*") if x.is_file() or x.is_symlink()]
    fm = json.loads(Path(p["freeze_manifest"]).read_text())
    named = [_resolve(root, fm["table"]["path"])] + [_resolve(root, v) for v in fm["artifact_paths"].values()]
    files += named
    data_dirs = [Path(p[k]).parent for k in DATA_KEYS]
    for a in named:  # directories holding frozen model / evaluation artifacts (not the data directory)
        if not any(_same(a.parent, d) for d in data_dirs):
            dirs.append(a.parent)
    return files, dirs


def protect_outputs(out_db: str | Path, p: dict, root: str | Path = ".") -> list[Path]:
    """Refuse (OutputCollisionError) before any write if an output aliases a frozen file or lies inside
    a frozen directory. Returns the checked output paths."""
    outs = output_files(out_db)
    files, dirs = protected_paths(p, root)
    assert_no_collision(files + dirs, outs)
    for o in outs:
        parent = o.parent.resolve()
        for anc in (parent, *parent.parents):
            for d in dirs:
                if _same(anc, d):
                    raise OutputCollisionError(
                        f"Output {o} lies inside frozen directory {d}. Choose another --out location.")
    return outs


def check_frozen_bindings(p: dict) -> dict:
    """Hash-level coherence of the frozen experiment, checked BEFORE the index is built.

    feature-table manifest  ==  freeze manifest table  ==  test results table  ==  marker table;
    test results and marker point at THIS freeze manifest; marker points at THESE test results;
    feature manifest derives from THIS sorted file and line map; thresholds agree everywhere."""
    sha = {k: sha256_file(p[k]) for k in ("freeze_manifest", "test_results", "marker", "features_manifest")}
    fm = json.loads(Path(p["freeze_manifest"]).read_text())
    tr = json.loads(Path(p["test_results"]).read_text())
    mk = json.loads(Path(p["marker"]).read_text())
    fmn = json.loads(Path(p["features_manifest"]).read_text())
    sm = json.loads(Path(p["sort_manifest"]).read_text())
    table = fm["table"]["sha256"]
    checks = [
        ("feature manifest output == freeze manifest table", fmn["output"]["sha256"], table),
        ("feature manifest file == freeze table.manifest_sha256", sha["features_manifest"], fm["table"]["manifest_sha256"]),
        ("feature manifest file == freeze artifact_sha256.table_manifest", sha["features_manifest"],
         fm["artifact_sha256"]["table_manifest"]),
        ("test results table as read == freeze manifest table", tr["table_sha256_as_read"], table),
        ("test results manifest_sha256 == freeze manifest file", tr["manifest_sha256"], sha["freeze_manifest"]),
        ("marker stage", mk.get("stage"), "completed"),
        ("marker manifest_sha256 == freeze manifest file", mk.get("manifest_sha256"), sha["freeze_manifest"]),
        ("marker results_sha256 == test results file", mk.get("results_sha256"), sha["test_results"]),
        ("marker table == freeze manifest table", mk.get("table_sha_read"), table),
        ("feature manifest sorted_sha256 == sort manifest output", fmn["derived_from"]["sorted_sha256"], sm["output"]["sha256"]),
        ("feature manifest linemap_sha256 == sort manifest linemap", fmn["linemap_sha256"], sm["linemap"]["sha256"]),
        ("test rows == source_line array length", tr["rows"]["test"], tr["arrays"]["source_line"]["len"]),
    ]
    side = Path(str(p["freeze_manifest"]) + ".sha256")
    if side.exists():
        checks.append(("freeze manifest .sha256 sidecar", side.read_text().split()[0], sha["freeze_manifest"]))
    for key, model, tkey, op, _ in DECISION_SPEC:
        o, t = tr["operating_points"][op], fm["thresholds"][model]
        checks += [(f"{key}: threshold test results == freeze", o["threshold_hex"], t[tkey]),
                   (f"{key}: dtype", o["dtype"], t["dtype"]), (f"{key}: operator", o["operator"], t["operator"]),
                   (f"{key}: operator is >=", t["operator"], ">=")]
    bad = [f"{name}: {a!r} != {b!r}" for name, a, b in checks if a != b]
    _check(not bad, "frozen artifacts are not bound to each other:\n  " + "\n  ".join(bad))
    return {"table_sha256": table, "freeze_manifest_sha256": sha["freeze_manifest"],
            "test_results_sha256": sha["test_results"], "marker_sha256": sha["marker"],
            "features_manifest_sha256": sha["features_manifest"], "binding_checks": len(checks)}


def load_frozen_scores(p: dict, root: str | Path = ".") -> tuple[dict, dict]:
    """Return arrays sorted by source_line: lines, partition, score_lr (float32), score_hgb (float64),
    and the four decisions. All inputs are hash-checked against the frozen manifests. Paths inside the
    freeze manifest are resolved against ``root`` (the project directory)."""
    fm = json.loads(Path(p["freeze_manifest"]).read_text())
    tr = json.loads(Path(p["test_results"]).read_text())
    th = fm["thresholds"]
    # --- test: saved arrays, verified against test_results.json
    t = {}
    for name, info in tr["arrays"].items():
        f = Path(p["test_scores_dir"]) / f"{name}.npy"
        _check(sha256_file(f) == info["sha256"], f"test array {name} differs from test_results.json")
        t[name] = np.load(f)
        _check(len(t[name]) == info["len"] == tr["rows"]["test"], f"test array {name} has the wrong length")
    # --- validation: saved scores, verified against the freeze manifest
    paths, sha = {k: _resolve(root, v) for k, v in fm["artifact_paths"].items()}, fm["artifact_sha256"]
    for k in ("logreg.validation_scores", "hgb.validation_scores", "hgb.validation_source_line"):
        _check(sha256_file(paths[k]) == sha[k], f"{k} differs from the freeze manifest")
    lr = pd.read_csv(paths["logreg.validation_scores"], dtype={"source_line": "int64", "score": "float64"})
    v_lines = np.load(paths["hgb.validation_source_line"])
    _check(np.array_equal(lr["source_line"].to_numpy(), v_lines), "validation row order differs between models")
    v_lr = lr["score"].to_numpy().astype(np.float32)  # %.10g round-trips float32 exactly
    v_hg = np.load(paths["hgb.validation_scores"])
    v_score = {"logreg": v_lr, "hgb": v_hg}
    frozen = fm["validation_reproduction"]["alerts"]
    v_dec, t_dec = {}, {}
    for key, model, tkey, op, arr in DECISION_SPEC:
        dtype = th[model]["dtype"]
        v_dec[key] = apply_threshold(v_score[model], th[model][tkey], dtype)
        _check(int(v_dec[key].sum()) == frozen[f"{model}.{tkey}"]["alerts"],
               f"validation {key}: {int(v_dec[key].sum())} alerts != frozen {frozen[f'{model}.{tkey}']['alerts']}")
        # all FOUR saved test decisions must equal the frozen rule applied to the saved test scores
        t_dec[key] = t[arr]
        want = apply_threshold(t[SCORE_ARRAY[model][0]], th[model][tkey], dtype)
        _check(t_dec[key].dtype == np.bool_ and np.array_equal(t_dec[key], want),
               f"saved test decision {arr} does not match the frozen threshold {model}.{tkey}")
        _check(int(t_dec[key].sum()) == tr["operating_points"][op]["alerts"],
               f"saved test decision {arr}: {int(t_dec[key].sum())} alerts != test results "
               f"{tr['operating_points'][op]['alerts']}")
    lines = np.concatenate([v_lines, t["source_line"]])
    out = {"lines": lines,
           "partition": np.array(["validation"] * len(v_lines) + ["test"] * len(t["source_line"]), dtype=object),
           "score_lr": np.concatenate([v_lr, t["score_logreg"]]),
           "score_hgb": np.concatenate([v_hg, t["score_hgb"]]),
           **{k: np.concatenate([v_dec[k], t_dec[k]]) for k in DECISIONS}}
    order = np.argsort(lines, kind="stable")
    out = {k: v[order] for k, v in out.items()}
    _check(len(np.unique(out["lines"])) == len(out["lines"]), "a source_line is scored twice")
    info = {"validation_rows": int(len(v_lines)), "test_rows": int(len(t["source_line"])),
            "validation_alerts": {k: int(v.sum()) for k, v in v_dec.items()},
            "test_alerts": {k: int(v.sum()) for k, v in t_dec.items()},
            "freeze_manifest_sha256": sha256_file(p["freeze_manifest"]),
            "test_results_sha256": sha256_file(p["test_results"])}
    return out, info


def _text(path):
    raw = _HashingReader(path)
    return raw, io.TextIOWrapper(io.BufferedReader(raw, 1 << 20), encoding="utf-8", newline="")


def build_index(out_db: str | Path, paths: dict | None = None, batch: int = 100_000,
                root: str | Path = ".") -> dict:
    """Build the index. Any failed check raises BEFORE the final rename, so an existing valid index
    (and its sidecar) is left untouched; the temporary files are removed."""
    p = {**DEFAULT_PATHS, **(paths or {})}
    out_db = Path(out_db)
    # 1) protection first: nothing is created, removed or written before this passes
    out_db, side, tmp, side_tmp = protect_outputs(out_db, p, root)[:4]
    t0 = time.perf_counter()
    # 2) the frozen experiment must be coherent before any row is read
    bindings = check_frozen_bindings(p)
    scores, score_info = load_frozen_scores(p, root)
    sm = json.loads(Path(p["sort_manifest"]).read_text())
    fmn = json.loads(Path(p["features_manifest"]).read_text())

    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    raw_s, fs = _text(p["sorted_csv"])
    raw_m, fmap = _text(p["linemap"])
    raw_f, ff = _text(p["features"])
    n = scored_n = 0
    try:
        with fs, fmap, ff:
            rs, rm, rf = csv.reader(fs), csv.reader(fmap), csv.reader(ff)
            next(rs), next(rm)
            fh = next(rf)
            ix = {c: i for i, c in enumerate(fh)}
            fcols = [ix[c] for c in FEATURES]
            tx_rows, sc_rows, ft_rows, lb_rows = [], [], [], []
            end = object()
            while True:
                a, m, f = next(rs, end), next(rm, end), next(rf, end)
                if a is end or m is end or f is end:
                    _check(a is end and m is end and f is end, "sorted CSV, line map and feature table differ in length")
                    break
                line = int(m[1])
                _check(int(f[ix["source_line"]]) == line, f"row {n + 2}: feature table and line map disagree")
                ts = f[ix["timestamp"]]
                _check(a[0].strip().replace("/", "-") == ts, f"source line {line}: timestamp mismatch")
                minute, part = int(f[ix["minute_index"]]), f[ix["partition"]]
                src, dst = f"{a[1].strip()}:{a[2].strip()}", f"{a[3].strip()}:{a[4].strip()}"
                row = (line, minute, ts, src, dst, a[7].strip(), a[8].strip(), a[5].strip(), a[6].strip(),
                       a[9].strip(), part)
                tx_rows.append(row)
                lb_rows.append((line, int(f[ix["target_is_laundering"]])))
                k = int(np.searchsorted(scores["lines"], line))
                if k < len(scores["lines"]) and scores["lines"][k] == line:
                    _check(scores["partition"][k] == part, f"source line {line}: partition mismatch")
                    sc_rows.append(row[:1] + (part, minute, ts, src, dst) + row[5:10]
                                   + (float(scores["score_lr"][k]), float(scores["score_hgb"][k]))
                                   + tuple(int(scores[d][k]) for d in DECISIONS))
                    ft_rows.append((line, *[f[i] for i in fcols]))
                    scored_n += 1
                n += 1
                if len(tx_rows) >= batch:
                    _flush(con, tx_rows, sc_rows, ft_rows, lb_rows)
            _flush(con, tx_rows, sc_rows, ft_rows, lb_rows)
            fs.read(), fmap.read(), ff.read()
        _check(scored_n == len(scores["lines"]), f"{scored_n} scored rows matched, expected {len(scores['lines'])}")
        got = {"sorted_csv": raw_s.sha.hexdigest(), "linemap": raw_m.sha.hexdigest(), "features": raw_f.sha.hexdigest()}
        want = {"sorted_csv": sm["output"]["sha256"], "linemap": sm["linemap"]["sha256"], "features": fmn["output"]["sha256"]}
        _check(got == want, f"inputs differ from their manifests: read {got}, expected {want}")
        _check(got["features"] == bindings["table_sha256"],
               f"feature table as read {got['features']} != frozen table {bindings['table_sha256']}")
        t_ins = time.perf_counter() - t0
        con.executescript(INDEXES)
        meta = {"built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rows_tx": n,
                "rows_scored": scored_n, "inputs_sha256_as_read": got, "frozen_bindings": bindings, **score_info}
        con.executemany("INSERT INTO meta VALUES (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
        con.commit()
        con.execute("ANALYZE")
        con.close()
        meta["seconds"] = {"insert": round(t_ins, 1), "total": round(time.perf_counter() - t0, 1)}
        meta["db_bytes"] = tmp.stat().st_size
        meta["db_sha256"] = sha256_file(tmp)
        side_tmp.write_text(json.dumps(meta, indent=2) + "\n")
        # publish: both files are complete before either rename
        os.replace(tmp, out_db)
        os.replace(side_tmp, side)
    except BaseException:
        con.close()
        tmp.unlink(missing_ok=True)
        side_tmp.unlink(missing_ok=True)
        raise
    return meta


def _flush(con, tx_rows, sc_rows, ft_rows, lb_rows):
    con.executemany("INSERT INTO tx VALUES (?,?,?,?,?,?,?,?,?,?,?)", tx_rows)
    if sc_rows:
        con.executemany(f"INSERT INTO scored VALUES ({','.join('?' * 17)})", sc_rows)
        con.executemany(f"INSERT INTO features VALUES ({','.join('?' * (1 + len(FEATURES)))})", ft_rows)
    con.executemany("INSERT INTO labels VALUES (?,?)", lb_rows)
    for lst in (tx_rows, sc_rows, ft_rows, lb_rows):
        lst.clear()
