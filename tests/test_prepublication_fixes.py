"""Pre-publication fixes (2026-12-01), on small fixtures in temporary folders.

A. Outputs never alias inputs: hgb-select, hgb-fit, final-freeze, final-score, train-baseline and
   build-features (--profile files) refuse BEFORE writing, whatever the alias (relative path, symlink,
   hard link, case variant) and leave every file unchanged.
B. HGB selection is bound to its configuration and table: changed configuration, foreign table,
   missing or foreign fits, edited parameters (recorded or effective) and non-reproducing scores or row
   order stop `select` without touching an existing result; `freeze` rejects the same inconsistencies.
C. Partial runs: a failed fit leaves the previous result of that configuration intact.
"""

import hashlib
import json
import os
import shutil
from pathlib import Path

import joblib
import numpy as np
import pytest

import fni.final_eval as fe
from fni.__main__ import main
from fni.baseline import run_baseline
from fni.hgb import SelectionError, fit_one, select
from fni.safety import OutputCollisionError
from tests.test_baseline import _fake_table
from tests.test_hgb import _config

ROOT = Path(__file__).resolve().parents[1]


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def snapshot(root):
    return {str(p.relative_to(root)): _sha(p) for p in sorted(Path(root).rglob("*"))
            if p.is_file() and not p.is_symlink()}


@pytest.fixture
def grid(tmp_path):
    """Feature table, logistic baseline, frozen HGB config and a fitted 2-config grid (lr 0.1; 5, 10)."""
    table, man, _ = _fake_table(tmp_path)
    tsha = json.loads(man.read_text())["output"]["sha256"]
    lr_dir, lr_model = tmp_path / "lr", tmp_path / "lrmodel"
    run_baseline(str(table), str(man), str(lr_dir), str(lr_model), n_boot=0, secondary=False)
    cfgp = _config(tmp_path, table, tsha)
    for it in (5, 10):
        fit_one(str(cfgp), 0.1, it, str(tmp_path / "grid"))
    return {"tmp": tmp_path, "table": table, "man": man, "lr_dir": lr_dir, "lr_model": lr_model, "cfg": cfgp,
            "grid": tmp_path / "grid"}


def _select(g, out=None):
    out = out or g["tmp"] / "hgb_results.json"
    return select(str(g["cfg"]), str(g["grid"]), str(g["lr_dir"]), str(g["lr_model"] / "pipeline.joblib"),
                  str(out), str(g["tmp"] / "none.jsonl"), n_boot=0)


def _spec(g, hres, out_json):
    lr_res = json.loads((g["lr_dir"] / "results.json").read_text())
    cid = hres["selected"]["config_id"]
    gd = g["grid"] / cid
    return {"table": str(g["table"]), "table_manifest": str(g["man"]),
            "logreg": {"pipeline": str(g["lr_model"] / "pipeline.joblib"), "results": str(g["lr_dir"] / "results.json"),
                       "verification": str(g["lr_dir"] / "verification.json"),
                       "validation_scores": str(g["lr_model"] / "validation_scores.csv"),
                       "expected": {"C": lr_res["selected"]["C"],
                                    "primary_hex": lr_res["operating_point_validation"]["threshold_hex"],
                                    "score_dtype": "float32"}},
            "hgb": {"pipeline": str(gd / "pipeline.joblib"), "results": str(out_json), "config": str(g["cfg"]),
                    "metrics": str(gd / "metrics.json"), "validation_scores": str(gd / "validation_scores.npy"),
                    "validation_source_line": str(gd / "validation_source_line.npy"),
                    "expected": {"learning_rate": hres["selected"]["learning_rate"],
                                 "max_iter": hres["selected"]["max_iter"], "config_id": cid,
                                 "primary_hex": hres["operating_point_validation"]["threshold_hex"],
                                 "score_dtype": "float64"}}}


def _edit_json(p, fn):
    d = json.loads(Path(p).read_text())
    fn(d)
    Path(p).write_text(json.dumps(d))


# ======================================================================= A. outputs never alias inputs

SELECT_TARGETS = ["config", "config_dotdot", "config_symlink", "config_hardlink", "table", "grid_metrics",
                  "logreg_results", "logreg_pipeline"]


def _target(g, kind):
    t = g["tmp"]
    if kind == "config":
        return g["cfg"]
    if kind == "config_dotdot":
        (t / "sub").mkdir()
        return t / "sub" / ".." / g["cfg"].name
    if kind == "config_symlink":
        (t / "alias.json").symlink_to(g["cfg"])
        return t / "alias.json"
    if kind == "config_hardlink":
        os.link(g["cfg"], t / "hard.json")
        return t / "hard.json"
    if kind == "table":
        return g["table"]
    if kind == "grid_metrics":
        return g["grid"] / "lr0.1_it5" / "metrics.json"
    if kind == "logreg_results":
        return g["lr_dir"] / "results.json"
    return g["lr_model"] / "pipeline.joblib"


@pytest.mark.parametrize("kind", SELECT_TARGETS)
def test_select_refuses_outputs_that_alias_inputs(grid, kind):
    target = _target(grid, kind)
    before = snapshot(grid["tmp"])
    with pytest.raises(OutputCollisionError):
        _select(grid, out=target)
    assert snapshot(grid["tmp"]) == before


def test_select_refuses_case_variant_alias_on_case_insensitive_fs(grid):
    variant = grid["cfg"].with_name(grid["cfg"].name.upper())
    if not variant.exists():
        pytest.skip("case-sensitive file system")
    before = snapshot(grid["tmp"])
    with pytest.raises(OutputCollisionError):
        _select(grid, out=variant)
    assert snapshot(grid["tmp"]) == before


def test_cli_hgb_select_onto_config_exits_2_and_keeps_it(grid, capsys):
    g = grid
    before = snapshot(g["tmp"])
    rc = main(["hgb-select", "--config", str(g["cfg"]), "--grid-dir", str(g["grid"]), "--logreg-dir", str(g["lr_dir"]),
               "--logreg-model", str(g["lr_model"] / "pipeline.joblib"), "--out-json", str(g["cfg"]),
               "--measurements", str(g["tmp"] / "m.jsonl"), "--n-boot", "0"])
    assert rc == 2 and "error:" in capsys.readouterr().err
    assert snapshot(g["tmp"]) == before


def test_fit_refuses_a_directory_that_holds_an_input_or_a_symlinked_artifact(grid):
    g = grid
    # (1) the configuration's own folder would be replaced, and the config lives inside it
    inner = g["tmp"] / "out" / "lr0.1_it5"
    inner.mkdir(parents=True)
    shutil.copy(g["cfg"], inner / "config.json")
    before = snapshot(g["tmp"])
    with pytest.raises(OutputCollisionError):
        fit_one(str(inner / "config.json"), 0.1, 5, str(g["tmp"] / "out"))
    # (2) an artifact name that is a symlink to the table
    (g["tmp"] / "out2" / ".lr0.1_it5.partial").mkdir(parents=True)
    (g["tmp"] / "out2" / ".lr0.1_it5.partial" / "metrics.json").symlink_to(g["table"])
    with pytest.raises(OutputCollisionError):
        fit_one(str(g["cfg"]), 0.1, 5, str(g["tmp"] / "out2"))
    assert snapshot(g["tmp"]) == before


def test_freeze_refuses_outputs_that_alias_inputs(grid):
    g = grid
    hres = _select(g)
    spec = _spec(g, hres, g["tmp"] / "hgb_results.json")
    out = g["tmp"] / "final"
    out.mkdir()
    os.link(g["tmp"] / "hgb_results.json", out / "freeze_manifest.json")  # hard-link alias of an input
    before = snapshot(g["tmp"])
    with pytest.raises(OutputCollisionError):
        fe.freeze(spec, out)
    assert snapshot(g["tmp"]) == before


def test_score_test_refuses_outputs_that_alias_inputs_before_creating_the_marker(grid):
    g = grid
    hres = _select(g)
    fe.freeze(_spec(g, hres, g["tmp"] / "hgb_results.json"), g["tmp"] / "final")
    out = g["tmp"] / "scores"
    out.mkdir()
    os.link(g["lr_dir"] / "results.json", out / "test_results.json")
    before = snapshot(g["tmp"])
    with pytest.raises(OutputCollisionError):
        fe.score_test(g["tmp"] / "final" / "freeze_manifest.json", out, n_boot=0)
    assert snapshot(g["tmp"]) == before and not (out / fe.MARKER).exists()


def test_score_test_refuses_an_output_folder_that_holds_an_input(grid):
    g = grid
    hres = _select(g)
    fe.freeze(_spec(g, hres, g["tmp"] / "hgb_results.json"), g["tmp"] / "final")
    man = g["tmp"] / "final" / "freeze_manifest.json"
    (g["tmp"] / "s" / "test_scores").mkdir(parents=True)
    shutil.copy(man, g["tmp"] / "s" / "test_scores" / "m.json")
    with pytest.raises(OutputCollisionError):
        fe.score_test(g["tmp"] / "s" / "test_scores" / "m.json", g["tmp"] / "s", n_boot=0)
    assert not (g["tmp"] / "s" / fe.MARKER).exists()


def test_run_baseline_itself_refuses_outputs_that_alias_inputs(tmp_path):
    table, man, _ = _fake_table(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    os.link(man, out / "results.json")
    before = snapshot(tmp_path)
    with pytest.raises(OutputCollisionError):
        run_baseline(str(table), str(man), str(out), str(tmp_path / "model"), n_boot=0, secondary=False)
    assert snapshot(tmp_path) == before


@pytest.fixture
def sorted_sample(tmp_path):
    src = ROOT / "data/synthetic/fni-synthetic-v1_trans.csv"
    assert main(["profile", str(src), "--out", str(tmp_path / "profile")]) == 0
    assert main(["sort-file", str(src), "--out-csv", str(tmp_path / "sorted.csv")]) == 0
    return tmp_path


@pytest.mark.parametrize("name", ["per_minute.csv", "profile.json"])
def test_build_features_refuses_to_write_over_profile_files(sorted_sample, name):
    t = sorted_sample
    before = snapshot(t)
    rc = main(["build-features", str(t / "sorted.csv"), "--profile", str(t / "profile"),
               "--out-csv", str(t / "profile" / name), "--primary-end", ""])
    assert rc == 2 and snapshot(t) == before


# ======================================================================= B. HGB selection integrity

def _change_fixed_params(g):
    _edit_json(g["cfg"], lambda d: d["fixed_params"].update(l2_regularization=5.0, max_leaf_nodes=7))


def _foreign_table(g):
    other = g["tmp"] / "other"
    other.mkdir()
    t2, m2, _ = _fake_table(other, seed=7)
    _edit_json(g["cfg"], lambda d: d.update(table={"path": str(t2), "sha256": json.loads(m2.read_text())["output"]["sha256"]}))


def _missing_fit(g):
    (g["grid"] / "lr0.1_it10" / "metrics.json").unlink()


def _foreign_fit(g):
    shutil.copytree(g["grid"] / "lr0.1_it5", g["grid"] / "lr0.2_it5")


def _recorded_params_edited(g):
    for cid in ("lr0.1_it5", "lr0.1_it10"):
        _edit_json(g["grid"] / cid / "metrics.json", lambda d: d["params"].update(max_leaf_nodes=7))


def _effective_params_edited(g):
    for cid in ("lr0.1_it5", "lr0.1_it10"):
        p = g["grid"] / cid / "pipeline.joblib"
        pipe = joblib.load(p)
        pipe[-1].set_params(l2_regularization=5.0)  # predictions unchanged: only the parameter check sees it
        joblib.dump(pipe, p)


def _scores_tampered(g):
    for cid in ("lr0.1_it5", "lr0.1_it10"):
        p = g["grid"] / cid / "validation_scores.npy"
        a = np.load(p)
        a[:5] += 0.5
        np.save(p, a)


def _row_order_tampered(g):
    for cid in ("lr0.1_it5", "lr0.1_it10"):
        p = g["grid"] / cid / "validation_source_line.npy"
        a = np.load(p)
        a[[0, 1]] = a[[1, 0]]
        np.save(p, a)


SELECT_TAMPERS = [(_change_fixed_params, "fitted with configuration"), (_foreign_table, "fitted on table"),
                  (_missing_fit, "missing"), (_foreign_fit, "not in this configuration"),
                  (_recorded_params_edited, "recorded parameters differ"),
                  (_effective_params_edited, "saved pipeline parameters differ"),
                  (_scores_tampered, "does not reproduce"), (_row_order_tampered, "does not reproduce")]


@pytest.mark.parametrize("tamper,msg", SELECT_TAMPERS, ids=[t.__name__ for t, _ in SELECT_TAMPERS])
def test_select_rejects_and_keeps_an_existing_valid_result(grid, tamper, msg):
    out = grid["tmp"] / "hgb_results.json"
    _select(grid, out)                       # a valid result already exists
    keep = _sha(out)
    tamper(grid)
    with pytest.raises(SelectionError) as e:
        _select(grid, out)
    assert msg in str(e.value)
    assert _sha(out) == keep and not (grid["tmp"] / ".hgb_results.json.tmp").exists()


def _as_old_select_would_record(g, out_json):
    """Emulate the reviewed bug: the grid was fitted with config v1, the config was then changed, and the
    old `select` wrote the NEW config hash into its results."""
    _change_fixed_params(g)
    new_sha = _sha(g["cfg"])
    _edit_json(out_json, lambda d: d.update(config_sha256=new_sha))


FREEZE_TAMPERS = {
    "config_changed_after_fit": (_as_old_select_would_record, "fitted with this configuration"),
    "effective_params": (lambda g, o: _effective_params_edited(g), "effective parameters"),
    "recorded_params": (lambda g, o: _recorded_params_edited(g), "recorded parameters"),
    "metrics_table": (lambda g, o: _edit_json(g["grid"] / "lr0.1_it10" / "metrics.json",
                                              lambda d: d["table_read"].update(table_sha256_as_read="0" * 64))
                      or _edit_json(g["grid"] / "lr0.1_it5" / "metrics.json",
                                    lambda d: d["table_read"].update(table_sha256_as_read="0" * 64)),
                      "fitted on this table"),
}


@pytest.mark.parametrize("case", list(FREEZE_TAMPERS))
def test_freeze_rejects_unbound_hgb_artifacts(grid, case):
    g = grid
    out_json = g["tmp"] / "hgb_results.json"
    hres = _select(g, out_json)
    tamper, msg = FREEZE_TAMPERS[case]
    tamper(g, out_json)
    with pytest.raises(fe.FreezeError) as e:
        fe.freeze(_spec(g, hres, out_json), g["tmp"] / "final")
    assert msg in str(e.value)
    assert not (g["tmp"] / "final" / "freeze_manifest.json").exists()


def test_freeze_still_accepts_a_coherent_run(grid):
    hres = _select(grid)
    m = fe.freeze(_spec(grid, hres, grid["tmp"] / "hgb_results.json"), grid["tmp"] / "final")
    assert m["status"].startswith("FROZEN")
    sidecar = (grid["tmp"] / "final" / "freeze_manifest.json.sha256").read_text().split()[0]
    assert sidecar == _sha(grid["tmp"] / "final" / "freeze_manifest.json")


# ======================================================================= C. partial runs

def test_failed_fit_keeps_the_previous_result_of_that_configuration(grid, monkeypatch):
    g = grid
    final = g["grid"] / "lr0.1_it5"
    keep = snapshot(final)

    def boom(*a, **k):
        raise OSError("disk full (simulated)")
    # the interrupted run produces DIFFERENT scores, so a half-updated set would be visible
    from sklearn.pipeline import Pipeline
    real_df = Pipeline.decision_function
    monkeypatch.setattr(Pipeline, "decision_function", lambda self, X: real_df(self, X) + 1.0)
    monkeypatch.setattr(joblib, "dump", boom)
    with pytest.raises(OSError):
        fit_one(str(g["cfg"]), 0.1, 5, str(g["grid"]))
    assert snapshot(final) == keep                      # untouched, still complete
    assert not (g["grid"] / ".lr0.1_it5.old").exists()
    monkeypatch.undo()
    fit_one(str(g["cfg"]), 0.1, 5, str(g["grid"]))      # a later successful run replaces it cleanly
    assert sorted(p.name for p in final.iterdir()) == sorted(
        ["metrics.json", "pipeline.joblib", "validation_scores.npy", "validation_source_line.npy"])
    assert not (g["grid"] / ".lr0.1_it5.partial").exists() and not (g["grid"] / ".lr0.1_it5.old").exists()
    _select(g)                                           # and the grid is still accepted


def test_marker_scope_is_one_output_folder(grid):
    """Documents the scope honestly: a second scoring into the SAME folder is refused; another folder is
    not protected by the marker (protocol, not code, keeps the test one-time)."""
    g = grid
    hres = _select(g)
    fe.freeze(_spec(g, hres, g["tmp"] / "hgb_results.json"), g["tmp"] / "final")
    man = g["tmp"] / "final" / "freeze_manifest.json"
    fe.score_test(man, g["tmp"] / "final", n_boot=0)
    with pytest.raises(fe.RepeatError):
        fe.score_test(man, g["tmp"] / "final", n_boot=0)
    assert "OUTPUT folder" in fe.__doc__ and "does not stop a deliberate repetition" in fe.__doc__


# ======================================================================= D. final-score staging (2nd review)

@pytest.mark.parametrize("folder", [".test_scores.partial", "test_scores"])
@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_score_test_never_writes_through_preexisting_array_files(grid, monkeypatch, folder, link):
    """A pre-existing staging/result folder holding a link to an input must be refused before the marker
    is created and before any row is read or scored; the input stays byte-identical."""
    g = grid
    hres = _select(g)
    fe.freeze(_spec(g, hres, g["tmp"] / "hgb_results.json"), g["tmp"] / "final")
    out = g["tmp"] / "out2"
    (out / folder).mkdir(parents=True)
    victim = out / folder / "score_hgb.npy"
    if link == "symlink":
        victim.symlink_to(g["cfg"])
    else:
        os.link(g["cfg"], victim)
    before = _sha(g["cfg"])

    from sklearn.pipeline import Pipeline

    def no_scoring(*a, **k):
        raise AssertionError("test rows were read or scored despite the refusal")
    monkeypatch.setattr(fe, "read_partitions", no_scoring)
    monkeypatch.setattr(Pipeline, "decision_function", no_scoring)
    with pytest.raises(OutputCollisionError):
        fe.score_test(g["tmp"] / "final" / "freeze_manifest.json", out, n_boot=0)
    assert _sha(g["cfg"]) == before
    assert not (out / fe.MARKER).exists()
    assert victim.exists() or victim.is_symlink()          # nothing pre-existing was deleted
    monkeypatch.undo()
    r = fe.score_test(g["tmp"] / "final" / "freeze_manifest.json", g["tmp"] / "out3", n_boot=0)  # normal flow
    assert r["status"].startswith("COMPLETED") and _sha(g["cfg"]) == before
    assert sorted(p.stem for p in (g["tmp"] / "out3" / "test_scores").iterdir()) == sorted(fe.TEST_ARRAYS)


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_atomic_json_writer_never_writes_through_a_preexisting_temporary(tmp_path, link):
    from fni.safety import tmp_json, write_json_atomic
    victim = tmp_path / "input.json"
    victim.write_text('{"keep": true}\n')
    target = tmp_path / "result.json"
    tmp = tmp_json(target)
    tmp.symlink_to(victim) if link == "symlink" else os.link(victim, tmp)
    with pytest.raises(OutputCollisionError):
        write_json_atomic(target, {"overwritten": True})
    assert victim.read_text() == '{"keep": true}\n' and not target.exists()
