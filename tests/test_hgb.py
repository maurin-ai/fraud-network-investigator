"""HGB comparison flow: frozen config, native categoricals, tie-break, exact scores, no test rows."""

import json
from pathlib import Path

import numpy as np
import pytest

from fni.baseline import run_baseline
from fni.hgb import choose_best, fit_one, load_config, make_pipeline, select
from tests.test_baseline import _fake_table


# Versioned, byte-identical copy of the frozen outputs/ibm-hi-small/hgb/config.json (the outputs/
# directory is git-ignored), so these tests run from a clean checkout without the IBM files.
FROZEN_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "hgb_hi_small_v1.json"
REAL_CONFIG = Path(__file__).resolve().parents[1] / "outputs/ibm-hi-small/hgb/config.json"


@pytest.mark.skipif(not REAL_CONFIG.exists(), reason="frozen HGB run not present (clean checkout)")
def test_config_fixture_is_identical_to_frozen_config():
    assert FROZEN_CONFIG.read_bytes() == REAL_CONFIG.read_bytes()


def _config(tmp_path, table, sha, frozen=True):
    cfg = json.loads(FROZEN_CONFIG.read_text())
    cfg["frozen_before_any_hgb_fit"] = frozen
    cfg["table"] = {"path": str(table), "sha256": sha}
    cfg["grid"] = {"learning_rate": [0.1], "max_iter": [5, 10]}
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))
    return p


@pytest.fixture
def setup(tmp_path):
    table, man, _ = _fake_table(tmp_path)
    sha = json.loads(man.read_text())["output"]["sha256"]
    return tmp_path, table, man, _config(tmp_path, table, sha)


def test_config_must_be_frozen(tmp_path):
    table, man, _ = _fake_table(tmp_path)
    p = _config(tmp_path, table, "x", frozen=False)
    with pytest.raises(ValueError, match="frozen"):
        load_config(p)


def test_grid_is_not_extended(setup):
    _, _, _, cfgp = setup
    cfg, _ = load_config(cfgp)
    with pytest.raises(ValueError, match="frozen grid"):
        make_pipeline(cfg, 0.2, 5)
    hgb = make_pipeline(cfg, 0.1, 5)[-1]
    assert hgb.class_weight == "balanced" and hgb.early_stopping is False
    assert hgb.random_state == 20261130 and hgb.categorical_features == [0, 1, 2]


def test_tie_break_rule():
    rows = [{"validation_average_precision": 0.5, "max_iter": 800, "learning_rate": 0.05},
            {"validation_average_precision": 0.5, "max_iter": 400, "learning_rate": 0.1},
            {"validation_average_precision": 0.5, "max_iter": 400, "learning_rate": 0.05},
            {"validation_average_precision": 0.4, "max_iter": 200, "learning_rate": 0.05}]
    b = choose_best(rows)
    assert (b["max_iter"], b["learning_rate"]) == (400, 0.05)


def test_fit_one_uses_train_vocabulary_and_exact_scores(setup):
    tmp, _, _, cfgp = setup
    r = fit_one(str(cfgp), 0.1, 5, str(tmp / "grid"))
    assert r["unknown_categories_in_validation"]["payment_format"] == ["Bitcoin"]
    assert "Bitcoin" not in r["categories_from_train_fit"]["payment_format"]
    assert r["test_rows_scored"] == 0 and r["table_read"]["rows_dropped_while_reading"] == {"test": 800, "tail": 800}
    s = np.load(tmp / "grid" / "lr0.1_it5" / "validation_scores.npy")
    assert s.dtype == np.float64 and len(s) == r["validation_rows"]


def test_select_end_to_end_reproduces_scores_and_alerts(setup):
    tmp, table, man, cfgp = setup
    run_baseline(str(table), str(man), str(tmp / "lr"), str(tmp / "lrmodel"), n_boot=5, secondary=False)
    for it in (5, 10):
        fit_one(str(cfgp), 0.1, it, str(tmp / "grid"))
    r = select(str(cfgp), str(tmp / "grid"), str(tmp / "lr"), str(tmp / "lrmodel" / "pipeline.joblib"),
               str(tmp / "hgb_results.json"), str(tmp / "nolog.jsonl"), n_boot=5)
    v = r["verification"]
    assert v["scores_bitwise_equal"] and v["row_order_matches"]
    assert v["alerts_reproduced"] == v["alerts_expected"] == r["operating_point_validation"]["alerts"]
    assert r["comparison"]["logistic"]["alerts_recomputed_from_pipeline"] == \
        r["comparison"]["logistic"]["operating_point"]["alerts"]
    assert r["test_rows_scored"] == 0 and len(r["grid"]) == 2
    assert "paired" in r["comparison"]["ap_difference_hgb_minus_logistic"]["method"]
