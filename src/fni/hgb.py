"""HistGradientBoosting comparison (ML_PROTOCOL §11.14), train + validation ONLY.

* ``fit_one`` trains ONE configuration read from the frozen ``config.json``. It runs in its
  own process, so peak RSS can be measured per configuration. It writes the pipeline,
  exact validation scores (``.npy``, native dtype, no rounding) and the metrics.
* ``select`` picks the configuration with the highest validation AP (exact tie: smaller
  max_iter, then smaller learning_rate). It calibrates the 0.5 % alert threshold on
  validation, compares with the saved logistic baseline (paired bootstrap of the AP
  difference, NOT overlap of separate intervals), and verifies that reloading the chosen
  pipeline reproduces its scores and alerts.
* Test and tail rows are discarded inside each CSV chunk by ``baseline.load_train_validation``.

Integrity (pre-publication fixes, 2026-12-01):
* Both functions refuse, BEFORE writing, outputs that alias an input (``safety`` guard: relative
  paths, symlinks, hard links, case variants) or a directory that holds an input.
* ``fit_one`` writes into a staging directory and publishes the configuration's artifacts with a
  rename, ``metrics.json`` last; a failure leaves any previous result for that configuration intact.
* ``select`` accepts the grid only if every fit is bound to THIS configuration (SHA-256) and THIS
  table, the recorded and effective pipeline parameters equal the frozen ones, no fit is missing or
  foreign, and reloading the chosen pipeline reproduces the saved row order, scores (bit for bit) and
  decisions at both thresholds. Otherwise it raises ``SelectionError`` and writes nothing; the
  results JSON is published atomically.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder

from .baseline import (ALERT_RATE, CATEGORICAL, SEED, bootstrap_ap, confusion_at,
                       load_train_validation, threshold_at_rate)
from .modeling import FEATURES, TARGET
from .safety import assert_no_collision, assert_no_input_inside, tmp_json, write_json_atomic

ARTIFACTS = ("pipeline.joblib", "validation_scores.npy", "validation_source_line.npy", "metrics.json")


class SelectionError(RuntimeError):
    """The fitted grid does not match the frozen configuration or does not reproduce."""


def _norm(v):
    """Normalise a parameter value the way metrics.json stores it (JSON with default=str)."""
    return json.loads(json.dumps(v, default=str))


def _param_mismatches(params: dict, cfg: dict, lr: float, max_iter: int) -> dict:
    want = {**cfg["fixed_params"], "learning_rate": lr, "max_iter": max_iter}
    return {k: {"expected": _norm(v), "found": _norm(params.get(k, "<missing>"))}
            for k, v in want.items() if _norm(params.get(k, "<missing>")) != _norm(v)}

NUMERIC = [f for f in FEATURES if f not in CATEGORICAL]


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {msg}", flush=True)


def config_id(lr: float, max_iter: int) -> str:
    return f"lr{lr:g}_it{max_iter}"


def load_config(path: str | Path) -> tuple[dict, str]:
    raw = Path(path).read_bytes()
    cfg = json.loads(raw)
    if not cfg.get("frozen_before_any_hgb_fit"):
        raise ValueError("config.json is not marked as frozen before fitting")
    return cfg, hashlib.sha256(raw).hexdigest()


def make_pipeline(cfg: dict, lr: float, max_iter: int) -> Pipeline:
    if lr not in cfg["grid"]["learning_rate"] or max_iter not in cfg["grid"]["max_iter"]:
        raise ValueError(f"({lr}, {max_iter}) is not in the frozen grid; the grid is not extended")
    pre = ColumnTransformer(
        [("categorical", OrdinalEncoder(categories="auto", handle_unknown="use_encoded_value",
                                        unknown_value=np.nan, encoded_missing_value=np.nan,
                                        dtype=np.float64), CATEGORICAL),
         ("numeric", "passthrough", NUMERIC)],
        sparse_threshold=0.0, verbose_feature_names_out=False)
    params = dict(cfg["fixed_params"])
    if params["categorical_features"] != list(range(len(CATEGORICAL))):
        raise ValueError("categorical_features must index the first (categorical) columns")
    clf = HistGradientBoostingClassifier(learning_rate=lr, max_iter=max_iter, **params)
    return Pipeline([("encode", pre), ("hgb", clf)])


def fit_one(cfg_path: str, lr: float, max_iter: int, out_dir: str) -> dict:
    import joblib

    cfg, cfg_sha = load_config(cfg_path)
    cid = config_id(lr, max_iter)
    if lr not in cfg["grid"]["learning_rate"] or max_iter not in cfg["grid"]["max_iter"]:
        raise ValueError(f"({lr}, {max_iter}) is not in the frozen grid; the grid is not extended")
    final = Path(out_dir) / cid
    stage, old = Path(out_dir) / f".{cid}.partial", Path(out_dir) / f".{cid}.old"
    inputs = [cfg_path, cfg["table"]["path"]]
    # nothing is created, removed or written before this passes
    assert_no_collision(inputs, [d / a for d in (final, stage, old) for a in ARTIFACTS] + [final, stage, old])
    assert_no_input_inside(inputs, [final, stage, old])
    log(f"{cid}: loading train/validation (test and tail discarded while reading)")
    t0 = time.perf_counter()
    frames, info = load_train_validation(cfg["table"]["path"], cfg["table"]["sha256"])
    trf, val = frames["train_fit"], frames["validation"]
    t_load = time.perf_counter() - t0
    pipe = make_pipeline(cfg, lr, max_iter)
    log(f"{cid}: FIT START (rows={len(trf)}, positives={int(trf[TARGET].sum())})")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        t1 = time.perf_counter()
        pipe.fit(trf[FEATURES], trf[TARGET].to_numpy())
        fit_s = time.perf_counter() - t1
        log(f"{cid}: FIT END ({fit_s:.1f} s, n_iter_={pipe[-1].n_iter_})")
        t2 = time.perf_counter()
        s = pipe.decision_function(val[FEATURES])
        score_s = time.perf_counter() - t2
    yva = val[TARGET].to_numpy()
    ap = float(average_precision_score(yva, s))
    import shutil
    shutil.rmtree(stage, ignore_errors=True)     # our own leftover from an interrupted run
    stage.mkdir(parents=True)
    np.save(stage / "validation_scores.npy", s)                     # exact, native dtype
    np.save(stage / "validation_source_line.npy", val["source_line"].to_numpy())
    joblib.dump(pipe, stage / "pipeline.joblib")
    enc = pipe.named_steps["encode"].named_transformers_["categorical"]
    res = {
        "config_id": cid, "learning_rate": lr, "max_iter": max_iter,
        "config_sha256": cfg_sha, "params": {k: v for k, v in pipe[-1].get_params().items()},
        "n_iter_": int(pipe[-1].n_iter_), "n_trees_per_iteration_": int(pipe[-1].n_trees_per_iteration_),
        "validation_average_precision": ap, "validation_rows": int(len(yva)),
        "validation_positives": int(yva.sum()),
        "score_dtype": str(s.dtype),
        "categories_from_train_fit": {c: [str(x) for x in cats] for c, cats in zip(CATEGORICAL, enc.categories_)},
        "unknown_categories_in_validation": {
            c: sorted(set(val[c].astype(str)) - set(map(str, cats)))
            for c, cats in zip(CATEGORICAL, enc.categories_)},
        "warnings": [f"{w.category.__name__}: {str(w.message).splitlines()[0]}" for w in caught],
        "timings_seconds": {"load": round(t_load, 1), "fit": round(fit_s, 1), "score_validation": round(score_s, 1)},
        "table_read": {k: info[k] for k in ("table_sha256_as_read", "rows_dropped_while_reading", "rows", "label_1")},
        "versions": {"python": platform.python_version(), "sklearn": sklearn.__version__, "numpy": np.__version__},
        "test_rows_scored": 0,
    }
    write_json_atomic(stage / "metrics.json", res)   # metrics.json last: marks the set complete
    # publish: the previous result (if any) is moved aside only after the new set is complete
    shutil.rmtree(old, ignore_errors=True)
    if final.exists():
        os.replace(final, old)
    os.replace(stage, final)
    shutil.rmtree(old, ignore_errors=True)
    log(f"{cid}: validation AP = {ap:.6f}; written {final}")
    return res


def _measurements(log_path: Path) -> dict:
    meas = {}
    if log_path.exists():
        for line in log_path.read_text().splitlines():
            r = json.loads(line)
            if r["label"].startswith("hgb-fit "):
                meas[r["label"].split(" ", 1)[1]] = {k: r[k] for k in ("wall_s", "peak_rss_mib", "exit_code")}
    return meas


def choose_best(rows: list[dict]) -> dict:
    """Highest validation AP; exact tie -> smaller max_iter, then smaller learning_rate."""
    return sorted(rows, key=lambda r: (-r["validation_average_precision"], r["max_iter"], r["learning_rate"]))[0]


def paired_bootstrap_ap_diff(y, s_a, s_b, n_boot=1000, seed=SEED) -> dict:
    """AP(a) - AP(b) on the SAME stratified resamples (paired)."""
    rng = np.random.default_rng(seed)
    pos, neg = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    d = np.empty(n_boot)
    for b in range(n_boot):
        idx = np.concatenate([rng.choice(pos, len(pos)), rng.choice(neg, len(neg))])
        d[b] = average_precision_score(y[idx], s_a[idx]) - average_precision_score(y[idx], s_b[idx])
    lo, hi = np.percentile(d, [2.5, 97.5])
    return {"n_boot": n_boot, "seed": seed, "method": "paired stratified percentile bootstrap",
            "point": float(average_precision_score(y, s_a) - average_precision_score(y, s_b)),
            "ci95": [float(lo), float(hi)], "share_of_resamples_with_diff_gt_0": float((d > 0).mean())}


def select(cfg_path: str, grid_dir: str, logreg_dir: str, logreg_model: str, out_json: str,
           measurements: str, n_boot: int = 1000) -> dict:
    import joblib

    cfg, cfg_sha = load_config(cfg_path)
    grid_dir = Path(grid_dir)
    expected = {config_id(lr, it): (lr, it) for lr in cfg["grid"]["learning_rate"] for it in cfg["grid"]["max_iter"]}
    # --- protection BEFORE anything else: the results file must not alias any input
    inputs = [cfg_path, cfg["table"]["path"], Path(logreg_dir) / "results.json", logreg_model, measurements]
    inputs += [grid_dir / c / a for c in expected for a in ARTIFACTS]
    assert_no_collision(inputs, [out_json, tmp_json(out_json)])

    # --- the grid must be exactly this configuration's grid, fitted on this table
    problems = []
    stray = sorted(p.name for p in grid_dir.glob("lr*_it*") if p.is_dir() and p.name not in expected)
    if stray:
        problems.append(f"grid directory holds fits that are not in this configuration: {stray}")
    rows = []
    for cid, (lr, it) in expected.items():
        p = grid_dir / cid / "metrics.json"
        missing = [a for a in ARTIFACTS if not (grid_dir / cid / a).exists()]
        if missing:
            problems.append(f"{cid}: missing {missing}: run the whole grid first")
            continue
        r = json.loads(p.read_text())
        if r.get("config_sha256") != cfg_sha:
            problems.append(f"{cid}: fitted with configuration {str(r.get('config_sha256'))[:12]}, "
                            f"not {cfg_sha[:12]} ({cfg_path})")
        if (r.get("config_id"), r.get("learning_rate"), r.get("max_iter")) != (cid, lr, it):
            problems.append(f"{cid}: metrics.json describes {r.get('config_id')} lr={r.get('learning_rate')} "
                            f"max_iter={r.get('max_iter')}")
        if r.get("table_read", {}).get("table_sha256_as_read") != cfg["table"]["sha256"]:
            problems.append(f"{cid}: fitted on table {str(r.get('table_read', {}).get('table_sha256_as_read'))[:12]}, "
                            f"configuration names {cfg['table']['sha256'][:12]}")
        bad = _param_mismatches(r.get("params", {}), cfg, lr, it)
        if bad:
            problems.append(f"{cid}: recorded parameters differ from the configuration: {bad}")
        rows.append(r)
    if problems:
        raise SelectionError("HGB grid rejected, nothing written:\n  " + "\n  ".join(problems))
    for r in rows:  # effective parameters of every saved pipeline
        pipe_r = joblib.load(grid_dir / r["config_id"] / "pipeline.joblib")
        bad = _param_mismatches(pipe_r[-1].get_params(), cfg, r["learning_rate"], r["max_iter"])
        if bad or list(pipe_r.feature_names_in_) != list(FEATURES):
            problems.append(f"{r['config_id']}: saved pipeline parameters differ from the configuration: "
                            f"{bad or 'input feature order'}")
    if problems:
        raise SelectionError("HGB grid rejected, nothing written:\n  " + "\n  ".join(problems))
    meas = _measurements(Path(measurements))
    for r in rows:
        r["measured"] = meas.get(r["config_id"])
    best = choose_best(rows)
    bdir = grid_dir / best["config_id"]
    log(f"selected {best['config_id']} (AP {best['validation_average_precision']:.6f}); verifying reload")

    frames, info = load_train_validation(cfg["table"]["path"], cfg["table"]["sha256"])
    val = frames["validation"]
    yva = val[TARGET].to_numpy()
    saved = np.load(bdir / "validation_scores.npy")
    saved_lines = np.load(bdir / "validation_source_line.npy")
    pipe = joblib.load(bdir / "pipeline.joblib")
    s = pipe.decision_function(val[FEATURES])
    thr = threshold_at_rate(saved, ALERT_RATE)
    same_rows = saved_lines.shape == val["source_line"].shape and bool(
        (saved_lines == val["source_line"].to_numpy()).all())
    same_scores = same_rows and s.dtype == saved.dtype and bool(np.array_equal(s, saved))
    op = {**thr, **confusion_at(saved, yva, thr["threshold"])}
    prec, rec, ts = precision_recall_curve(yva, saved)
    f1 = 2 * prec[:-1] * rec[:-1] / np.maximum(prec[:-1] + rec[:-1], 1e-12)
    i = int(np.argmax(f1))
    f1_point = {"threshold": float(ts[i]), "threshold_hex": float(ts[i]).hex(), "f1": float(f1[i]),
                **confusion_at(saved, yva, float(ts[i]))}
    decisions = {}
    for name, t in (("primary", thr["threshold"]), ("f1_secondary", f1_point["threshold"])):
        rep = confusion_at(s, yva, t) if same_rows else {}
        decisions[name] = {"reproduced": bool(same_rows and np.array_equal(s >= t, saved >= t)
                                              and (rep["TP"], rep["FP"]) == (confusion_at(saved, yva, t)["TP"],
                                                                             confusion_at(saved, yva, t)["FP"])),
                           "alerts_expected": int((saved >= t).sum()),
                           "alerts_reproduced": int((s >= t).sum()) if same_rows else None}
    verification = {
        "row_order_matches": same_rows,
        "scores_bitwise_equal": same_scores,
        "max_abs_diff": float(np.max(np.abs(s - saved))) if same_rows else None,
        "alerts_reproduced": decisions["primary"]["alerts_reproduced"], "alerts_expected": thr["alerts"],
        "decisions": decisions,
        "grid_bound_to_config_sha256": cfg_sha, "grid_bound_to_table_sha256": cfg["table"]["sha256"],
    }
    failed = [k for k, ok in (("row order", same_rows), ("scores (bit for bit)", same_scores),
                              ("primary decisions", decisions["primary"]["reproduced"]),
                              ("F1-secondary decisions", decisions["f1_secondary"]["reproduced"])) if not ok]
    if failed:
        raise SelectionError(f"reloading {best['config_id']} does not reproduce the saved {', '.join(failed)}; "
                             f"nothing written ({verification})")

    # Logistic baseline: saved numbers + exact float32 scores from its saved pipeline
    lr_res = json.loads((Path(logreg_dir) / "results.json").read_text())
    lr_pipe = joblib.load(logreg_model)
    s_lr = lr_pipe.decision_function(val[FEATURES])
    lr_check = int((s_lr >= np.float32(float.fromhex(lr_res["operating_point_validation"]["threshold_hex"]))).sum())
    comparison = {
        "reference_ap": lr_res["reference"]["validation_average_precision"],
        "logistic": {"C": lr_res["selected"]["C"],
                     "ap": lr_res["logistic_regression_grid"][[g["C"] for g in lr_res["logistic_regression_grid"]].index(lr_res["selected"]["C"])]["validation_average_precision"],
                     "operating_point": lr_res["operating_point_validation"],
                     "alerts_recomputed_from_pipeline": lr_check},
        "hgb": {"config": best["config_id"], "ap": best["validation_average_precision"], "operating_point": op},
        "ap_difference_hgb_minus_logistic": paired_bootstrap_ap_diff(yva, saved, s_lr.astype(np.float64), n_boot) if n_boot else None,
        "note": ("Both models and thresholds were chosen on this validation set: numbers are optimistic. "
                 "The paired bootstrap is the comparison; overlap of separate CIs is not used."),
    }
    res = {
        "status": "train + validation only; test and tail never kept, transformed or scored",
        "config_sha256": cfg_sha, "table": info,
        "grid": [{k: r[k] for k in ("config_id", "learning_rate", "max_iter", "n_iter_",
                                    "validation_average_precision", "warnings", "timings_seconds", "measured")}
                 for r in rows],
        "selected": {"config_id": best["config_id"], "learning_rate": best["learning_rate"],
                     "max_iter": best["max_iter"],
                     "rule": "max validation AP; exact tie -> smaller max_iter, then smaller learning_rate"},
        "scores_are": "decision_function (log-odds of a class-weighted model); NOT calibrated probabilities",
        "score_dtype": str(saved.dtype),
        "operating_point_validation": op,
        "secondary_f1_max_point_validation": f1_point,
        "validation_ap_bootstrap": bootstrap_ap(yva, saved, n_boot) if n_boot else None,
        "comparison": comparison,
        "verification": verification,
        "artifacts": {"pipeline": str(bdir / "pipeline.joblib"), "scores": str(bdir / "validation_scores.npy"),
                      "source_lines": str(bdir / "validation_source_line.npy")},
        "versions": {"python": platform.python_version(), "sklearn": sklearn.__version__},
        "test_rows_scored": 0,
    }
    write_json_atomic(out_json, res)
    log(f"selection written to {out_json}")
    return res


if __name__ == "__main__":  # pragma: no cover
    sys.exit("use `python -m fni hgb-fit` / `hgb-select`")
