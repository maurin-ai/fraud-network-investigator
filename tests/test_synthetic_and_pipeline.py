"""Reproducibility of the synthetic dataset and an end-to-end run."""

import hashlib
import json
from pathlib import Path

from fni.ingest import load_transactions
from fni.pipeline import run
from fni.synthetic import DEFAULT_SEED, generate, write_dataset

ROOT = Path(__file__).resolve().parents[1]
COMMITTED = ROOT / "data" / "synthetic" / "fni-synthetic-v1_trans.csv"


def test_same_seed_same_bytes():
    a, ta = generate(DEFAULT_SEED)
    b, tb = generate(DEFAULT_SEED)
    assert a == b and ta == tb


def test_different_seed_different_data():
    assert generate(1)[0] != generate(2)[0]


def test_committed_sample_matches_generator():
    text, _ = generate(DEFAULT_SEED)
    assert hashlib.sha256(text.encode()).hexdigest() == \
        hashlib.sha256(COMMITTED.read_bytes()).hexdigest()


def test_ground_truth_lines_point_at_expected_rows(tmp_path):
    csv_path, truth_path = write_dataset(tmp_path)
    truth = json.loads(truth_path.read_text())
    r = load_transactions(csv_path)
    by_line = {t.line_no: t for t in r.accepted}
    # every invalid row in the manifest is rejected, and nothing else is
    assert sorted(x.line_no for x in r.rejected) == sorted(x["line_no"] for x in truth["invalid_rows"])
    # injected typologies carry label 1; benign look-alikes carry label 0
    for name, lines in truth["patterns"].items():
        expected = 0 if name.startswith("BENIGN") else 1
        assert {by_line[n].label for n in lines} == {expected}, name
    cyc = [by_line[n] for n in truth["patterns"]["CYCLE"]]
    assert [t.target for t in cyc] == [t.source for t in cyc[1:]] + [cyc[0].source]
    dup = truth["exact_duplicate"]
    lines = csv_path.read_text().splitlines()
    assert lines[dup["original_line"] - 1] == lines[dup["duplicate_line"] - 1]
    assert r.duplicate_rows == 1
    assert "NOT IBM" in truth["dataset"]


def test_end_to_end_outputs_and_provenance(tmp_path):
    csv_path, _ = write_dataset(tmp_path / "data")
    before = csv_path.read_bytes()
    m = run(str(csv_path), str(tmp_path / "out"))
    out = tmp_path / "out"
    for f in m["outputs"]:
        assert (out / f).exists(), f
    assert csv_path.read_bytes() == before  # source untouched
    html = (out / "network.html").read_text()
    assert "NOT IBM data" in html and "not predictions" in html
    for f in ("summary.json", "ingestion_report.json", "run_manifest.json"):
        prov = json.loads((out / f).read_text())["provenance"]
        assert prov["dataset"].startswith("FNI synthetic v1")
        assert prov["source_sha256"] == hashlib.sha256(before).hexdigest()
    assert m["graph"]["edges"] == json.loads((out / "summary.json").read_text())["n_transactions"]
    assert all(v["shown_nodes"] <= 30 for v in m["views"])
