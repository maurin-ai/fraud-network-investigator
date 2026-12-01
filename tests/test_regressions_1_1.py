"""Regression tests for the problems found in the review of delivery 1 (delivery 1.1)."""

import os
import tomllib
from datetime import datetime, timedelta
from importlib.metadata import metadata
from pathlib import Path

import pytest
from packaging.specifiers import SpecifierSet

from fni.__main__ import main
from fni.analysis import account_activity
from fni.graph import build_graph, counterparties, neighborhood
from fni.ingest import Transaction, load_transactions
from fni.pipeline import run
from fni.schema import IBM_HEADER
from fni.split import chronological_split, split_report

ROOT = Path(__file__).resolve().parents[1]
HEADER = ",".join(IBM_HEADER)
GOOD = "2022/09/01 00:20,1,A,2,B,10.00,Euro,10.00,Euro,ACH,0"


def _csv(path: Path, *rows: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([HEADER, *rows]) + "\n")
    return path


# ---------- 1. input files are never overwritten ----------

@pytest.mark.parametrize("cmd", ["ingest", "demo", "split"])
def test_reported_reproduction_input_named_like_an_output(tmp_path, cmd, capsys):
    # The reviewer's case: a valid CSV called rejected_rows.csv, --out = its folder.
    name = {"ingest": "rejected_rows.csv", "demo": "rejected_rows.csv", "split": "split_assignments.csv"}[cmd]
    src = _csv(tmp_path / name, GOOD)
    before = src.read_bytes()
    assert main([cmd, str(src), "--out", str(tmp_path)]) == 2
    assert src.read_bytes() == before
    assert "would overwrite input" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == [name]  # nothing else written


def test_alias_via_dotdot_and_relative_path(tmp_path, monkeypatch):
    src = _csv(tmp_path / "data" / "rejected_rows.csv", GOOD)
    before = src.read_bytes()
    monkeypatch.chdir(tmp_path)
    assert main(["ingest", "data/rejected_rows.csv", "--out", "data/../data/./"]) == 2
    assert src.read_bytes() == before


def test_alias_via_symlinked_directory(tmp_path):
    src = _csv(tmp_path / "real" / "ingestion_report.json", GOOD)
    before = src.read_bytes()
    (tmp_path / "link").symlink_to(tmp_path / "real", target_is_directory=True)
    assert main(["ingest", str(src), "--out", str(tmp_path / "link")]) == 2
    assert src.read_bytes() == before


def test_alias_via_hard_link(tmp_path):
    src = _csv(tmp_path / "in" / "t.csv", GOOD)
    (tmp_path / "out").mkdir()
    os.link(src, tmp_path / "out" / "rejected_rows.csv")  # same inode, other name
    before = src.read_bytes()
    assert main(["ingest", str(src), "--out", str(tmp_path / "out")]) == 2
    assert src.read_bytes() == before


def test_alias_via_output_symlink_to_input(tmp_path):
    src = _csv(tmp_path / "in" / "t.csv", GOOD)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "rejected_rows.csv").symlink_to(src)
    before = src.read_bytes()
    assert main(["ingest", str(src), "--out", str(tmp_path / "out")]) == 2
    assert src.read_bytes() == before


def test_alias_via_letter_case_on_case_insensitive_fs(tmp_path):
    probe = tmp_path / "CaseProbe"
    probe.write_text("x")
    if not (tmp_path / "caseprobe").exists():
        pytest.skip("file system is case-sensitive")
    src = _csv(tmp_path / "Rejected_Rows.CSV", GOOD)
    before = src.read_bytes()
    assert main(["ingest", str(src), "--out", str(tmp_path)]) == 2
    assert src.read_bytes() == before


def test_same_folder_without_name_clash_is_allowed(tmp_path):
    src = _csv(tmp_path / "transactions.csv", GOOD)
    assert main(["ingest", str(src), "--out", str(tmp_path)]) == 0
    assert (tmp_path / "ingestion_report.json").exists()


# ---------- 2. header-only and all-rejected files ----------

@pytest.mark.parametrize("rows", [(), ("bad,row", "2022/99/99 00:00,1,A,2,B,1,Euro,1,Euro,ACH,0")],
                         ids=["header_only", "all_rejected"])
def test_no_valid_transactions_produces_clear_outputs(tmp_path, rows):
    src = _csv(tmp_path / "in" / "t.csv", *rows)
    m = run(str(src), str(tmp_path / "out"))
    out = tmp_path / "out"
    assert m["graph"] == {"nodes": 0, "edges": 0, "type": m["graph"]["type"]}
    assert m["views"] == []
    html = (out / "network.html").read_text()
    assert "No valid transactions" in html
    import json
    rep = json.loads((out / "ingestion_report.json").read_text())
    assert rep["accepted"] == 0 and rep["rejected"] == len(rows)
    summ = json.loads((out / "summary.json").read_text())
    assert summ["n_transactions"] == 0 and summ["date_range"] is None
    assert summ["inconsistencies_and_limitations"][0].startswith("NO VALID TRANSACTIONS")
    assert len((out / "rejected_rows.csv").read_text().splitlines()) == 1 + len(rows)


# ---------- 3. supported Python versions match the dependencies ----------

def test_requires_python_is_not_wider_than_dependencies():
    ours = SpecifierSet(tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["requires-python"])
    deps = {d: SpecifierSet(metadata(d)["Requires-Python"] or "") for d in ("networkx", "numpy", "plotly", "scikit-learn", "scipy", "pandas")}
    for v in ("3.10.14", "3.11.9", "3.12.0", "3.13.1", "3.14.0", "3.14.1", "3.14.2"):
        if v in ours:
            assert all(v in spec for spec in deps.values()), (v, deps)
    assert "3.11.9" not in ours and "3.12.0" in ours


# ---------- 4. self-transfers and counterparties ----------

def _tx(i, src, dst, label, minute=0):
    return Transaction(f"L{i}", i, datetime(2022, 9, 1) + timedelta(minutes=minute), src[0], src[1],
                       dst[0], dst[1], 1, "Euro", 1, "Euro", "ACH", label)


def test_label1_self_transfer_counts_once():
    a, b = ("1", "A"), ("2", "B")
    txs = [_tx(2, a, a, 1), _tx(3, b, a, 1), _tx(4, a, b, 0)]
    g = build_graph(txs)
    assert g.nodes["1:A"]["n_label_1_edges"] == 2  # self-transfer once + B->A
    assert g.nodes["2:B"]["n_label_1_edges"] == 1
    assert account_activity(txs)["1:A"]["labeled_1_tx"] == 2


def test_counterparties_exclude_self_after_union():
    a, b = ("1", "A"), ("2", "B")
    g = build_graph([_tx(2, a, a, 0), _tx(3, b, a, 0)])
    # old code: succ | (pred - {n}) kept A itself via the self-loop successor
    assert counterparties(g, "1:A") == {"2:B"}


# ---------- 5. edge budget for the visualization ----------

def _busy_graph(flip=False):
    c, b, d = ("1", "C"), ("2", "B"), ("3", "D")
    txs = [_tx(i, c, b, int((i % 3 == 0) ^ flip), minute=i) for i in range(2, 102)]   # 100 parallel
    txs += [_tx(200 + i, d, c, int(flip), minute=i) for i in range(5)]
    return build_graph(txs)


def test_edge_budget_limits_only_the_view():
    g = _busy_graph()
    before = g.number_of_edges()
    sub, info = neighborhood(g, "1:C", hops=1, max_nodes=30, max_edges=10)
    assert sub.number_of_edges() == 10 and info["edge_budget_hit"]
    assert info["reachable_edges"] == 105 and info["omitted_edges"] == 95
    assert info["omitted_nodes"] == info["reachable_nodes"] - sub.number_of_nodes()
    assert g.number_of_edges() == before  # original graph untouched
    sub2, _ = neighborhood(g, "1:C", hops=1, max_nodes=30, max_edges=10)
    assert sorted(sub.edges(keys=True)) == sorted(sub2.edges(keys=True))  # deterministic


def test_edge_budget_selection_ignores_labels():
    s1, _ = neighborhood(_busy_graph(False), "1:C", hops=1, max_edges=10)
    s2, _ = neighborhood(_busy_graph(True), "1:C", hops=1, max_edges=10)
    assert sorted(s1.edges(keys=True)) == sorted(s2.edges(keys=True))


def test_html_reports_omissions(tmp_path):
    rows = [f"2022/09/01 00:{i:02d},1,C,2,B,1.00,Euro,1.00,Euro,ACH,0" for i in range(40)]
    src = _csv(tmp_path / "in" / "t.csv", *rows)
    m = run(str(src), str(tmp_path / "out"), max_edges=15)
    v = m["views"][0]
    assert v["shown_edges"] == 15 and v["omitted_edges"] == 25
    assert "Not drawn" in (tmp_path / "out" / "network.html").read_text()


# ---------- 6. chronological split ----------

def test_split_never_separates_equal_timestamps():
    a, b = ("1", "A"), ("2", "B")
    txs = [_tx(i, a, b, 0, minute=i // 4) for i in range(2, 42)]  # groups of 4 per minute
    parts = chronological_split(txs, (0.7, 0.15, 0.15))
    seen = {}
    for name, ts in parts.items():
        for t in ts:
            assert seen.setdefault(t.timestamp, name) == name
    assert sum(len(p) for p in parts.values()) == 40
    assert max(t.timestamp for t in parts["train"]) < min(t.timestamp for t in parts["validation"])


def test_split_flags_partition_without_both_classes(tmp_path):
    rows = [f"2022/09/01 00:{i:02d},1,A,2,B,1.00,Euro,1.00,Euro,ACH,{1 if i < 5 else 0}" for i in range(20)]
    r = load_transactions(_csv(tmp_path / "t.csv", *rows))
    rep, _ = split_report(r)
    assert rep["status"] == "insufficient_for_evaluation"
    assert rep["partitions"]["test"]["has_both_classes"] is False
    assert rep["partitions"]["test"]["metrics_allowed"] is False


def test_split_rejects_bad_fractions():
    with pytest.raises(ValueError):
        chronological_split([], (0.5, 0.5, 0.5))
