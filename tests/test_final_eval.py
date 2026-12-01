"""Final evaluation: frozen thresholds, row order, artifact checks, no fitting, run-once guard."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

import fni.final_eval as fe
from fni.baseline import run_baseline
from fni.hgb import fit_one, select
from tests.test_baseline import _fake_table
from tests.test_hgb import _config


@pytest.fixture
def world(tmp_path):
    table, man, df = _fake_table(tmp_path)
    sha = json.loads(man.read_text())["output"]["sha256"]
    lr_dir, lr_model = tmp_path / "lr", tmp_path / "lrmodel"
    run_baseline(str(table), str(man), str(lr_dir), str(lr_model), n_boot=0, secondary=False)
    lr_res = json.loads((lr_dir / "results.json").read_text())
    # verification.json is produced by run_baseline itself (the real flow), never written here
    assert json.loads((lr_dir / "verification.json").read_text())["status"].startswith("VERIFIED")
    cfgp = _config(tmp_path, table, sha)
    for it in (5, 10):
        fit_one(str(cfgp), 0.1, it, str(tmp_path / "grid"))
    hres = select(str(cfgp), str(tmp_path / "grid"), str(lr_dir), str(lr_model / "pipeline.joblib"),
                  str(tmp_path / "hgb_results.json"), str(tmp_path / "none.jsonl"), n_boot=0)
    cid = hres["selected"]["config_id"]
    spec = {
        "table": str(table), "table_manifest": str(man),
        "logreg": {"pipeline": str(lr_model / "pipeline.joblib"), "results": str(lr_dir / "results.json"),
                   "verification": str(lr_dir / "verification.json"),
                   "validation_scores": str(lr_model / "validation_scores.csv"),
                   "expected": {"C": lr_res["selected"]["C"],
                                "primary_hex": lr_res["operating_point_validation"]["threshold_hex"],
                                "score_dtype": "float32"}},
        "hgb": {"pipeline": str(tmp_path / "grid" / cid / "pipeline.joblib"),
                "results": str(tmp_path / "hgb_results.json"), "config": str(cfgp),
                "metrics": str(tmp_path / "grid" / cid / "metrics.json"),
                "validation_scores": str(tmp_path / "grid" / cid / "validation_scores.npy"),
                "validation_source_line": str(tmp_path / "grid" / cid / "validation_source_line.npy"),
                "expected": {"learning_rate": hres["selected"]["learning_rate"], "max_iter": hres["selected"]["max_iter"],
                             "config_id": cid, "primary_hex": hres["operating_point_validation"]["threshold_hex"],
                             "score_dtype": "float64"}},
    }
    return tmp_path, spec, df


def test_threshold_applied_exactly_in_frozen_dtype():
    t = np.float32(4.209056854248047)
    s = np.array([t, np.nextafter(t, np.float32(-np.inf)), np.nextafter(t, np.float32(np.inf))], dtype=np.float32)
    assert fe.apply_threshold(s, float(t).hex(), "float32").tolist() == [True, False, True]
    with pytest.raises(fe.FreezeError):
        fe.apply_threshold(s.astype(np.float64), float(t).hex(), "float32")  # wrong dtype
    with pytest.raises(fe.FreezeError):
        fe._threshold((-3.097334038286715).hex(), "float32")  # not representable in float32


def _forbid_fit(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("fit/refit is forbidden in the final evaluation")
    for cls in (Pipeline, LogisticRegression, HistGradientBoostingClassifier):
        monkeypatch.setattr(cls, "fit", boom)
        if hasattr(cls, "fit_transform"):
            monkeypatch.setattr(cls, "fit_transform", boom, raising=False)


def test_freeze_then_score_once_without_fitting(world, monkeypatch):
    tmp, spec, df = world
    out = tmp / "final"
    _forbid_fit(monkeypatch)
    m = fe.freeze(spec, out)
    before = {k: fe.sha256_file(p) for k, p in m["artifact_paths"].items()}
    r = fe.score_test(out / "freeze_manifest.json", out, n_boot=10)
    assert {k: fe.sha256_file(p) for k, p in m["artifact_paths"].items()} == before  # nothing refit/saved
    test_rows = df[df["partition"] == "test"]
    lines = np.load(out / "test_scores" / "source_line.npy")
    assert np.array_equal(lines, test_rows["source_line"].to_numpy())          # order preserved
    assert np.array_equal(np.load(out / "test_scores" / "label.npy"), test_rows["target_is_laundering"].to_numpy())
    for key, mdl in (("logreg", "logreg"), ("hgb", "hgb")):
        s = np.load(out / "test_scores" / f"score_{mdl}.npy")
        d = np.load(out / "test_scores" / f"decision_{key}_primary.npy")
        hexv = m["thresholds"][key]["primary_hex"]
        assert np.array_equal(d, s >= np.dtype(m["thresholds"][key]["dtype"]).type(float.fromhex(hexv)))
    assert r["rows"]["dropped_while_reading"] == {"train": 1600, "validation": 800, "tail": 800}
    for name, info in r["arrays"].items():
        assert fe.sha256_file(out / "test_scores" / f"{name}.npy") == info["sha256"]
    marker = json.loads((out / fe.MARKER).read_text())
    assert marker["stage"] == "completed"


def test_second_evaluation_is_refused(world):
    tmp, spec, _ = world
    out = tmp / "final"
    fe.freeze(spec, out)
    fe.score_test(out / "freeze_manifest.json", out, n_boot=0)
    h = fe.sha256_file(out / "test_results.json")
    with pytest.raises(fe.RepeatError):
        fe.score_test(out / "freeze_manifest.json", out, n_boot=0)
    assert fe.sha256_file(out / "test_results.json") == h


def test_partial_run_is_recorded_and_not_restarted(world, monkeypatch):
    tmp, spec, _ = world
    out = tmp / "final"
    fe.freeze(spec, out)
    monkeypatch.setattr(fe, "bootstrap_test", lambda *a, **k: (_ for _ in ()).throw(MemoryError("simulated")))
    with pytest.raises(MemoryError):
        fe.score_test(out / "freeze_manifest.json", out, n_boot=5)
    marker = json.loads((out / fe.MARKER).read_text())
    assert marker["stage"].startswith("FAILED during bootstrap") and "simulated" in marker["error"]
    assert not (out / "test_scores").exists() and not (out / "test_results.json").exists()
    monkeypatch.undo()
    with pytest.raises(fe.RepeatError):
        fe.score_test(out / "freeze_manifest.json", out, n_boot=0)


def test_artifact_changed_after_freeze_blocks_scoring(world):
    tmp, spec, _ = world
    out = tmp / "final"
    fe.freeze(spec, out)
    with open(spec["hgb"]["pipeline"], "ab") as fh:
        fh.write(b"tampered")
    with pytest.raises(fe.FreezeError, match="changed since freeze"):
        fe.score_test(out / "freeze_manifest.json", out, n_boot=0)
    assert not (out / fe.MARKER).exists()  # no test row was read


@pytest.mark.parametrize("damage", ["threshold", "config_id", "lr_scores", "table"])
def test_incompatible_artifacts_block_freeze(world, damage):
    tmp, spec, _ = world
    if damage == "threshold":
        spec["hgb"]["expected"]["primary_hex"] = (1.0).hex()
    elif damage == "config_id":
        spec["hgb"]["expected"]["max_iter"] = 999
    elif damage == "lr_scores":
        p = spec["logreg"]["validation_scores"]
        d = pd.read_csv(p)
        d.loc[0, "score"] += 1.0
        d.to_csv(p, index=False)
    elif damage == "table":
        with open(spec["table"], "a") as fh:
            fh.write("")
        man = json.loads(open(spec["table_manifest"]).read())
        man["output"]["sha256"] = "0" * 64
        open(spec["table_manifest"], "w").write(json.dumps(man))
    out = tmp / "final"
    with pytest.raises(fe.FreezeError):
        fe.freeze(spec, out)
    assert not (out / "freeze_manifest.json").exists()
    assert json.loads((out / "freeze_failed.json").read_text())["status"].startswith("FREEZE FAILED")


def test_freeze_refuses_without_the_baseline_verification(world):
    tmp, spec, _ = world
    Path(spec["logreg"]["verification"]).unlink()
    with pytest.raises(FileNotFoundError):
        fe.freeze(spec, tmp / "final")


@pytest.mark.parametrize("field", ["status", "results_sha256", "f1_threshold"])
def test_freeze_refuses_an_incoherent_baseline_verification(world, field):
    tmp, spec, _ = world
    p = Path(spec["logreg"]["verification"])
    v = json.loads(p.read_text())
    if field == "status":
        v["status"] = "manual"
    elif field == "results_sha256":
        v["results_sha256"] = "0" * 64
    else:
        v["thresholds"]["f1_secondary"]["threshold_hex"] = (1.5).hex()
    p.write_text(json.dumps(v))
    with pytest.raises(fe.FreezeError):
        fe.freeze(spec, tmp / "final")
    assert not (tmp / "final" / "freeze_manifest.json").exists()
