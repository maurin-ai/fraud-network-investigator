"""Explorer demo on FNI synthetic demonstration data: no IBM files, no model, guided cases, case report."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from fni.explorer import api
from fni.explorer.demo import DATASET_LABEL, DB_NAME, GUIDED_CASES, build_demo
from fni.explorer.report import build_report, render_html
from fni.safety import OutputCollisionError

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data/synthetic/fni-synthetic-v1_trans.csv"


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    out = tmp_path_factory.mktemp("demo")
    build_demo(out, root=ROOT)
    return out / DB_NAME


def _dump(db):
    con = sqlite3.connect(db)
    try:
        return {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in ("tx", "labels", "meta", "scored", "features")}
    finally:
        con.close()


# ------------------------------------------------------------------ startup without IBM artifacts

def test_demo_builds_and_serves_from_a_checkout_without_ibm_artifacts(tmp_path):
    clean = tmp_path / "checkout"
    shutil.copytree(ROOT / "src", clean / "src")           # code only: no data/, models/, outputs/
    assert not (clean / "outputs").exists() and not (clean / "data").exists()
    env = {**os.environ, "PYTHONPATH": str(clean / "src")}
    r = subprocess.run([sys.executable, "-m", "fni", "explorer-demo", "--build-only", "--out", "outputs/explorer-demo"],
                       cwd=clean, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    db = clean / "outputs/explorer-demo" / DB_NAME
    assert db.exists() and json.loads(r.stdout)["transactions"] == 358
    assert not (clean / "outputs/ibm-hi-small").exists() and not (clean / "models").exists()
    # the server in demo mode reads only the demo database (root has no benchmark files)
    from http.server import ThreadingHTTPServer
    from fni.explorer import server
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(str(db), str(clean)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        ov = _get(base + "/api/overview")[1]
        assert ov["mode"] == "demo" and ov["dataset"]["name"] == DATASET_LABEL and ov["model"]["available"] is False
        code, tx = _get(base + "/api/transactions?page_size=5")
        assert code == 200 and tx["total"] == 358 and not any("score" in k for k in tx["rows"][0])
        code, body = _get(base + "/api/alerts")
        assert code == 404 and "No model" in body["error"]
        code, case = _get(base + "/api/case/123?hops=2")
        assert code == 200 and case["model_decision"] is None and case["simulator_label"] == {"revealed": False}
        code, rep = _get(base + "/api/report/123.json?hops=2&guide=circular")
        assert code == 200 and "retrospective_simulator_labels" not in rep and rep["guided_case"]["id"] == "circular"
        assert _get(base + "/api/report/123.json?guide=nope")[0] == 400
        assert _get(base + "/api/report/123.pdf")[0] == 400
    finally:
        httpd.shutdown()


def _get(url):
    try:
        with urllib.request.urlopen(url) as r:
            body = r.read()
            return r.status, (json.loads(body) if r.headers.get_content_type() == "application/json" else body.decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# ------------------------------------------------------------------ determinism

def test_demo_content_is_deterministic_and_matches_the_committed_sample(tmp_path):
    build_demo(tmp_path / "a", root=ROOT)
    build_demo(tmp_path / "b", root=ROOT)
    assert _sha(tmp_path / "a/data/fni-synthetic-v1_trans.csv") == _sha(tmp_path / "b/data/fni-synthetic-v1_trans.csv") == _sha(SAMPLE)
    assert _dump(tmp_path / "a" / DB_NAME) == _dump(tmp_path / "b" / DB_NAME)
    build_demo(tmp_path / "a", root=ROOT)  # rebuilding in place is allowed and gives the same content
    assert _dump(tmp_path / "a" / DB_NAME) == _dump(tmp_path / "b" / DB_NAME)


def test_source_lines_trace_back_to_the_demo_csv(demo_db):
    import csv
    lines = {i: r for i, r in enumerate(csv.reader(open(demo_db.parent / "data/fni-synthetic-v1_trans.csv")), start=1)}
    con = api.connect(demo_db)
    for r in con.execute(f"SELECT {api.TX_COLS} FROM tx"):
        raw = lines[r["source_line"]]
        assert r["ts"] == raw[0].replace("/", "-") and r["src"] == f"{raw[1]}:{raw[2]}" and r["dst"] == f"{raw[3]}:{raw[4]}"
        assert (r["amount_paid"], r["pay_ccy"], r["amount_received"], r["recv_ccy"], r["fmt"]) == (raw[7], raw[8], raw[5], raw[6], raw[9])


# ------------------------------------------------------------------ guided cases

@pytest.mark.parametrize("g", GUIDED_CASES, ids=[g["id"] for g in GUIDED_CASES])
def test_guided_cases_open_valid_transactions_with_their_structure(demo_db, g):
    c = api.case(demo_db, g["event"], **g["limits"])
    ev = c["transaction"]
    shown = {e["source_line"]: e for e in c["context"]["edges"]}
    assert set(g["structure"]) <= set(shown)
    assert all(shown[line]["minute"] < ev["minute"] for line in g["structure"] if line != g["event"])
    assert len(g["structure"]) >= 4 and g["inspect"]
    text = " ".join([g["title"], g["summary"], *g["inspect"]]).lower()
    for word in ("launder", "fraud", "suspicious", "criminal", "guilty"):
        assert word not in text, f"guided case text should stay neutral: {word}"


def test_overview_declares_demo_data_and_no_model(demo_db):
    ov = api.demo_overview(api.connect(demo_db))
    assert ov["dataset"]["name"] == "FNI synthetic demonstration data — not IBM data"
    assert ov["model"]["available"] is False and len(ov["guided_cases"]) == 3
    assert any("not cases detected by a model" in n for n in ov["notes"])


# ------------------------------------------------------------------ temporal context and labels

def test_context_is_strictly_earlier_and_excludes_same_minute_transfers(demo_db):
    con = api.connect(demo_db)
    # lines 345 and 346 share the minute 09:07 and the same payer
    a, b = (dict(con.execute(f"SELECT {api.TX_COLS} FROM tx WHERE source_line = ?", (n,)).fetchone()) for n in (345, 346))
    assert a["minute"] == b["minute"] and a["src"] == b["src"]
    ctx = api.case(demo_db, 346, max_edges=200, max_nodes=80)["context"]
    assert 345 not in {e["source_line"] for e in ctx["edges"]}
    assert all(e["minute"] < b["minute"] for e in ctx["edges"][1:])
    for g in GUIDED_CASES:
        c = api.case(demo_db, g["event"], **g["limits"])
        assert all(e["minute"] < c["transaction"]["minute"] for e in c["context"]["edges"][1:])


def test_normal_browsing_and_exports_never_read_labels(demo_db, monkeypatch):
    opened = []
    real = api.connect

    def spy(db, reveal_labels=False):
        opened.append(reveal_labels)
        return real(db, reveal_labels)
    monkeypatch.setattr(api, "connect", spy)
    con = api.connect(demo_db)
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("SELECT label FROM labels").fetchall()        # the browsing connection cannot read labels
    api.transactions(con, page_size=200)
    for g in GUIDED_CASES:
        rep = build_report(api.case(demo_db, g["event"], **g["limits"]), {"name": DATASET_LABEL}, "demo", g)
        assert "retrospective_simulator_labels" not in rep
        assert "Retrospective section" not in render_html(rep)
    assert not any(opened), "a label-reading connection was opened without an explicit reveal"
    c = api.case(demo_db, 123, hops=2, reveal_labels=True)            # explicit reveal: a separate connection
    assert opened[-1] is True and c["simulator_label"]["revealed"] is True


# ------------------------------------------------------------------ unavailable model scores

def test_unavailable_model_scores_are_not_invented(demo_db):
    con = sqlite3.connect(demo_db)
    assert con.execute("SELECT COUNT(*) FROM scored").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM features").fetchone()[0] == 0
    c = api.case(demo_db, 174)
    assert c["model_decision"] is None and c["features"] is None
    rep = build_report(c, {"name": DATASET_LABEL}, "demo")
    assert rep["model_decision"] == {"available": False, "note": "No model in this demo: no score or decision exists."}
    html = render_html(rep)
    assert "Not available." in html and "HistGradientBoosting" not in html
    page = (ROOT / "src/fni/explorer/static/index.html").read_text()
    assert "No model in this demo" in page


# ------------------------------------------------------------------ report contents and escaping

def test_report_contents_and_separate_retrospective_section(demo_db):
    g = GUIDED_CASES[0]
    ds = api.demo_overview(api.connect(demo_db))["dataset"]
    rep = build_report(api.case(demo_db, g["event"], **g["limits"]), ds, "demo", g)
    assert rep["dataset"]["version"] == "fni-synthetic-v1" and rep["dataset"]["source_identifier"]
    assert rep["transaction"]["source_line"] == 123 and "line 123 of data/" in rep["transaction"]["traceability"]
    ctx = rep["context"]
    assert {e["source_line"] for e in ctx["earlier_transfers"]} >= {98, 110, 119}
    assert ctx["limits"]["max_edges"] == 60 and "hop1_history_omitted" in ctx["counts"]
    assert ctx["per_currency_summary_of_shown_history"] and "never added across currencies" in ctx["currency_note"]
    assert "OBSERVED FACTS" in rep["statement"] and rep["conclusions"] is None
    revealed = build_report(api.case(demo_db, g["event"], **g["limits"], reveal_labels=True), ds, "demo", g)
    html = render_html(revealed)
    assert "Retrospective section" in html and html.index("Retrospective section") > html.index("<h2>Conclusions</h2>")
    assert set(revealed["retrospective_simulator_labels"]) == {"warning", "event_label", "earlier_transfer_labels"}


def test_report_html_escapes_all_transaction_text():
    evil = '<script>alert("x")</script>&"\''
    tx = {"source_line": 7, "minute": 5, "ts": evil, "src": evil, "dst": "1:<b>B</b>", "amount_paid": "1<2",
          "pay_ccy": evil, "amount_received": "1", "recv_ccy": "Euro", "fmt": "<img src=x onerror=1>", "partition": "demo"}
    earlier = {**tx, "source_line": 3, "minute": 1, "role": "history", "hop": 1}
    case = {"transaction": tx, "model_decision": None, "simulator_label": {"revealed": True, "event_label": evil,
                                                                             "context_labels": {evil: evil}},
            "context": {"rule": evil, "limits": {"hops": 1, "max_edges": 1, "max_nodes": 2}, "focus_accounts": [evil],
                        "edges": [{**tx, "role": "event", "hop": 0}, earlier],
                        "counts": {"history_edges_shown": 1, "nodes_shown": 2, "hop1_history_total": 1, "hop1_history_omitted": 0,
                                   "edges_skipped_by_node_budget": 0, "hop2": {"requested": False, "per_account_limit": 3, "shown": 0}},
                        "summary_of_shown_history": {evil: {"paid_out_by_payment_currency": {evil: {"transfers": 1, "total": 1.0}},
                                                            "received_by_receiving_currency": {}}}}}
    html = render_html(build_report(case, {"name": evil, "source_file": evil}, "demo",
                                    {"id": "x", "event": 7, "title": evil, "summary": evil, "inspect": [evil]}))
    assert "<script" not in html.lower() and "<img" not in html.lower() and "<b>B</b>" not in html
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;&amp;&quot;&#x27;" in html


# ------------------------------------------------------------------ protection against overwriting

def _fake_root(tmp_path):
    root = tmp_path / "repo"
    (root / "data/synthetic").mkdir(parents=True)
    shutil.copy(SAMPLE, root / "data/synthetic" / SAMPLE.name)
    (root / "outputs/ibm-hi-small/final_eval").mkdir(parents=True)
    (root / "outputs/ibm-hi-small/final_eval/test_results.json").write_text("{}")
    return root


def _snap(root):
    return {str(p.relative_to(root)): _sha(p) for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


@pytest.mark.parametrize("out", ["data/synthetic", "outputs/ibm-hi-small", "outputs/ibm-hi-small/final_eval", "data/raw/x", "."])
def test_demo_refuses_outputs_in_source_or_benchmark_locations(tmp_path, out):
    root = _fake_root(tmp_path)
    before = _snap(root)
    with pytest.raises(OutputCollisionError):
        build_demo(root / out, root=root)
    assert _snap(root) == before


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_demo_never_writes_through_links_to_source_files(tmp_path, link):
    root = _fake_root(tmp_path)
    out = root / "outputs/explorer-demo"
    (out / "data").mkdir(parents=True)
    target = out / "data" / SAMPLE.name
    src = root / "data/synthetic" / SAMPLE.name
    target.symlink_to(src) if link == "symlink" else os.link(src, target)
    before = _snap(root)
    with pytest.raises(OutputCollisionError):
        build_demo(out, root=root)
    assert _snap(root) == before


def test_demo_refuses_a_symlink_at_the_published_database_path(tmp_path):
    root = _fake_root(tmp_path)
    out = root / "outputs/explorer-demo"
    out.mkdir(parents=True)
    (out / DB_NAME).symlink_to(root / "outputs/ibm-hi-small/final_eval/test_results.json")
    before = _snap(root)
    with pytest.raises(OutputCollisionError):
        build_demo(out, root=root)
    assert _snap(root) == before and not list(out.glob(".build-*"))


# ------------------------------------------------------------------ review fixes (2026-12-01)

def test_failed_rebuild_keeps_the_previous_complete_demo(tmp_path, monkeypatch):
    from fni.explorer import demo
    out = tmp_path / "demo"
    build_demo(out, root=ROOT)
    files = [out / "data/fni-synthetic-v1_trans.csv", out / "data/fni-synthetic-v1_ground_truth.json",
             out / DB_NAME, out / "explorer-demo.json"]
    before = {p.name: _sha(p) for p in files}

    def boom(con, cases):
        raise RuntimeError("injected validation failure")
    monkeypatch.setattr(demo, "_verify_cases", boom)
    with pytest.raises(RuntimeError, match="injected"):
        build_demo(out, root=ROOT, seed=7)          # a different seed: different CSV
    assert {p.name: _sha(p) for p in files} == before
    ds = api.demo_overview(api.connect(out / DB_NAME))["dataset"]
    assert ds["seed"] == 20260901 and ds["source_csv_sha256"] == _sha(out / "data/fni-synthetic-v1_trans.csv")
    assert not list(out.glob(".build-*"))               # the private staging folder is removed
    monkeypatch.undo()


def test_successful_rebuild_publishes_a_consistent_set(tmp_path):
    out = tmp_path / "demo"
    build_demo(out, root=ROOT)
    with open(out / "data/fni-synthetic-v1_trans.csv", "a") as fh:   # damage the published CSV
        fh.write("tampered\n")
    build_demo(out, root=ROOT)                                        # a successful rebuild replaces the whole set
    ds = api.demo_overview(api.connect(out / DB_NAME))["dataset"]
    assert ds["source_csv_sha256"] == _sha(out / "data/fni-synthetic-v1_trans.csv") == _sha(SAMPLE)
    assert json.loads((out / "explorer-demo.json").read_text())["dataset"]["source_csv_sha256"] == ds["source_csv_sha256"]


def test_another_seed_is_refused_and_the_published_demo_stays(tmp_path):
    out = tmp_path / "demo"
    build_demo(out, root=ROOT)
    before = _sha(out / DB_NAME)
    with pytest.raises(RuntimeError, match="guided case"):           # cases are authored for seed 20260901
        build_demo(out, root=ROOT, seed=7)
    assert _sha(out / DB_NAME) == before and _sha(out / "data/fni-synthetic-v1_trans.csv") == _sha(SAMPLE)


def test_guided_case_must_match_the_report_transaction(demo_db):
    g = GUIDED_CASES[0]                                  # event 123
    with pytest.raises(ValueError, match="belongs to line 123"):
        build_report(api.case(demo_db, 348), {"name": DATASET_LABEL}, "demo", g)
    from http.server import ThreadingHTTPServer
    from fni.explorer import server
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(str(demo_db), str(ROOT)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        for fmt in ("json", "html"):
            code, body = _get(f"{base}/api/report/348.{fmt}?guide=circular")
            assert code == 400 and "belongs to line 123" in body["error"]
            code, body = _get(f"{base}/api/report/123.{fmt}?hops=2&guide=circular")   # valid pair still works
            assert code == 200
        code, html = _get(f"{base}/api/report/123.html?hops=2&guide=circular")
        assert "Retrospective section" not in html                                   # default: no labels
        code, html = _get(f"{base}/api/report/123.html?hops=2&guide=circular&reveal_labels=1")
        assert code == 200 and "Retrospective section" in html                       # explicit reveal: HTML too
        code, js = _get(f"{base}/api/report/123.json?hops=2&reveal_labels=1")
        assert "retrospective_simulator_labels" in js
    finally:
        httpd.shutdown()


def test_reports_identify_each_hash_and_the_license():
    from fni.explorer.report import benchmark_dataset
    tx = {"source_line": 5, "minute": 1, "ts": "2022-09-01 00:01", "src": "1:A", "dst": "1:B", "amount_paid": "1",
          "pay_ccy": "US Dollar", "amount_received": "1", "recv_ccy": "US Dollar", "fmt": "ACH", "partition": "test"}
    case = {"transaction": tx, "model_decision": None, "simulator_label": {"revealed": False},
            "context": {"rule": "r", "limits": {"hops": 1, "max_edges": 1, "max_nodes": 2}, "focus_accounts": [],
                        "edges": [{**tx, "role": "event", "hop": 0}], "summary_of_shown_history": {},
                        "counts": {"history_edges_shown": 0, "nodes_shown": 2, "hop1_history_total": 0, "hop1_history_omitted": 0,
                                   "edges_skipped_by_node_budget": 0, "hop2": {"requested": False, "per_account_limit": 3, "shown": 0}}}}
    csv_h, table_h = "a" * 64, "b" * 64
    ds = benchmark_dataset({"name": "IBM AML-Data HI-Small", "table_sha256": table_h, "original_csv_sha256": csv_h})
    rep = build_report(case, ds, "benchmark")
    assert rep["dataset"]["source_csv_sha256"] == csv_h and rep["dataset"]["feature_table_sha256"] == table_h
    assert rep["dataset"]["license"]["url"] == "https://cdla.dev/sharing-1-0/" and "IBM" in rep["dataset"]["attribution"]
    html = render_html(rep)
    assert f"SHA-256 of the source CSV file</th><td><code>{csv_h}</code>" in html
    assert f"SHA-256 of the feature table (hi-small_features_v1_1.csv)</th><td><code>{table_h}</code>" in html
    assert '<a href="https://cdla.dev/sharing-1-0/">' in html
    # a missing CSV hash is reported as unavailable, never replaced by the feature-table hash
    no_csv = render_html(build_report(case, benchmark_dataset({"table_sha256": table_h}), "benchmark"))
    assert "SHA-256 of the source CSV file</th><td><i>not available</i>" in no_csv
    assert no_csv.count(table_h) == 1
    # unsafe link targets are shown as text, escaped
    bad = {**ds, "license": {"name": "<b>x</b>", "url": "javascript:alert(1)"}}
    h = render_html(build_report(case, bad, "benchmark"))
    assert 'href="javascript' not in h and "&lt;b&gt;x&lt;/b&gt;" in h


def test_demo_report_names_its_own_data_and_license(demo_db):
    ds = api.demo_overview(api.connect(demo_db))["dataset"]
    rep = build_report(api.case(demo_db, 174), ds, "demo")
    assert rep["dataset"]["license"]["spdx"] == "MIT" and "Contains no IBM data" in rep["dataset"]["attribution"]
    assert "source_sha256" not in rep["dataset"] and rep["dataset"]["source_csv_sha256"]
    html = render_html(rep)
    assert '<a href="https://spdx.org/licenses/MIT.html">' in html and "CDLA" not in html
