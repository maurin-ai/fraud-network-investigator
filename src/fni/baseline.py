"""Reference and L2 logistic-regression baseline (ML_PROTOCOL §11), on train + validation ONLY.

* The test and tail partitions are dropped while reading, chunk by chunk, so no test
  row is ever converted, transformed or scored. A guard asserts this.
* Burn-in rows (train, before ``burn_in_end``) are excluded from fitting.
* All preprocessing is fit on train-fit rows only:
  - currencies and payment format: one-hot, ``handle_unknown="ignore"`` (an unseen
    category becomes an all-zero vector);
  - counts and "minutes since" columns: ``log1p`` (stateless), then median imputation
    plus a missing indicator, then standardization;
  - other numeric columns: median imputation plus a missing indicator, then standardization.
* Model scores are ``decision_function`` values (log-odds of a class-weighted model).
  They are ranking scores, NOT calibrated probabilities.
* Operating point: alert iff ``score >= threshold``. The threshold is the k-th highest
  validation score with k = ceil(0.005 * n_validation). Every row tied at the threshold is
  alerted, so the realized rate can exceed 0.5 %; the realized rate and the tie count are
  reported. The threshold is stored as an exact float and reapplied later without
  recomputing any quantile.
* Verification (``verify_baseline``): after the artifacts are written, the persisted pipeline is
  reloaded and re-scores validation. Rows, float32 scores (bitwise), file hashes and the decisions
  at BOTH thresholds (primary and F1 secondary) must match. Only then is ``verification.json``
  published, atomically. On any divergence it is not written, and ``final-freeze`` refuses to run
  without it.
"""

from __future__ import annotations

import io
import json
import math
import platform
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from .modeling import FEATURES, TARGET, _HashingReader

SEED = 20261130
CATEGORICAL = ["payment_currency", "receiving_currency", "payment_format"]
LOG1P = ["src_out_tx", "src_in_tx", "src_out_cp", "src_in_cp", "src_min_since_last_out",
         "src_min_since_first_seen", "dst_out_tx", "dst_in_tx", "dst_out_cp", "dst_in_cp",
         "dst_min_since_last_in", "dst_min_since_first_seen", "pair_prev_tx", "reverse_pair_prev_tx"]
OTHER_NUMERIC = [f for f in FEATURES if f not in CATEGORICAL and f not in LOG1P]
ALLOWED_PARTITIONS = ("train", "validation")
C_GRID = (0.01, 0.1, 1.0)
ALERT_RATE = 0.005

assert sorted(CATEGORICAL + LOG1P + OTHER_NUMERIC) == sorted(FEATURES)


INPUT_DTYPES = {**{c: "float32" for c in LOG1P + OTHER_NUMERIC}, **{c: "string" for c in CATEGORICAL},
                "source_line": "int64", "timestamp": "string", "partition": "string", TARGET: "int8"}


def read_partitions(table: str | Path, keep: tuple[str, ...], chunksize: int = 500_000):
    """Read only the rows whose partition is in ``keep``; others are dropped inside each chunk.

    Returns (DataFrame, sha256 of the bytes actually read, bytes read, dropped counts).
    The caller MUST compare the hash with the expected one before using the rows.
    """
    raw = _HashingReader(table)
    text = io.TextIOWrapper(io.BufferedReader(raw, 1 << 20), encoding="utf-8", newline="")
    usecols = ["source_line", "timestamp", "partition", *FEATURES, TARGET]
    parts, dropped = [], {}
    with text:
        for chunk in pd.read_csv(text, usecols=usecols, dtype=INPUT_DTYPES, chunksize=chunksize):
            k = chunk["partition"].isin(keep)
            for p, n in chunk.loc[~k, "partition"].value_counts().items():
                dropped[p] = dropped.get(p, 0) + int(n)
            parts.append(chunk.loc[k])
        text.read()  # drain so the hash covers the whole file
    df = pd.concat(parts, ignore_index=True)
    assert set(df["partition"].unique()) <= set(keep), "unexpected partition kept"
    return df, raw.sha.hexdigest(), raw.bytes, dropped


def load_train_validation(table: str | Path, expected_sha256: str | None,
                          burn_in_end: str = "2022-09-02 00:00", chunksize: int = 500_000):
    """Read only train and validation rows. Returns (frames dict, read_info).

    The file is read through a hashing reader, so the SHA-256 is that of the bytes actually parsed.
    """
    df, sha, nbytes, dropped = read_partitions(table, ALLOWED_PARTITIONS, chunksize)
    if expected_sha256 and sha != expected_sha256:
        raise ValueError(f"feature table SHA-256 {sha} != manifest {expected_sha256}")
    return _split_frames(df, sha, nbytes, dropped, burn_in_end)


def _split_frames(df, sha, nbytes, dropped, burn_in_end):
    assert set(df["partition"].unique()) <= set(ALLOWED_PARTITIONS), "test/tail rows leaked into memory"
    is_train = df["partition"] == "train"
    burn = is_train & (df["timestamp"] < burn_in_end)
    frames = {"train_fit": df.loc[is_train & ~burn], "burn_in": df.loc[burn],
              "validation": df.loc[df["partition"] == "validation"]}
    info = {"table_sha256_as_read": sha, "bytes_read": nbytes,
            "rows_dropped_while_reading": dropped, "burn_in_end": burn_in_end,
            "rows": {k: int(len(v)) for k, v in frames.items()},
            "label_1": {k: int(v[TARGET].sum()) for k, v in frames.items()}}
    return frames, info


def make_preprocessor(features: list[str] = FEATURES) -> ColumnTransformer:
    cat = [c for c in CATEGORICAL if c in features]
    logc = [c for c in LOG1P if c in features]
    num = [c for c in OTHER_NUMERIC if c in features]
    return ColumnTransformer([
        ("onehot", OneHotEncoder(handle_unknown="ignore", dtype=np.float32), cat),
        ("log1p", Pipeline([("log1p", FunctionTransformer(np.log1p, feature_names_out="one-to-one")),
                            ("impute", SimpleImputer(strategy="median", add_indicator=True)),
                            ("scale", StandardScaler())]), logc),
        ("numeric", Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)),
                              ("scale", StandardScaler())]), num),
    ], sparse_threshold=0.0)


def threshold_at_rate(scores: np.ndarray, rate: float) -> dict:
    """Rule: alert iff score >= t, with t the k-th highest score, k = ceil(rate * n)."""
    n = len(scores)
    k = max(1, math.ceil(rate * n))
    t = float(np.partition(scores, n - k)[n - k])
    alerts = int((scores >= t).sum())
    return {"rule": "alert iff score >= threshold; threshold = k-th highest validation score, "
                    "k = ceil(target_rate * n); all ties at the threshold are alerted",
            "operator": ">=", "target_rate": rate, "k": k, "threshold": t, "threshold_hex": t.hex(),
            "alerts": alerts, "realized_rate": alerts / n,
            "tied_at_threshold": int((scores == t).sum()), "extra_alerts_from_ties": alerts - k}


def confusion_at(scores: np.ndarray, y: np.ndarray, t: float) -> dict:
    pred = scores >= t
    tp = int((pred & (y == 1)).sum())
    fp = int((pred & (y == 0)).sum())
    fn = int((~pred & (y == 1)).sum())
    tn = int((~pred & (y == 0)).sum())
    n = len(y)
    return {"TP": tp, "FP": fp, "TN": tn, "FN": fn,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "alert_rate": (tp + fp) / n, "fp_per_1000": 1000 * fp / n}


def bootstrap_ap(y: np.ndarray, s: np.ndarray, n_boot: int = 1000, seed: int = SEED) -> dict:
    """Stratified bootstrap: positives and negatives resampled separately (approximate CI)."""
    rng = np.random.default_rng(seed)
    pos, neg = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    vals = np.empty(n_boot)
    for b in range(n_boot):
        idx = np.concatenate([rng.choice(pos, len(pos)), rng.choice(neg, len(neg))])
        vals[b] = average_precision_score(y[idx], s[idx])
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return {"n_boot": n_boot, "seed": seed, "ci95": [float(lo), float(hi)], "method": "stratified percentile"}


def _fit_logreg(Xtr, ytr, C):
    clf = LogisticRegression(C=C, class_weight="balanced", solver="lbfgs", max_iter=1000,
                             random_state=SEED)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        t0 = time.perf_counter()
        clf.fit(Xtr, ytr)
        secs = time.perf_counter() - t0
    conv = [str(w.message).splitlines()[0] for w in caught if issubclass(w.category, ConvergenceWarning)]
    return clf, {"C": C, "fit_seconds": round(secs, 2), "n_iter": int(np.max(clf.n_iter_)),
                 "max_iter": clf.max_iter, "converged": not conv, "convergence_warnings": conv}


def run_baseline(table: str, manifest: str, out_dir: str, model_dir: str,
                 n_boot: int = 1000, secondary: bool = True) -> dict:
    import joblib
    from threadpoolctl import threadpool_info

    from .safety import assert_no_collision, tmp_json

    out_p, mdir_p = Path(out_dir), Path(model_dir)
    planned = [out_p / "results.json", out_p / "verification.json", mdir_p / "pipeline.joblib",
               mdir_p / "validation_scores.csv"]
    # before anything is read, created or removed: no output may alias the table or its manifest
    assert_no_collision([table, manifest], planned + [tmp_json(p) for p in planned])
    t_start = time.perf_counter()
    man = json.loads(Path(manifest).read_text())
    frames, read_info = load_train_validation(table, man["output"]["sha256"])
    t_loaded = time.perf_counter()
    trf, val = frames["train_fit"], frames["validation"]
    ytr, yva = trf[TARGET].to_numpy(), val[TARGET].to_numpy()

    pre = make_preprocessor()
    Xtr = pre.fit_transform(trf[FEATURES])
    Xva = pre.transform(val[FEATURES])
    t_pre = time.perf_counter()

    ref = DummyClassifier(strategy="prior").fit(np.zeros((len(ytr), 1)), ytr)
    ref_scores = ref.predict_proba(np.zeros((len(yva), 1)))[:, 1]
    results = {"reference_constant": {
        "strategy": "prior (train-fit positive rate, constant score)",
        "constant_score": float(ref_scores[0]),
        "validation_average_precision": float(average_precision_score(yva, ref_scores)),
        "validation_positive_rate": float(yva.mean())}}

    fits, models = [], {}
    for C in C_GRID:
        clf, meta = _fit_logreg(Xtr, ytr, C)
        s = clf.decision_function(Xva)
        meta["validation_average_precision"] = float(average_precision_score(yva, s))
        fits.append(meta)
        models[C] = (clf, s)
    # Selection: highest validation AP; ties -> smaller C (stronger regularization)
    best = sorted(fits, key=lambda m: (-m["validation_average_precision"], m["C"]))[0]
    clf, s_val = models[best["C"]]
    thr = threshold_at_rate(s_val, ALERT_RATE)
    op = confusion_at(s_val, yva, thr["threshold"])
    prec, rec, ts = precision_recall_curve(yva, s_val)
    f1 = 2 * prec[:-1] * rec[:-1] / np.maximum(prec[:-1] + rec[:-1], 1e-12)
    i = int(np.argmax(f1))
    f1_point = {"threshold": float(ts[i]), "threshold_hex": float(ts[i]).hex(), "f1": float(f1[i]),
                **confusion_at(s_val, yva, float(ts[i]))}
    boot = bootstrap_ap(yva, s_val, n_boot) if n_boot else None
    t_models = time.perf_counter()

    del Xtr  # free the train matrix before the secondary fits (memory budget)
    import gc
    gc.collect()
    secondary_res = {}
    if secondary:
        # 11.4: same C, fit on ALL train rows (burn-in included); preprocessing refit on that set
        allt = pd.concat([frames["burn_in"], trf])
        p2 = make_preprocessor()
        c2, m2 = _fit_logreg(p2.fit_transform(allt[FEATURES]), allt[TARGET].to_numpy(), best["C"])
        m2["validation_average_precision"] = float(
            average_precision_score(yva, c2.decision_function(p2.transform(val[FEATURES]))))
        secondary_res["fit_on_all_train_rows_including_burn_in"] = m2
        # 11.5: ablation without hour and day_of_week
        feats = [f for f in FEATURES if f not in ("hour", "day_of_week")]
        p3 = make_preprocessor(feats)
        c3, m3 = _fit_logreg(p3.fit_transform(trf[feats]), ytr, best["C"])
        m3["validation_average_precision"] = float(
            average_precision_score(yva, c3.decision_function(p3.transform(val[feats]))))
        secondary_res["ablation_without_hour_and_day_of_week"] = m3
    t_end = time.perf_counter()

    pipe = Pipeline([("preprocess", pre), ("logreg", clf)])
    mdir = Path(model_dir)
    mdir.mkdir(parents=True, exist_ok=True)
    # artifacts are about to change: a verification of a previous run must not survive
    (Path(out_dir) / "verification.json").unlink(missing_ok=True)
    joblib.dump(pipe, mdir / "pipeline.joblib")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"source_line": val["source_line"].to_numpy(), "score": s_val}).to_csv(
        mdir / "validation_scores.csv", index=False, float_format="%.10g")

    feature_names = list(pre.get_feature_names_out())
    report = {
        "status": ("train + validation only. Test and tail rows are parsed by the CSV reader and "
                   "discarded within the same chunk: never kept, transformed or scored."),
        "table": {"path": str(table), "manifest": str(manifest), **read_info},
        "protocol": "ML_PROTOCOL.md §11 (exploratory revision)",
        "seed": SEED,
        "versions": {"python": platform.python_version(), "sklearn": sklearn.__version__,
                     "numpy": np.__version__, "pandas": pd.__version__,
                     "blas": [{k: d.get(k) for k in ("internal_api", "num_threads", "version")}
                              for d in threadpool_info()]},
        "preprocessing": {"categorical_onehot": CATEGORICAL, "log1p_then_impute_scale": LOG1P,
                          "impute_scale": OTHER_NUMERIC, "unknown_category": "ignore (all-zero one-hot)",
                          "fit_on": "train_fit only", "n_model_inputs": len(feature_names),
                          "model_inputs": feature_names},
        "model_params": {k: v for k, v in clf.get_params().items()},
        "reference": results["reference_constant"],
        "logistic_regression_grid": fits,
        "selected": {"C": best["C"], "rule": "max validation AP; ties -> smaller C"},
        "scores_are": "decision_function (log-odds of a class-balanced model); NOT calibrated probabilities",
        "score_dtype": str(s_val.dtype),
        "threshold_comparison": f"cast the threshold to {s_val.dtype} and compare scores >= threshold",
        "operating_point_validation": {**thr, **op},
        "secondary_f1_max_point_validation": f1_point,
        "validation_ap_bootstrap": boot,
        "secondary_analyses": secondary_res,
        "timings_seconds": {"load": round(t_loaded - t_start, 1), "preprocess": round(t_pre - t_loaded, 1),
                            "reference_grid_threshold_bootstrap": round(t_models - t_pre, 1),
                            "secondary": round(t_end - t_models, 1), "total": round(t_end - t_start, 1)},
        "artifacts": {"pipeline": str(mdir / "pipeline.joblib"),
                      "validation_scores": str(mdir / "validation_scores.csv")},
        "test_rows_kept_in_memory": 0,
        "test_rows_scored": 0,
    }
    from .safety import write_json_atomic
    write_json_atomic(out / "results.json", report)
    report["verification"] = verify_baseline(out, mdir, val)
    return report


class VerificationError(RuntimeError):
    pass


def verify_baseline(out_dir: str | Path, model_dir: str | Path, val: pd.DataFrame) -> dict:
    """Reload the persisted pipeline and check it against the saved results, BEFORE publishing
    ``verification.json``. ``val`` is the validation frame read (hash-checked) from the table.

    Checks: reloaded pipeline re-scores validation in float32, bitwise equal to the saved CSV scores
    (``%.10g`` round-trips float32 exactly); saved row order == validation row order; the primary and
    F1-secondary thresholds from results.json are exact float32 values, and the decisions (alert
    counts and TP/FP) reproduced from the reloaded pipeline equal the recorded ones. Any divergence
    raises VerificationError and nothing is written."""
    import joblib

    from .final_eval import _threshold, _write_json_atomic, sha256_file

    out, mdir = Path(out_dir), Path(model_dir)
    dest = out / "verification.json"
    dest.unlink(missing_ok=True)
    res = json.loads((out / "results.json").read_text())
    files = {"pipeline": mdir / "pipeline.joblib", "validation_scores": mdir / "validation_scores.csv",
             "results": out / "results.json"}
    sha = {k: sha256_file(p) for k, p in files.items()}
    pipe = joblib.load(files["pipeline"])
    s = pipe.decision_function(val[FEATURES])
    saved = pd.read_csv(files["validation_scores"], dtype={"source_line": "int64", "score": "float64"})
    saved_s = saved["score"].to_numpy().astype(np.float32)
    y = val[TARGET].to_numpy()
    problems = []

    def need(cond, msg):
        if not cond:
            problems.append(msg)

    need(s.dtype == np.float32, f"reloaded scores are {s.dtype}, expected float32")
    need(res["score_dtype"] == "float32", f"results.json score_dtype {res['score_dtype']}")
    need(len(saved) == len(val), f"{len(saved)} saved rows != {len(val)} validation rows")
    rows_ok = len(saved) == len(val) and np.array_equal(saved["source_line"].to_numpy(), val["source_line"].to_numpy())
    need(rows_ok, "saved validation rows are not the validation rows in table order")
    bitwise = rows_ok and np.array_equal(s, saved_s)
    need(bitwise, "reloaded pipeline scores differ from the saved validation scores")
    need(int(res["table"]["rows"]["validation"]) == len(val), "results.json validation row count differs")
    thresholds = {}
    for name, point in (("primary", res["operating_point_validation"]),
                        ("f1_secondary", res["secondary_f1_max_point_validation"])):
        hx = point["threshold_hex"]
        try:
            t = _threshold(hx, "float32")
        except Exception as e:  # not exactly representable in the score dtype
            problems.append(f"{name} threshold {hx}: {e}")
            continue
        dec = s >= t
        got = confusion_at(s, y, t)
        same_as_saved = rows_ok and np.array_equal(dec, saved_s >= t)
        need(same_as_saved, f"{name}: decisions from the reloaded pipeline differ from the saved scores")
        recorded_alerts = point.get("alerts", point["TP"] + point["FP"])  # the F1 point records TP/FP only
        need(int(dec.sum()) == recorded_alerts, f"{name}: alerts reproduced {int(dec.sum())} != recorded {recorded_alerts}")
        for k in ("TP", "FP"):
            need(got[k] == point[k], f"{name}: {k} reproduced {got[k]} != recorded {point[k]}")
        thresholds[name] = {"threshold_hex": hx, "dtype": "float32", "operator": ">=",
                            "alerts_recorded": recorded_alerts, "alerts_reproduced": int(dec.sum()),
                            "TP_reproduced": got["TP"], "FP_reproduced": got["FP"]}
    if problems:
        raise VerificationError("baseline verification failed, verification.json NOT written:\n  "
                                + "\n  ".join(problems))
    ver = {
        "status": "VERIFIED: reloaded pipeline reproduces the saved validation scores and both frozen decisions",
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "what": "reload pipeline.joblib, re-score validation, compare rows, scores and decisions at both thresholds",
        "pipeline_sha256": sha["pipeline"], "validation_scores_sha256": sha["validation_scores"],
        "results_sha256": sha["results"], "score_dtype": "float32", "rows": int(len(val)),
        "row_order_matches_saved": True, "scores_bitwise_equal_after_reload": True,
        "max_abs_diff_vs_saved_csv": float(np.max(np.abs(s.astype(np.float64) - saved["score"].to_numpy()))) if len(s) else 0.0,
        "max_abs_diff_note": "against the CSV text parsed as float64; only from %.10g formatting",
        "thresholds": thresholds, "test_rows_scored": 0,
    }
    _write_json_atomic(dest, ver)
    return ver
