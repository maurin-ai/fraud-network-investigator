"""Explorer v1: score/source_line mapping, causal context, label-free selection, pagination, limits."""

import json
import sqlite3
import threading
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fni.explorer import api
from fni.explorer.index import INDEXES, SCHEMA
from fni.modeling import FEATURES

ROOT = Path(__file__).resolve().parents[1]
REAL_DB = ROOT / "data/interim/ibm/explorer.sqlite"


def _db(tmp_path, txs, labels=None, name="x.sqlite"):
    """txs: (line, minute, src, dst, amount, ccy[, recv_ccy]) -> small explorer DB, all rows scored (test)."""
    p = tmp_path / name
    con = sqlite3.connect(p)
    con.executescript(SCHEMA)
    for t in txs:
        line, minute, src, dst, amt, ccy = t[:6]
        rccy = t[6] if len(t) > 6 else ccy
        ts = f"2022-09-01 {minute // 60:02d}:{minute % 60:02d}"
        con.execute("INSERT INTO tx VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (line, minute, ts, src, dst, amt, ccy, amt, rccy, "ACH", "test"))
        score = float(1000 - line)  # deterministic, unrelated to labels
        con.execute(f"INSERT INTO scored VALUES ({','.join('?' * 17)})",
                    (line, "test", minute, ts, src, dst, amt, ccy, amt, rccy, "ACH", score / 2, score,
                     int(line % 2 == 0), 0, int(line % 3 == 0), 0))
        con.execute(f"INSERT INTO features VALUES ({','.join('?' * (1 + len(FEATURES)))})",
                    (line, *["0"] * len(FEATURES)))
        con.execute("INSERT INTO labels VALUES (?,?)", (line, (labels or {}).get(line, 0)))
    con.executescript(INDEXES)
    con.commit()
    con.close()
    return p


BASE = [  # (line, minute, src, dst, amount, ccy)
    (2, 1, "1:A", "1:B", "10.00", "Euro"),
    (3, 2, "1:A", "1:A", "5.00", "Euro"),          # self-transfer
    (4, 3, "1:C", "1:A", "7.00", "US Dollar"),
    (5, 3, "1:A", "1:B", "10.00", "Euro"),         # repeated A->B
    (6, 4, "1:B", "1:A", "1.00", "Euro"),          # reverse direction
    (7, 5, "1:A", "1:D", "2.00", "Euro"),          # EVENT (minute 5)
    (8, 5, "1:D", "1:A", "3.00", "Euro"),          # same minute as event -> must be excluded
    (9, 5, "1:A", "1:E", "4.00", "Euro"),          # same minute -> excluded
    (10, 6, "1:A", "1:B", "9.00", "Euro"),         # future -> excluded
    (11, 2, "1:D", "1:F", "8.00", "Yuan"),         # earlier, payee D's history
]


def test_context_is_strictly_earlier_and_keeps_direction_self_and_repeats(tmp_path):
    db = _db(tmp_path, BASE)
    c = api.case(db, 7)["context"]
    lines = [e["source_line"] for e in c["edges"]]
    assert lines[0] == 7 and c["edges"][0]["role"] == "event"
    assert set(lines[1:]) == {2, 3, 4, 5, 6, 11}            # no same-minute (8, 9), no future (10)
    assert all(e["minute"] < 5 for e in c["edges"][1:])
    by = {e["source_line"]: (e["src"], e["dst"]) for e in c["edges"]}
    assert by[3] == ("1:A", "1:A") and by[6] == ("1:B", "1:A")  # self-transfer and direction kept
    assert [e for e in c["edges"] if (e["src"], e["dst"]) == ("1:A", "1:B")].__len__() == 2  # repeats kept
    assert c["counts"]["hop1_history_total"] == 6 and c["counts"]["hop1_history_omitted"] == 0


def test_summary_never_adds_currencies(tmp_path):
    db = _db(tmp_path, BASE)
    s = api.case(db, 7)["context"]["summary_of_shown_history"]["1:A"]
    assert s["received_by_receiving_currency"] == {"Euro": {"transfers": 2, "total": 6.0},
                                                   "US Dollar": {"transfers": 1, "total": 7.0}}


def test_limits_and_omission_counts(tmp_path):
    txs = [(i, i, "1:A", f"1:N{i}", "1.00", "Euro") for i in range(2, 102)] + [(200, 500, "1:A", "1:Z", "1.00", "Euro")]
    db = _db(tmp_path, txs)
    c = api.case(db, 200, max_edges=10, max_nodes=50)["context"]
    assert c["counts"]["history_edges_shown"] == 10 and c["counts"]["hop1_history_total"] == 100
    assert c["counts"]["hop1_history_omitted"] == 90
    assert [e["source_line"] for e in c["edges"][1:]] == list(range(101, 91, -1))  # most recent first
    c = api.case(db, 200, max_edges=100, max_nodes=5)["context"]
    assert len(c["nodes"]) <= 5 and c["counts"]["edges_skipped_by_node_budget"] > 0
    c2 = api.case(db, 200, hops=2, max_edges=15, max_nodes=8)["context"]
    assert c2["counts"]["history_edges_shown"] <= 15 and len(c2["nodes"]) <= 8
    assert c2["counts"]["hop1_history_shown"] <= 10  # hop 2 keeps 1/3 of the edge budget


def test_selection_and_listing_never_depend_on_labels(tmp_path):
    db0 = _db(tmp_path, BASE, labels={}, name="a.sqlite")
    db1 = _db(tmp_path, BASE, labels={l: 1 for l, *_ in BASE}, name="b.sqlite")
    for sort in api.SORTS:
        a = api.alerts(api.connect(db0), "test", sort, page_size=3, page=2)
        b = api.alerts(api.connect(db1), "test", sort, page_size=3, page=2)
        assert a == b
    assert api.case(db0, 7)["context"] == api.case(db1, 7)["context"]
    con = api.connect(db0)
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("SELECT COUNT(*) FROM labels").fetchall()
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("SELECT s.source_line FROM scored s JOIN labels USING(source_line)").fetchall()
    hidden = api.case(db1, 7)
    assert hidden["simulator_label"] == {"revealed": False}
    shown = api.case(db1, 7, reveal_labels=True)
    assert shown["simulator_label"]["event_label"] == 1 and shown["context"] == hidden["context"]


def test_pagination(tmp_path):
    db = _db(tmp_path, [(i, i, "1:A", "1:B", "1.00", "Euro") for i in range(2, 125)])
    con = api.connect(db)
    r = api.alerts(con, "test", "score_hgb_desc", page=1, page_size=50)
    assert r["total"] == 123 and r["pages"] == 3 and len(r["rows"]) == 50
    last = api.alerts(con, "test", "score_hgb_desc", page=3, page_size=50)
    assert len(last["rows"]) == 23
    seen = [x["source_line"] for p in (1, 2, 3) for x in api.alerts(con, "test", "score_hgb_desc", page=p, page_size=50)["rows"]]
    assert sorted(seen) == list(range(2, 125)) and len(set(seen)) == 123  # no gaps, no repeats
    # v1.1: out-of-range paging is rejected (HTTP 400), no longer silently clamped
    assert api.alerts(con, "test", page_size=api.MAX_PAGE_SIZE)["page_size"] == api.MAX_PAGE_SIZE
    with pytest.raises(ValueError):
        api.alerts(con, "test", page_size=10_000)
    assert api.alerts(con, "test", decision="hgb_primary")["total"] == sum(1 for i in range(2, 125) if i % 3 == 0)
    with pytest.raises(ValueError):
        api.alerts(con, "train")  # unscored partitions are not listed
    with pytest.raises(ValueError):
        api.alerts(con, "test", sort="label")


# ------------------------------------------------------------ real frozen artifacts (integration)

real = pytest.mark.skipif(not REAL_DB.exists(), reason="explorer index not built")


@real
def test_real_scores_map_to_saved_arrays_and_source_lines():
    con = api.connect(REAL_DB)
    d = ROOT / "outputs/ibm-hi-small/final_eval/test_scores"
    lines = np.load(d / "source_line.npy")
    hg, lr = np.load(d / "score_hgb.npy"), np.load(d / "score_logreg.npy")
    dec = np.load(d / "decision_hgb_primary.npy")
    rng = np.random.default_rng(0)
    for i in rng.choice(len(lines), 300, replace=False):
        r = con.execute("SELECT * FROM scored WHERE source_line = ?", (int(lines[i]),)).fetchone()
        assert r["partition"] == "test"
        assert r["score_hgb"] == float(hg[i]) and r["score_lr"] == float(lr[i])  # exact
        assert r["hgb_primary"] == int(dec[i])
    vl = np.load(ROOT / "models/hgb_v1/lr0.1_it800/validation_source_line.npy")
    vh = np.load(ROOT / "models/hgb_v1/lr0.1_it800/validation_scores.npy")
    for i in rng.choice(len(vl), 300, replace=False):
        r = con.execute("SELECT partition, score_hgb FROM scored WHERE source_line = ?", (int(vl[i]),)).fetchone()
        assert r["partition"] == "validation" and r["score_hgb"] == float(vh[i])


@real
def test_real_rows_match_original_file_lines():
    con = api.connect(REAL_DB)
    rows = con.execute("SELECT * FROM scored WHERE source_line % 9973 = 11 LIMIT 200").fetchall()
    want = {r["source_line"]: r for r in rows}
    found = 0
    with open(ROOT / "data/raw/ibm/HI-Small_Trans.csv", encoding="utf-8") as fh:
        for n, line in enumerate(fh, start=1):
            if n in want:
                c = line.rstrip("\n").split(",")
                r = want[n]
                assert c[0].replace("/", "-") == r["ts"]
                assert f"{c[1]}:{c[2]}" == r["src"] and f"{c[3]}:{c[4]}" == r["dst"]
                assert (c[7], c[8], c[5], c[6], c[9]) == (r["amount_paid"], r["pay_ccy"], r["amount_received"],
                                                          r["recv_ccy"], r["fmt"])
                found += 1
    assert found == len(want) > 0


@real
def test_real_server_endpoints_and_labels_hidden_by_default():
    from http.server import ThreadingHTTPServer
    from fni.explorer.server import make_handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(str(REAL_DB), str(ROOT)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        get = lambda p: json.loads(urllib.request.urlopen(base + p).read())
        ov = get("/api/overview")
        assert ov["models"]["hgb"]["test_ap"] > ov["models"]["logistic"]["test_ap"]
        al = get("/api/alerts?partition=test&page_size=5")
        assert len(al["rows"]) == 5 and "label" not in json.dumps(al["rows"])
        c = get(f"/api/case/{al['rows'][0]['source_line']}")
        assert c["simulator_label"] == {"revealed": False} and c["figure"]["data"]
        assert all(e["minute"] < c["transaction"]["minute"] for e in c["context"]["edges"][1:])
        html = urllib.request.urlopen(base + "/").read().decode()
        assert "not probabilities" in html
    finally:
        httpd.shutdown()
