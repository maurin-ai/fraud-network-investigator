"""Baseline training: data access rules, preprocessing scope, threshold rule."""

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from fni.baseline import (ALERT_RATE, VerificationError, load_train_validation, make_preprocessor,
                          run_baseline, threshold_at_rate, verify_baseline)
from fni.modeling import FEATURES, TARGET


def _fake_table(tmp_path, n=4000, seed=0):
    rng = np.random.default_rng(seed)
    days = ["2022-09-01", "2022-09-03", "2022-09-07", "2022-09-09", "2022-09-12"]
    parts = ["train", "train", "validation", "test", "tail"]
    rows = []
    for i in range(n):
        k = i * len(days) // n
        y = int(rng.random() < 0.05)
        r = {"source_line": i + 2, "timestamp": f"{days[k]} 10:00", "minute_index": k, "partition": parts[k]}
        for f in FEATURES:
            r[f] = rng.integers(0, 5)
        r["payment_currency"] = "Euro" if rng.random() < 0.5 else "US Dollar"
        r["receiving_currency"] = r["payment_currency"]
        r["payment_format"] = "ACH" if parts[k] != "validation" else "Bitcoin"  # unseen in train
        r["log10_amount_paid"] = rng.normal(3 + 2 * y, 1)  # signal
        r["src_min_since_last_out"] = "" if rng.random() < 0.3 else rng.integers(0, 100)
        r[TARGET] = y
        rows.append(r)
    df = pd.DataFrame(rows)
    p = tmp_path / "features.csv"
    df.to_csv(p, index=False)
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    man = tmp_path / "features.manifest.json"
    man.write_text(json.dumps({"output": {"sha256": sha}}))
    return p, man, df


def test_loader_never_keeps_test_or_tail_and_separates_burn_in(tmp_path):
    p, man, df = _fake_table(tmp_path)
    frames, info = load_train_validation(p, json.loads(man.read_text())["output"]["sha256"])
    kept = pd.concat(frames.values())
    assert set(kept["partition"]) == {"train", "validation"}
    assert info["rows_dropped_while_reading"] == {"test": 800, "tail": 800}
    assert (frames["burn_in"]["timestamp"] < "2022-09-02").all()
    assert (frames["train_fit"]["timestamp"] >= "2022-09-02").all()
    assert info["rows"]["burn_in"] == 800 and info["rows"]["train_fit"] == 800


def test_loader_refuses_wrong_hash(tmp_path):
    p, _, _ = _fake_table(tmp_path)
    with pytest.raises(ValueError, match="SHA-256"):
        load_train_validation(p, "0" * 64)


def test_preprocessing_handles_unseen_category_and_missing():
    tr = pd.DataFrame({f: [1.0, 2.0, np.nan, 4.0] for f in FEATURES})
    for c in ("payment_currency", "receiving_currency", "payment_format"):
        tr[c] = ["Euro", "Euro", "US Dollar", "Euro"]
    va = tr.copy()
    va["payment_format"] = "NeverSeen"
    pre = make_preprocessor().fit(tr)
    X = pre.transform(va)
    assert np.isfinite(X).all()
    names = list(pre.get_feature_names_out())
    assert not any("NeverSeen" in n for n in names)  # categories come from train-fit only


def test_threshold_rule_operator_and_ties():
    s = np.array([5.0, 4.0, 3.0, 3.0, 3.0, 1.0, 0.0, -1.0, -2.0, -3.0])
    t = threshold_at_rate(s, 0.2)  # k = 2 -> threshold 4.0
    assert t["k"] == 2 and t["threshold"] == 4.0 and t["alerts"] == 2 and t["tied_at_threshold"] == 1
    t = threshold_at_rate(s, 0.3)  # k = 3 -> threshold 3.0, three tied rows all alerted
    assert t["threshold"] == 3.0 and t["alerts"] == 5 and t["tied_at_threshold"] == 3
    assert t["extra_alerts_from_ties"] == 2 and t["realized_rate"] == 0.5
    assert t["operator"] == ">=" and float.fromhex(t["threshold_hex"]) == t["threshold"]


def test_end_to_end_small(tmp_path):
    p, man, _ = _fake_table(tmp_path)
    r = run_baseline(str(p), str(man), str(tmp_path / "out"), str(tmp_path / "model"), n_boot=10)
    assert r["test_rows_scored"] == 0 and r["selected"]["C"] in (0.01, 0.1, 1.0)
    assert len(r["logistic_regression_grid"]) == 3
    best = max(m["validation_average_precision"] for m in r["logistic_regression_grid"])
    assert best > r["reference"]["validation_average_precision"]  # the planted signal is found
    op = r["operating_point_validation"]
    assert op["TP"] + op["FP"] == op["alerts"] and op["target_rate"] == ALERT_RATE
    scores = pd.read_csv(tmp_path / "model" / "validation_scores.csv")
    assert len(scores) == r["table"]["rows"]["validation"]
    assert (tmp_path / "model" / "pipeline.joblib").exists()


# ------------------------------------------------------------------ verification.json (produced by the flow)

@pytest.fixture
def trained(tmp_path):
    p, man, _ = _fake_table(tmp_path)
    r = run_baseline(str(p), str(man), str(tmp_path / "out"), str(tmp_path / "model"), n_boot=0, secondary=False)
    frames, _ = load_train_validation(p, json.loads(man.read_text())["output"]["sha256"])
    return tmp_path, r, frames["validation"]


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_train_baseline_publishes_a_verified_verification(trained):
    tmp, r, val = trained
    v = json.loads((tmp / "out" / "verification.json").read_text())
    assert v == r["verification"] and v["status"].startswith("VERIFIED")
    assert v["pipeline_sha256"] == _sha(tmp / "model" / "pipeline.joblib")
    assert v["validation_scores_sha256"] == _sha(tmp / "model" / "validation_scores.csv")
    assert v["results_sha256"] == _sha(tmp / "out" / "results.json")
    assert v["score_dtype"] == "float32" and v["rows"] == len(val) and v["scores_bitwise_equal_after_reload"]
    assert v["thresholds"]["primary"]["threshold_hex"] == r["operating_point_validation"]["threshold_hex"]
    assert v["thresholds"]["f1_secondary"]["threshold_hex"] == r["secondary_f1_max_point_validation"]["threshold_hex"]
    for k, point in (("primary", r["operating_point_validation"]), ("f1_secondary", r["secondary_f1_max_point_validation"])):
        assert v["thresholds"][k]["alerts_reproduced"] == point["TP"] + point["FP"] == v["thresholds"][k]["alerts_recorded"]
    assert v["test_rows_scored"] == 0


def _tamper_scores(tmp):
    f = tmp / "model" / "validation_scores.csv"
    d = pd.read_csv(f)
    d.loc[0, "score"] += 1e-3
    d.to_csv(f, index=False, float_format="%.10g")


def _tamper_rows(tmp):
    f = tmp / "model" / "validation_scores.csv"
    d = pd.read_csv(f)
    d.iloc[[0, 1]] = d.iloc[[1, 0]].to_numpy()
    d.to_csv(f, index=False, float_format="%.10g")


def _tamper_f1_threshold(tmp):
    f = tmp / "out" / "results.json"
    r = json.loads(f.read_text())
    p = r["secondary_f1_max_point_validation"]
    p["TP"] += 1  # recorded F1 decision no longer reproducible
    f.write_text(json.dumps(r))


def _tamper_threshold_dtype(tmp):
    f = tmp / "out" / "results.json"
    r = json.loads(f.read_text())
    r["operating_point_validation"]["threshold_hex"] = (0.1).hex()  # not exact in float32
    f.write_text(json.dumps(r))


def _tamper_pipeline(tmp):
    import joblib
    f = tmp / "model" / "pipeline.joblib"
    pipe = joblib.load(f)
    pipe[-1].intercept_ = pipe[-1].intercept_ + 0.25
    joblib.dump(pipe, f)


@pytest.mark.parametrize("tamper", [_tamper_scores, _tamper_rows, _tamper_f1_threshold, _tamper_threshold_dtype,
                                    _tamper_pipeline])
def test_divergence_blocks_the_verification(trained, tamper):
    tmp, _, val = trained
    dest = tmp / "out" / "verification.json"
    assert dest.exists()
    tamper(tmp)
    with pytest.raises(VerificationError):
        verify_baseline(tmp / "out", tmp / "model", val)
    assert not dest.exists() and not list((tmp / "out").glob(".*.tmp"))


def test_run_baseline_does_not_publish_when_reload_diverges(tmp_path, monkeypatch):
    import joblib
    p, man, _ = _fake_table(tmp_path)
    real = joblib.load

    def drifting(path, *a, **k):
        pipe = real(path, *a, **k)
        pipe[-1].intercept_ = pipe[-1].intercept_ + 0.25
        return pipe
    monkeypatch.setattr(joblib, "load", drifting)
    with pytest.raises(VerificationError):
        run_baseline(str(p), str(man), str(tmp_path / "out"), str(tmp_path / "model"), n_boot=0, secondary=False)
    assert not (tmp_path / "out" / "verification.json").exists()


def test_stale_verification_from_a_previous_run_is_removed(tmp_path, monkeypatch):
    import joblib
    p, man, _ = _fake_table(tmp_path)
    run_baseline(str(p), str(man), str(tmp_path / "out"), str(tmp_path / "model"), n_boot=0, secondary=False)
    assert (tmp_path / "out" / "verification.json").exists()
    monkeypatch.setattr(joblib, "load", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("reload failed")))
    with pytest.raises(RuntimeError):
        run_baseline(str(p), str(man), str(tmp_path / "out"), str(tmp_path / "model"), n_boot=0, secondary=False)
    assert not (tmp_path / "out" / "verification.json").exists()


def test_cli_train_baseline_writes_verification(tmp_path):
    from fni.__main__ import main
    p, man, _ = _fake_table(tmp_path)
    assert main(["train-baseline", "--table", str(p), "--manifest", str(man), "--out", str(tmp_path / "o"),
                 "--model-dir", str(tmp_path / "m"), "--n-boot", "0", "--no-secondary"]) == 0
    assert json.loads((tmp_path / "o" / "verification.json").read_text())["status"].startswith("VERIFIED")
