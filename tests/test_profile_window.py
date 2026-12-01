"""Streaming profile and whole-minute window extraction (prepared for IBM HI-Small)."""

import csv
import json
from pathlib import Path

from fni.__main__ import main
from fni.ingest import load_transactions
from fni.profile import _DupTracker, choose_window, profile_file
from fni.schema import IBM_HEADER

ROOT = Path(__file__).resolve().parents[1]
SYN = ROOT / "data" / "synthetic" / "fni-synthetic-v1_trans.csv"
HEADER = ",".join(IBM_HEADER)


def _csv(p: Path, *rows: str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join([HEADER, *rows]) + "\n")
    return p


def test_profile_counts_match_full_ingest():
    prof = profile_file(SYN)
    full = load_transactions(SYN)
    rep = full.report()
    assert prof["rows_read"] == rep["rows_read"] and prof["accepted"] == rep["accepted"]
    assert prof["rejection_reasons"] == rep["rejection_reasons"]
    assert prof["warnings"]["exact_duplicate_row"] == rep["exact_duplicate_rows_kept"]
    assert prof["exact_duplicates_count_is_exact"] is True
    assert prof["label_1"] == sum(t.label == 1 for t in full.accepted)
    assert sum(sum(d.values()) for d in prof["per_day"].values()) == prof["accepted"]
    assert sum(n for _, n, _ in prof["per_minute"]) == prof["accepted"]


def test_profile_detects_out_of_order_rows(tmp_path):
    p = _csv(tmp_path / "t.csv",
             "2022/09/01 00:10,1,A,2,B,1,Euro,1,Euro,ACH,0",
             "2022/09/01 00:12,1,A,2,B,1,Euro,1,Euro,ACH,0",
             "2022/09/01 00:05,1,A,2,B,1,Euro,1,Euro,ACH,1")  # 7 minutes back
    o = profile_file(p)["order"]
    assert o["is_non_decreasing"] is False
    assert o["rows_earlier_than_a_previous_row"] == 1
    assert o["max_backward_jump_minutes"] == 7 and o["first_out_of_order_line"] == 4
    assert o["adjacent_inversions"] == 1


def test_duplicate_tracker_flags_when_minute_was_forgotten():
    from datetime import datetime, timedelta
    d = _DupTracker(horizon_minutes=1)
    t0 = datetime(2022, 9, 1)
    for i in range(10):
        d.add(t0 + timedelta(minutes=i), ["x", str(i)])
    assert d.exact
    d.add(t0, ["x", "0"])  # arrives after its minute was closed
    assert d.exact is False


def test_window_keeps_whole_minutes_and_ignores_labels():
    pm = [["2022-09-01 00:00", 40, 0], ["2022-09-01 00:01", 50, 9], ["2022-09-01 00:02", 30, 0]]
    w = choose_window(pm, 100)
    assert w["rows_expected"] == 90 and w["end_exclusive"] == "2022-09-01 00:02"
    pm_flipped = [[m, n, 0] for m, n, _ in pm]
    assert choose_window(pm_flipped, 100) == w  # labels never move the boundary


def test_window_command_end_to_end(tmp_path):
    prof_dir = tmp_path / "prof"
    assert main(["profile", str(SYN), "--out", str(prof_dir)]) == 0
    dest = tmp_path / "interim" / "w.csv"
    assert main(["window", str(SYN), "--out-csv", str(dest), "--max-rows", "100",
                 "--profile", str(prof_dir)]) == 0
    man = json.loads(dest.with_suffix(".window.json").read_text())
    r = load_transactions(dest)
    end = man["window"]["end_exclusive"]
    assert all(t.timestamp.strftime("%Y-%m-%d %H:%M") < end for t in r.accepted)
    assert len(r.accepted) == man["window"]["rows_expected"] == 100
    # every window line maps back to an identical source line
    src_lines = SYN.read_text().splitlines()
    win_lines = dest.read_text().splitlines()
    with open(dest.with_suffix(".linemap.csv")) as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == man["copy"]["rows_copied"]
    for row in rows:
        assert win_lines[int(row["window_line"]) - 1] == src_lines[int(row["source_line"]) - 1]


def test_window_refuses_to_overwrite_source(tmp_path):
    src = _csv(tmp_path / "w.csv", "2022/09/01 00:10,1,A,2,B,1,Euro,1,Euro,ACH,0")
    before = src.read_bytes()
    assert main(["window", str(src), "--out-csv", str(src), "--max-rows", "10"]) == 2
    assert src.read_bytes() == before


def test_profile_refuses_stale_profile(tmp_path):
    prof_dir = tmp_path / "prof"
    assert main(["profile", str(SYN), "--out", str(prof_dir)]) == 0
    other = _csv(tmp_path / "other.csv", "2022/09/01 00:10,1,A,2,B,1,Euro,1,Euro,ACH,0")
    assert main(["window", str(other), "--out-csv", str(tmp_path / "x" / "w.csv"),
                 "--profile", str(prof_dir)]) == 2
