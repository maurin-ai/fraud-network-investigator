"""Modeling base: external sort, leakage rules of the feature table, partitions."""

import csv
import random
from pathlib import Path

import pytest

from fni.__main__ import main
from fni.modeling import FEATURES, TARGET, build_features, external_sort, partition_bounds, partition_of
from fni.schema import IBM_HEADER

HEADER = ",".join(IBM_HEADER)
NO_SPLIT = {"validation_start": None, "test_start": None, "tail_start": None}


def row(minute, src="A", dst="B", label=0, amt="10.00"):
    return f"2022/09/01 00:{minute:02d},1,{src},2,{dst},{amt},Euro,{amt},Euro,ACH,{label}"


def _write(p: Path, rows) -> Path:
    p.write_text("\n".join([HEADER, *rows]) + "\n")
    return p


def _table(tmp_path, rows, name="t"):
    src = _write(tmp_path / f"{name}.csv", rows)
    srt = tmp_path / f"{name}_sorted.csv"
    lm = tmp_path / f"{name}_sorted.linemap.csv"
    external_sort(src, srt, lm, chunk_rows=3)
    out = tmp_path / f"{name}_features.csv"
    build_features(srt, lm, out, NO_SPLIT)
    with open(out) as fh:
        return list(csv.DictReader(fh))


def test_external_sort_orders_stably_and_copies_lines_verbatim(tmp_path):
    rows = [row(m, src=f"S{i}") for i, m in enumerate([5, 1, 3, 1, 9, 0, 3, 7])]
    src = _write(tmp_path / "s.csv", rows)
    stats = external_sort(src, tmp_path / "o.csv", tmp_path / "o.linemap.csv", chunk_rows=3)
    out = (tmp_path / "o.csv").read_text().splitlines()
    assert out[0] == HEADER and sorted(out[1:]) == sorted(rows)
    keys = [line[:16] for line in out[1:]]
    assert keys == sorted(keys)
    with open(tmp_path / "o.linemap.csv") as fh:
        mp = list(csv.DictReader(fh))
    src_lines = src.read_text().splitlines()
    for r in mp:
        assert out[int(r["sorted_line"]) - 1] == src_lines[int(r["source_line"]) - 1]
    tie = [int(r["source_line"]) for r in mp if out[int(r["sorted_line"]) - 1][:16].endswith("00:01")]
    assert tie == sorted(tie)  # equal timestamps keep source order
    assert stats["rows"] == 8 and stats["chunks"] == 3
    assert stats["adjacent_inversions"] == 3  # 5>1, 3>1, 9>0


def test_same_minute_rows_do_not_see_each_other(tmp_path):
    t = _table(tmp_path, [row(1), row(1), row(2)])
    assert [r["pair_prev_tx"] for r in t] == ["0", "0", "2"]
    assert [r["src_out_tx"] for r in t] == ["0", "0", "2"]
    assert [r["src_is_new"] for r in t] == ["1", "1", "0"]
    assert t[2]["src_min_since_last_out"] == "1"


def test_features_never_depend_on_future_rows(tmp_path):
    reverse = "2022/09/01 00:02,2,B,1,A,10.00,Euro,10.00,Euro,ACH,0"  # 2:B -> 1:A
    base = [row(1), reverse, row(3)]
    t1 = _table(tmp_path, base, "a")
    t2 = _table(tmp_path, base + [row(4), row(5, "C", "A", label=1)], "b")
    for r1, r2 in zip(t1, t2):
        assert {k: r1[k] for k in FEATURES} == {k: r2[k] for k in FEATURES}
    assert t2[2]["reverse_pair_prev_tx"] == "1"


def test_features_never_depend_on_labels(tmp_path):
    rng = random.Random(0)
    rows = [row(rng.randrange(20), rng.choice("ABCD"), rng.choice("ABCD")) for _ in range(60)]
    flipped = [r[:-1] + ("1" if r[-1] == "0" else "0") for r in rows]
    t1, t2 = _table(tmp_path, rows, "x"), _table(tmp_path, flipped, "y")
    assert [{k: r[k] for k in FEATURES} for r in t1] == [{k: r[k] for k in FEATURES} for r in t2]
    assert [r[TARGET] for r in t1] != [r[TARGET] for r in t2]
    assert TARGET not in FEATURES and not any("label" in f or "laund" in f for f in FEATURES)


def test_partition_bounds_whole_minutes_and_tail():
    pm = [["2022-09-01 00:00", 60, 0], ["2022-09-01 00:01", 20, 0], ["2022-09-01 00:02", 20, 5],
          ["2022-09-11 00:00", 3, 3]]
    b = partition_bounds(pm, (0.6, 0.2, 0.2), "2022-09-11 00:00")
    assert b["validation_start"] == "2022-09-01 00:01" and b["test_start"] == "2022-09-01 00:02"
    assert partition_of("2022-09-11 00:00", b) == "tail"
    assert partition_bounds([[m, n, 0] for m, n, _ in pm], (0.6, 0.2, 0.2), "2022-09-11 00:00") == b


def test_cli_sort_and_features_refuse_to_overwrite_inputs(tmp_path):
    src = _write(tmp_path / "s.csv", [row(1), row(0)])
    assert main(["sort-file", str(src), "--out-csv", str(src)]) == 2
    assert main(["sort-file", str(src), "--out-csv", str(tmp_path / "srt.csv")]) == 0
    prof = tmp_path / "prof"
    assert main(["profile", str(src), "--out", str(prof)]) == 0
    assert main(["build-features", str(tmp_path / "srt.csv"), "--profile", str(prof),
                 "--out-csv", str(tmp_path / "srt.csv")]) == 2
    assert main(["build-features", str(tmp_path / "srt.csv"), "--profile", str(prof),
                 "--out-csv", str(tmp_path / "f.csv")]) == 0
    with pytest.raises(Exception):
        # a profile of a different file is refused
        other = _write(tmp_path / "o.csv", [row(3)])
        main(["profile", str(other), "--out", str(tmp_path / "p2")])
        from fni.modeling_cli import features_command
        features_command(str(tmp_path / "srt.csv"), str(tmp_path / "p2"), str(tmp_path / "g.csv"),
                         (0.6, 0.2, 0.2), None)


# ---------------- regressions found in review (delivery: baseline) ----------------

from fni.modeling import IntegrityError  # noqa: E402
from fni.modeling_cli import features_command, sort_command  # noqa: E402


def test_self_transfer_is_not_a_counterparty(tmp_path):
    # self-transfer 1:A -> 1:A (twice), then a transfer to another account 2:B
    # the true self-transfer (1:A -> 1:A) adds no counterparty, keeps tx and pair counts
    rows2 = ["2022/09/01 00:01,1,A,1,A,1.00,Euro,1.00,Euro,ACH,0",
             "2022/09/01 00:02,1,A,1,A,1.00,Euro,1.00,Euro,ACH,0",
             "2022/09/01 00:03,1,A,2,B,1.00,Euro,1.00,Euro,ACH,0"]
    t2 = _table(tmp_path, rows2, "self")
    last = t2[2]
    assert last["src_out_tx"] == "2" and last["src_in_tx"] == "2"
    assert last["src_out_cp"] == "0" and last["src_in_cp"] == "0"
    assert t2[1]["pair_prev_tx"] == "1"  # pair (A,A) history still counted


def _sorted(tmp_path, rows):
    src = _write(tmp_path / "s.csv", rows)
    srt = tmp_path / "srt.csv"
    sort_command(str(src), str(srt), 3)
    prof = tmp_path / "prof"
    assert main(["profile", str(src), "--out", str(prof)]) == 0
    return srt, srt.with_suffix(".linemap.csv"), prof


BASE_ROWS = [row(m, s, d) for m, s, d in [(3, "A", "B"), (1, "B", "C"), (2, "C", "A"), (1, "A", "C")]]


def _run(srt, prof, out):
    return features_command(str(srt), str(prof), str(out), (0.6, 0.2, 0.2), None)


def test_features_manifest_records_hashes_actually_read(tmp_path):
    srt, lm, prof = _sorted(tmp_path, BASE_ROWS)
    m = _run(srt, prof, tmp_path / "f.csv")
    import hashlib
    assert m["stats"]["inputs_as_read"]["sorted_csv_sha256"] == hashlib.sha256(srt.read_bytes()).hexdigest()
    assert m["linemap_sha256"] == hashlib.sha256(lm.read_bytes()).hexdigest()
    assert m["output"]["sha256"] == hashlib.sha256((tmp_path / "f.csv").read_bytes()).hexdigest()


@pytest.mark.parametrize("damage", ["sorted_edited", "linemap_edited"])
def test_tampered_inputs_are_refused_and_nothing_published(tmp_path, damage):
    srt, lm, prof = _sorted(tmp_path, BASE_ROWS)
    target = srt if damage == "sorted_edited" else lm
    target.write_text(target.read_text().replace("10.00", "10.01") if damage == "sorted_edited"
                      else target.read_text() + "")
    if damage == "linemap_edited":
        lines = lm.read_text().splitlines()
        lines[1], lines[2] = lines[1].split(",")[0] + "," + lines[2].split(",")[1], \
            lines[2].split(",")[0] + "," + lines[1].split(",")[1]
        lm.write_text("\n".join(lines) + "\n")
    with pytest.raises(IntegrityError):
        _run(srt, prof, tmp_path / "f.csv")
    assert not (tmp_path / "f.csv").exists()
    assert not list(tmp_path.glob(".f.csv.*.tmp"))


@pytest.mark.parametrize("case", ["map_shorter", "map_longer", "misaligned", "out_of_order", "dup_source"])
def test_build_refuses_inconsistent_files(tmp_path, case):
    srt, lm, _ = _sorted(tmp_path, BASE_ROWS)
    m = lm.read_text().splitlines()
    s = srt.read_text().splitlines()
    if case == "map_shorter":
        m = m[:-1]
    elif case == "map_longer":
        m = m + [f"{len(s) + 1},99"]
    elif case == "misaligned":
        m[1] = "3," + m[1].split(",")[1]
    elif case == "out_of_order":
        s[1], s[-1] = s[-1], s[1]
    elif case == "dup_source":
        m[2] = m[2].split(",")[0] + "," + m[1].split(",")[1]
    lm.write_text("\n".join(m) + "\n")
    srt.write_text("\n".join(s) + "\n")
    out = tmp_path / "f.csv"
    out.write_text("previous good table\n")  # an older artifact must survive a failed run
    with pytest.raises(IntegrityError):
        build_features(srt, lm, out, NO_SPLIT)
    assert out.read_text() == "previous good table\n"
    assert not list(tmp_path.glob(".f.csv.*.tmp"))
