"""Final evaluation of the frozen candidates on the TEST partition: run once, no fitting.

Two steps:

``freeze``  (reads the whole CSV to hash it; retains ONLY validation rows; test rows are
            parsed and discarded inside each chunk, never kept, transformed or scored)
    Hashes every artifact, checks the metadata for consistency (table hash, selected
    configuration, thresholds, feature order, model parameters), re-scores VALIDATION with both
    saved pipelines and requires exact reproduction of the saved scores, row order and alert
    counts at every frozen threshold. Only if all checks pass, writes ``freeze_manifest.json``.

``score_test``  (once)
    Re-hashes every artifact against the manifest. Creates an exclusive marker
    ``TEST_SCORING.marker.json`` (O_EXCL) in the OUTPUT folder, so a second run into the same
    folder is refused, including after a partial run. Scope: the marker protects one output folder.
    It does not stop a deliberate repetition with another ``--out`` folder or after the folder is
    deleted; keeping the test one-time beyond that is a matter of protocol, not of this code. Then reads only the test rows (tail dropped inside each chunk), checks the
    SHA-256 of the bytes actually read BEFORE scoring, scores with ``decision_function`` only,
    applies the frozen thresholds (``>=``, LR in float32, HGB in float64), and saves exact
    binary arrays with hashes. Results are published atomically. On failure, the marker
    records the stage reached and the error.

Both steps refuse, before creating anything, outputs that alias an input (``safety`` guard).
``freeze`` also binds the HGB metrics, configuration, table and saved pipeline to each other and
compares every fixed parameter of the frozen configuration with the pipeline's effective parameters.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from .baseline import INPUT_DTYPES, SEED, confusion_at, read_partitions
from .modeling import FEATURES, TARGET
from .safety import OutputCollisionError, assert_no_collision, assert_no_input_inside, tmp_json

MARKER = "TEST_SCORING.marker.json"
# every array final-score writes (staging folder first, then renamed to test_scores/)
TEST_ARRAYS = ("source_line", "label", "score_logreg", "score_hgb", "decision_logreg_primary",
               "decision_logreg_f1_secondary", "decision_hgb_primary", "decision_hgb_f1_secondary")
OPERATOR = ">="


class FreezeError(RuntimeError):
    """An artifact or check is inconsistent: the test must not be scored."""


class RepeatError(RuntimeError):
    """The test evaluation was already started (completed or partial)."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(msg: str) -> None:
    print(f"[{now()}] {msg}", flush=True)


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _write_json_atomic(path: Path, obj) -> None:
    from .safety import write_json_atomic
    write_json_atomic(path, obj)


def _write_text_atomic(path: Path, text: str) -> None:
    from .safety import write_text_atomic
    write_text_atomic(path, text)


def _save_new_npy(path: Path, arr) -> None:
    """np.save into a file that must not exist yet (O_EXCL): never writes through an existing name."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "wb") as fh:
        np.save(fh, arr)


def _threshold(hex_value: str, dtype: str):
    v = float.fromhex(hex_value)
    t = np.dtype(dtype).type(v)
    if float(t) != v:
        raise FreezeError(f"threshold {hex_value} is not exactly representable in {dtype}")
    return t


def apply_threshold(scores: np.ndarray, hex_value: str, dtype: str) -> np.ndarray:
    """Frozen rule: alert iff score >= t, compared in ``dtype`` (no quantile recomputed)."""
    if scores.dtype != np.dtype(dtype):
        raise FreezeError(f"scores are {scores.dtype}, threshold is frozen for {dtype}")
    return scores >= _threshold(hex_value, dtype)


# ----------------------------------------------------------------- spec & freeze

def default_spec(root: str | Path = ".") -> dict:
    r = Path(root)
    return {
        "table": str(r / "data/interim/ibm/hi-small_features_v1_1.csv"),
        "table_manifest": str(r / "data/interim/ibm/hi-small_features_v1_1.manifest.json"),
        "logreg": {"pipeline": str(r / "models/logreg_v1/pipeline.joblib"),
                   "results": str(r / "outputs/ibm-hi-small/baseline_logreg/results.json"),
                   "verification": str(r / "outputs/ibm-hi-small/baseline_logreg/verification.json"),
                   "validation_scores": str(r / "models/logreg_v1/validation_scores.csv"),
                   "expected": {"C": 1.0, "primary_hex": "0x1.0d61300000000p+2", "score_dtype": "float32"}},
        "hgb": {"pipeline": str(r / "models/hgb_v1/lr0.1_it800/pipeline.joblib"),
                "results": str(r / "outputs/ibm-hi-small/hgb/results.json"),
                "config": str(r / "outputs/ibm-hi-small/hgb/config.json"),
                "metrics": str(r / "models/hgb_v1/lr0.1_it800/metrics.json"),
                "validation_scores": str(r / "models/hgb_v1/lr0.1_it800/validation_scores.npy"),
                "validation_source_line": str(r / "models/hgb_v1/lr0.1_it800/validation_source_line.npy"),
                "expected": {"learning_rate": 0.1, "max_iter": 800, "config_id": "lr0.1_it800",
                             "primary_hex": "-0x1.8c7571179d51ap+1", "score_dtype": "float64"}},
    }


def _files(spec: dict) -> dict:
    out = {"table_manifest": spec["table_manifest"]}
    for m in ("logreg", "hgb"):
        for k, v in spec[m].items():
            if k != "expected":
                out[f"{m}.{k}"] = v
    return out


def freeze(spec: dict, out_dir: str | Path) -> dict:
    import joblib

    out = Path(out_dir)
    planned = [out / n for n in ("freeze_manifest.json", "freeze_manifest.json.sha256", "freeze_failed.json")]
    assert_no_collision([spec["table"], *_files(spec).values()], planned + [tmp_json(p) for p in planned])
    out.mkdir(parents=True, exist_ok=True)
    checks: list[dict] = []

    def check(name, ok, detail=None):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            failure = {"status": "FREEZE FAILED: test must not be scored", "failed_check": name,
                       "detail": detail, "checks": checks, "at": now()}
            _write_json_atomic(out / "freeze_failed.json", failure)
            raise FreezeError(f"{name}: {detail}")

    t0 = time.perf_counter()
    hashes = {k: sha256_file(v) for k, v in _files(spec).items()}
    tman = json.loads(Path(spec["table_manifest"]).read_text())
    table_sha = tman["output"]["sha256"]
    lr_res = json.loads(Path(spec["logreg"]["results"]).read_text())
    lr_ver = json.loads(Path(spec["logreg"]["verification"]).read_text())
    hg_res = json.loads(Path(spec["hgb"]["results"]).read_text())
    hg_cfg = json.loads(Path(spec["hgb"]["config"]).read_text())
    hg_met = json.loads(Path(spec["hgb"]["metrics"]).read_text())
    le, he = spec["logreg"]["expected"], spec["hgb"]["expected"]

    # --- metadata coherence
    check("table sha: logistic results == table manifest",
          lr_res["table"]["table_sha256_as_read"] == table_sha, lr_res["table"]["table_sha256_as_read"])
    check("table sha: hgb results == table manifest", hg_res["table"]["table_sha256_as_read"] == table_sha)
    check("table sha: hgb config == table manifest", hg_cfg["table"]["sha256"] == table_sha)
    check("hgb config sha == recorded in hgb results", hashes["hgb.config"] == hg_res["config_sha256"],
          hashes["hgb.config"])
    check("logistic pipeline sha == verification.json", hashes["logreg.pipeline"] == lr_ver["pipeline_sha256"])
    check("logistic validation scores sha == verification.json",
          hashes["logreg.validation_scores"] == lr_ver["validation_scores_sha256"])
    check("logistic selected C", lr_res["selected"]["C"] == le["C"], lr_res["selected"]["C"])
    check("logistic primary threshold == frozen hex",
          lr_res["operating_point_validation"]["threshold_hex"] == le["primary_hex"])
    check("logistic score dtype", lr_ver["score_dtype"] == le["score_dtype"])
    check("logistic verification status", str(lr_ver.get("status", "")).startswith("VERIFIED"), lr_ver.get("status"))
    check("logistic results sha == verification.json", hashes["logreg.results"] == lr_ver.get("results_sha256"))
    check("logistic verification thresholds == results",
          (lr_ver.get("thresholds") or {}).get("primary", {}).get("threshold_hex") == le["primary_hex"]
          and lr_ver["thresholds"].get("f1_secondary", {}).get("threshold_hex")
          == lr_res["secondary_f1_max_point_validation"]["threshold_hex"], lr_ver.get("thresholds"))
    check("hgb selected config", hg_res["selected"]["config_id"] == he["config_id"]
          and hg_res["selected"]["learning_rate"] == he["learning_rate"]
          and hg_res["selected"]["max_iter"] == he["max_iter"], hg_res["selected"])
    check("hgb artifacts == selected artifacts",
          Path(hg_res["artifacts"]["pipeline"]).resolve() == Path(spec["hgb"]["pipeline"]).resolve())
    check("hgb primary threshold == frozen hex",
          hg_res["operating_point_validation"]["threshold_hex"] == he["primary_hex"])
    check("hgb score dtype", hg_res["score_dtype"] == he["score_dtype"])
    # --- HGB binding: metrics <-> configuration <-> table <-> selected artifacts
    check("hgb metrics fitted with this configuration (sha)", hg_met.get("config_sha256") == hashes["hgb.config"],
          hg_met.get("config_sha256"))
    check("hgb metrics fitted on this table (sha)",
          hg_met.get("table_read", {}).get("table_sha256_as_read") == table_sha)
    check("hgb metrics describe the selected configuration",
          (hg_met.get("config_id"), hg_met.get("learning_rate"), hg_met.get("max_iter"))
          == (he["config_id"], he["learning_rate"], he["max_iter"]))
    fixed = {**hg_cfg["fixed_params"], "learning_rate": he["learning_rate"], "max_iter": he["max_iter"]}
    norm = lambda v: json.loads(json.dumps(v, default=str))  # noqa: E731  (metrics.json storage form)
    rec_bad = {k: [norm(v), norm(hg_met.get("params", {}).get(k))] for k, v in fixed.items()
               if norm(hg_met.get("params", {}).get(k)) != norm(v)}
    check("hgb recorded parameters == frozen configuration (all fixed_params)", not rec_bad, rec_bad)
    check("hgb selected scores/source lines == selected artifacts",
          Path(hg_res["artifacts"]["scores"]).resolve() == Path(spec["hgb"]["validation_scores"]).resolve()
          and Path(hg_res["artifacts"]["source_lines"]).resolve()
          == Path(spec["hgb"]["validation_source_line"]).resolve())
    hv = hg_res.get("verification", {})
    check("hgb selection verification passed", hv.get("row_order_matches") is True
          and hv.get("scores_bitwise_equal") is True, hv)

    lr_pipe = joblib.load(spec["logreg"]["pipeline"])
    hg_pipe = joblib.load(spec["hgb"]["pipeline"])
    lr_clf, hg_clf = lr_pipe[-1], hg_pipe[-1]
    check("logistic pipeline params", lr_clf.C == le["C"] and lr_clf.class_weight == "balanced",
          {"C": lr_clf.C, "class_weight": lr_clf.class_weight})
    check("hgb pipeline params", hg_clf.learning_rate == he["learning_rate"] and hg_clf.max_iter == he["max_iter"]
          and hg_clf.n_iter_ == he["max_iter"] and hg_clf.class_weight == "balanced"
          and hg_clf.early_stopping is False,
          {"lr": hg_clf.learning_rate, "max_iter": hg_clf.max_iter, "n_iter_": hg_clf.n_iter_})
    eff_bad = {k: [norm(v), norm(hg_clf.get_params().get(k))] for k, v in fixed.items()
               if norm(hg_clf.get_params().get(k)) != norm(v)}
    check("hgb pipeline effective parameters == frozen configuration (all fixed_params)", not eff_bad, eff_bad)
    for name, p in (("logistic", lr_pipe), ("hgb", hg_pipe)):
        check(f"{name} pipeline input features == FEATURES (same order)",
              list(p.feature_names_in_) == list(FEATURES), list(p.feature_names_in_))

    thresholds = {
        "logreg": {"dtype": le["score_dtype"], "operator": OPERATOR,
                   "primary_hex": le["primary_hex"],
                   "f1_secondary_hex": lr_res["secondary_f1_max_point_validation"]["threshold_hex"]},
        "hgb": {"dtype": he["score_dtype"], "operator": OPERATOR,
                "primary_hex": he["primary_hex"],
                "f1_secondary_hex": hg_res["secondary_f1_max_point_validation"]["threshold_hex"]},
    }
    for m in thresholds.values():
        for k in ("primary_hex", "f1_secondary_hex"):
            _threshold(m[k], m["dtype"])  # must be exactly representable

    # --- reproduce validation (whole CSV hashed; only validation rows retained)
    log("freeze: reading validation rows to reproduce saved scores")
    df, sha, nbytes, dropped = read_partitions(spec["table"], ("validation",))
    check("table sha as read == manifest", sha == table_sha, sha)
    val = df
    lr_s = lr_pipe.decision_function(val[FEATURES])
    hg_s = hg_pipe.decision_function(val[FEATURES])
    lr_saved = pd.read_csv(spec["logreg"]["validation_scores"])
    hg_saved = np.load(spec["hgb"]["validation_scores"])
    hg_lines = np.load(spec["hgb"]["validation_source_line"])
    lines = val["source_line"].to_numpy()
    check("logistic score dtype reproduced", str(lr_s.dtype) == le["score_dtype"], str(lr_s.dtype))
    check("hgb score dtype reproduced", str(hg_s.dtype) == he["score_dtype"], str(hg_s.dtype))
    check("logistic validation row order", np.array_equal(lr_saved["source_line"].to_numpy(), lines))
    check("hgb validation row order", np.array_equal(hg_lines, lines))
    lr_diff = float(np.max(np.abs(lr_s.astype(np.float64) - lr_saved["score"].to_numpy())))
    check("logistic validation scores reproduced (CSV saved with %.10g: |diff| <= 1e-8)", lr_diff <= 1e-8, lr_diff)
    check("hgb validation scores reproduced bit for bit", np.array_equal(hg_s, hg_saved))
    y = val[TARGET].to_numpy()
    expect = {
        ("logreg", "primary_hex"): lr_res["operating_point_validation"],
        ("logreg", "f1_secondary_hex"): lr_res["secondary_f1_max_point_validation"],
        ("hgb", "primary_hex"): hg_res["operating_point_validation"],
        ("hgb", "f1_secondary_hex"): hg_res["secondary_f1_max_point_validation"],
    }
    reproduced = {}
    for (m, k), saved in expect.items():
        s = lr_s if m == "logreg" else hg_s
        pred = apply_threshold(s, thresholds[m][k], thresholds[m]["dtype"])
        tp, fp = int((pred & (y == 1)).sum()), int((pred & (y == 0)).sum())
        ok = (tp, fp) == (saved["TP"], saved["FP"])
        check(f"{m} {k} validation alerts reproduced", ok, {"TP": tp, "FP": fp, "saved": [saved["TP"], saved["FP"]]})
        reproduced[f"{m}.{k}"] = {"TP": tp, "FP": fp, "alerts": tp + fp}

    manifest = {
        "status": "FROZEN: all checks passed; the test may be scored ONCE",
        "frozen_at": now(),
        "table": {"path": spec["table"], "sha256": table_sha, "bytes": nbytes,
                  "manifest_sha256": hashes["table_manifest"]},
        "artifact_paths": _files(spec), "artifact_sha256": hashes,
        "candidates": {
            "reference_constant": {"source": "logistic baseline results", "score": lr_res["reference"]["constant_score"],
                                   "note": "constant score; its AP equals the positive rate of the scored partition"},
            "logreg": {"C": lr_clf.C, "params": {k: str(v) for k, v in lr_clf.get_params().items()}},
            "hgb": {"learning_rate": hg_clf.learning_rate, "max_iter": hg_clf.max_iter, "n_iter_": int(hg_clf.n_iter_),
                    "params": {k: str(v) for k, v in hg_clf.get_params().items()},
                    "categories_from_train_fit": hg_met["categories_from_train_fit"]},
        },
        "features": list(FEATURES), "input_dtypes": INPUT_DTYPES,
        "thresholds": thresholds,
        "validation_reproduction": {"rows": int(len(val)), "logistic_max_abs_diff": lr_diff,
                                    "hgb_bitwise_equal": True, "alerts": reproduced},
        "versions": {"python": platform.python_version(), "sklearn": sklearn.__version__,
                     "numpy": np.__version__, "pandas": pd.__version__},
        "checks": checks,
        "seconds": round(time.perf_counter() - t0, 1),
    }
    _write_json_atomic(out / "freeze_manifest.json", manifest)
    _write_text_atomic(out / "freeze_manifest.json.sha256",
                       f"{sha256_file(out / 'freeze_manifest.json')}  freeze_manifest.json\n")
    log(f"freeze: {len(checks)} checks passed; manifest written")
    return manifest


# ----------------------------------------------------------------- bootstrap

def bootstrap_test(y, s_lr, s_hg, n_boot=1000, seed=SEED) -> dict:
    """Stratified (positives/negatives resampled separately), paired: same indices for both models."""
    from sklearn.metrics import average_precision_score as ap
    rng = np.random.default_rng(seed)
    pos, neg = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    a_lr, a_hg = np.empty(n_boot), np.empty(n_boot)
    for b in range(n_boot):
        idx = np.concatenate([rng.choice(pos, len(pos)), rng.choice(neg, len(neg))])
        a_lr[b], a_hg[b] = ap(y[idx], s_lr[idx]), ap(y[idx], s_hg[idx])
    d = a_hg - a_lr

    def ci(v):
        lo, hi = np.percentile(v, [2.5, 97.5])
        return [float(lo), float(hi)]
    return {"n_boot": n_boot, "seed": seed, "method": "stratified percentile bootstrap, paired across models",
            "logreg_ap_ci95": ci(a_lr), "hgb_ap_ci95": ci(a_hg), "diff_hgb_minus_logreg_ci95": ci(d),
            "share_diff_gt_0": float((d > 0).mean())}


# ----------------------------------------------------------------- score test (once)

def score_test(manifest_path: str | Path, out_dir: str | Path, n_boot: int = 1000) -> dict:
    import joblib
    from sklearn.metrics import average_precision_score

    out = Path(out_dir)
    man = json.loads(Path(manifest_path).read_text())
    if not man.get("status", "").startswith("FROZEN"):
        raise FreezeError("manifest is not a successful freeze")
    # 1) re-verify every artifact BEFORE touching test data (no marker yet: nothing read)
    for k, p in man["artifact_paths"].items():
        h = sha256_file(p)
        if h != man["artifact_sha256"][k]:
            raise FreezeError(f"artifact changed since freeze: {k} ({p})")
    # 2) outputs must not alias any input (checked before anything is created)
    inputs = [manifest_path, man["table"]["path"], *man["artifact_paths"].values()]
    stage_dir, final_dir = out / ".test_scores.partial", out / "test_scores"
    planned = [out / MARKER, tmp_json(out / MARKER), out / "test_results.json", tmp_json(out / "test_results.json"),
               stage_dir, final_dir] + [d / f"{n}.npy" for d in (stage_dir, final_dir) for n in TEST_ARRAYS]
    assert_no_collision(inputs, planned)
    assert_no_input_inside(inputs, [stage_dir, final_dir])
    if (out / MARKER).exists():  # a started or finished evaluation in this folder: refuse as a repetition
        raise RepeatError(f"test evaluation already started: {out / MARKER} exists "
                          f"({(out / MARKER).read_text().strip()[:300]}). Not re-running.")
    # Pre-existing staging or result folders are never reused or deleted automatically: files already in
    # them (for example a symlink or hard link to an input) could otherwise be written through.
    for d in (stage_dir, final_dir):
        if d.exists() or d.is_symlink():
            raise OutputCollisionError(
                f"{d} already exists. final-score writes its arrays only into a folder it creates itself; "
                "inspect that folder and move it away before scoring. Nothing was created or scored.")
    # 3) exclusive marker: a second evaluation INTO THIS FOLDER is refused, even after a partial run
    out.mkdir(parents=True, exist_ok=True)
    marker = out / MARKER
    try:
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        raise RepeatError(f"test evaluation already started: {marker} exists "
                          f"({marker.read_text().strip()[:300]}). Not re-running.") from None
    state = {"started_at": now(), "stage": "marker_created", "manifest_sha256": sha256_file(manifest_path)}
    with os.fdopen(fd, "w") as fh:
        json.dump(state, fh)

    def mark(**kw):
        state.update(kw, updated_at=now())
        _write_json_atomic(marker, state)

    tmp = out / ".test_scores.partial"
    try:
        t0 = time.perf_counter()
        mark(stage="reading_test_rows")
        log("score: reading test rows (tail and other partitions dropped while reading)")
        df, sha, nbytes, dropped = read_partitions(man["table"]["path"], ("test",))
        t_read = time.perf_counter() - t0
        if sha != man["table"]["sha256"]:
            mark(stage="aborted_table_hash_mismatch", table_sha_read=sha)
            raise FreezeError(f"table read has SHA-256 {sha}, frozen {man['table']['sha256']}; not scoring")
        mark(stage="table_verified", table_sha_read=sha, rows=int(len(df)), dropped=dropped)

        lr_pipe = joblib.load(man["artifact_paths"]["logreg.pipeline"])
        hg_pipe = joblib.load(man["artifact_paths"]["hgb.pipeline"])
        mark(stage="scoring")
        log(f"score: scoring {len(df)} test rows with both frozen pipelines (decision_function only)")
        t1 = time.perf_counter()
        s_lr = lr_pipe.decision_function(df[FEATURES])
        s_hg = hg_pipe.decision_function(df[FEATURES])
        t_score = time.perf_counter() - t1
        y = df[TARGET].to_numpy().astype(np.int8)
        lines = df["source_line"].to_numpy()
        th = man["thresholds"]
        dec = {f"{m}_{k.replace('_hex', '')}": apply_threshold(s, th[m][k], th[m]["dtype"])
               for m, s in (("logreg", s_lr), ("hgb", s_hg)) for k in ("primary_hex", "f1_secondary_hex")}

        mark(stage="saving_arrays")
        tmp.mkdir()  # exclusive: fails if anything appeared at this path since the check above
        arrays = {"source_line": lines, "label": y, "score_logreg": s_lr, "score_hgb": s_hg,
                  **{f"decision_{k}": v for k, v in dec.items()}}
        assert tuple(arrays) == TEST_ARRAYS  # the protected list is exactly what is written
        array_info = {}
        for name, arr in arrays.items():
            _save_new_npy(tmp / f"{name}.npy", arr)
            array_info[name] = {"dtype": str(arr.dtype), "len": int(len(arr)),
                                "sha256": sha256_file(tmp / f"{name}.npy")}
        mark(stage="metrics")
        n = len(y)
        ops = {}
        for key, pred in dec.items():
            m = "logreg" if key.startswith("logreg") else "hgb"
            hexv = th[m]["primary_hex" if key.endswith("primary") else "f1_secondary_hex"]
            ops[key] = {"threshold_hex": hexv, "threshold": float(float.fromhex(hexv)), "dtype": th[m]["dtype"],
                        "operator": OPERATOR, **confusion_at(np.where(pred, 1.0, 0.0), y, 1.0),
                        "alerts": int(pred.sum()), "realized_alert_rate": float(pred.sum() / n),
                        "rows_exactly_at_threshold": int(((s_lr if m == "logreg" else s_hg)
                                                          == _threshold(hexv, th[m]["dtype"])).sum())}
        ap = {"reference_constant": float(average_precision_score(y, np.full(n, man["candidates"]["reference_constant"]["score"]))),
              "logreg": float(average_precision_score(y, s_lr)),
              "hgb": float(average_precision_score(y, s_hg))}
        mark(stage="bootstrap")
        log(f"score: bootstrap {n_boot} stratified paired resamples")
        boot = bootstrap_test(y, s_lr.astype(np.float64), s_hg, n_boot) if n_boot else None

        res = {
            "status": "COMPLETED: test scored once with frozen pipelines and thresholds; no fitting",
            "manifest": str(manifest_path), "manifest_sha256": state["manifest_sha256"],
            "table_sha256_as_read": sha, "bytes_read": nbytes,
            "rows": {"test": int(n), "positives": int(y.sum()), "negatives": int(n - y.sum()),
                     "dropped_while_reading": dropped},
            "average_precision": ap, "operating_points": ops, "bootstrap": boot,
            "arrays": array_info,
            "timings_seconds": {"read": round(t_read, 1), "score": round(t_score, 1),
                                "total": round(time.perf_counter() - t0, 1)},
            "versions": {"python": platform.python_version(), "sklearn": sklearn.__version__,
                         "numpy": np.__version__, "pandas": pd.__version__},
        }
        final = out / "test_scores"
        if final.exists():
            raise RepeatError(f"{final} already exists; refusing to overwrite")
        os.replace(tmp, final)
        _write_json_atomic(out / "test_results.json", res)
        mark(stage="completed", results_sha256=sha256_file(out / "test_results.json"))
        log("score: completed")
        return res
    except BaseException as e:
        mark(stage=f"FAILED during {state.get('stage')}", error=f"{type(e).__name__}: {e}",
             traceback=traceback.format_exc()[-2000:], partial_dir=str(tmp) if tmp.exists() else None)
        raise
