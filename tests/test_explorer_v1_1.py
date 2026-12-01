"""Explorer v1.1 regressions, on a tiny frozen-project fixture in a temporary directory.

1. File protection: build_index (and the CLI) refuse, BEFORE any write, outputs that alias frozen
   files, lie inside frozen directories, or whose sidecar / temporary files would; files are preserved.
2. Frozen bindings: feature table read == feature manifest == freeze manifest == test results; the
   manifests and the run-once marker point at each other; all FOUR test decisions match the frozen
   thresholds. Any mismatch blocks publication and keeps an existing valid index untouched.
3. Query limits: invalid budgets are rejected (ValueError / HTTP 400) before any history query, and the
   event's accounts always fit the account budget.
"""

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest

from fni.__main__ import main
from fni.explorer import api, server
from fni.explorer.index import DEFAULT_PATHS, IndexError_, build_index
from fni.modeling import FEATURES
from fni.safety import OutputCollisionError

P = DEFAULT_PATHS
TH = {"logreg": {"dtype": "float32", "operator": ">=", "primary_hex": (1.0).hex(), "f1_secondary_hex": (2.0).hex()},
      "hgb": {"dtype": "float64", "operator": ">=", "primary_hex": (0.5).hex(), "f1_secondary_hex": (1.5).hex()}}
# (source_line, minute, partition, src, dst, label)
ROWS = [(10, 0, "train", ("001", "A"), ("001", "B"), 0), (11, 1, "train", ("001", "B"), ("002", "C"), 0),
        (12, 2, "validation", ("001", "A"), ("002", "C"), 0), (13, 3, "validation", ("002", "C"), ("001", "A"), 1),
        (14, 4, "test", ("001", "A"), ("002", "C"), 1), (15, 5, "test", ("003", "D"), ("003", "D"), 0)]


def _sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _w(root, rel, text):
    f = Path(root) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    return f


def _npy(root, rel, arr):
    f = Path(root) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    np.save(f, arr)
    return f


def _rebind(root):
    """Recompute the hashes that chain freeze manifest -> test results -> marker (after a tamper)."""
    root = Path(root)
    fm = root / P["freeze_manifest"]
    (root / (P["freeze_manifest"] + ".sha256")).write_text(f"{_sha(fm)}  freeze_manifest.json\n")
    tr = json.loads((root / P["test_results"]).read_text())
    tr["manifest_sha256"] = _sha(fm)
    for name in tr["arrays"]:
        tr["arrays"][name]["sha256"] = _sha(root / P["test_scores_dir"] / f"{name}.npy")
    (root / P["test_results"]).write_text(json.dumps(tr))
    mk = json.loads((root / P["marker"]).read_text())
    mk.update(manifest_sha256=_sha(fm), results_sha256=_sha(root / P["test_results"]))
    (root / P["marker"]).write_text(json.dumps(mk))


def make_frozen_project(root) -> Path:
    root = Path(root)
    sorted_csv = _w(root, P["sorted_csv"], "Timestamp,From Bank,Account,To Bank,Account,Amount Received,"
                    "Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering\n" + "".join(
                        f"2022/09/01 00:0{m},{s[0]},{s[1]},{d[0]},{d[1]},10.00,Euro,10.00,Euro,ACH,{y}\n"
                        for _, m, _, s, d, y in ROWS))
    linemap = _w(root, P["linemap"], "sorted_line,source_line\n" + "".join(
        f"{i + 2},{r[0]}\n" for i, r in enumerate(ROWS)))
    _w(root, P["sort_manifest"], json.dumps({"output": {"sha256": _sha(sorted_csv)},
                                             "linemap": {"sha256": _sha(linemap)}}))
    feats = _w(root, P["features"], ",".join(["source_line", "timestamp", "minute_index", "partition", *FEATURES,
                                              "target_is_laundering"]) + "\n" + "".join(
        f"{line},2022-09-01 00:0{m},{m},{part}," + ",".join(["0"] * len(FEATURES)) + f",{y}\n"
        for line, m, part, _, _, y in ROWS))
    fmn = _w(root, P["features_manifest"], json.dumps({
        "output": {"path": P["features"], "sha256": _sha(feats)},
        "derived_from": {"sorted_sha256": _sha(sorted_csv)}, "linemap_sha256": _sha(linemap)}))
    art = {"table_manifest": P["features_manifest"],
           "logreg.pipeline": "models/logreg_v1/pipeline.joblib",
           "logreg.validation_scores": "models/logreg_v1/validation_scores.csv",
           "hgb.pipeline": "models/hgb_v1/lr0.1_it800/pipeline.joblib",
           "hgb.validation_scores": "models/hgb_v1/lr0.1_it800/validation_scores.npy",
           "hgb.validation_source_line": "models/hgb_v1/lr0.1_it800/validation_source_line.npy",
           "hgb.results": "outputs/ibm-hi-small/hgb/results.json"}
    _w(root, art["logreg.pipeline"], "frozen logistic pipeline (fixture)")
    _w(root, art["hgb.pipeline"], "frozen hgb pipeline (fixture)")
    _w(root, art["hgb.results"], "{}")
    _w(root, art["logreg.validation_scores"], "source_line,score\n12,0.5\n13,3\n")
    _npy(root, art["hgb.validation_scores"], np.array([0.2, 2.0]))
    _npy(root, art["hgb.validation_source_line"], np.array([12, 13], dtype=np.int64))
    fm = {"table": {"path": P["features"], "sha256": _sha(feats), "manifest_sha256": _sha(fmn)},
          "artifact_paths": art, "artifact_sha256": {k: _sha(root / v) for k, v in art.items()},
          "thresholds": TH,
          "validation_reproduction": {"alerts": {f"{m}.{k}": {"alerts": 1} for m in TH
                                                 for k in ("primary_hex", "f1_secondary_hex")}}}
    _w(root, P["freeze_manifest"], json.dumps(fm))
    arrays = {"source_line": np.array([14, 15], dtype=np.int64), "label": np.array([1, 0], dtype=np.int8),
              "score_logreg": np.array([1.5, 0.0], dtype=np.float32), "score_hgb": np.array([1.0, 0.1]),
              "decision_logreg_primary": np.array([True, False]),
              "decision_logreg_f1_secondary": np.array([False, False]),
              "decision_hgb_primary": np.array([True, False]),
              "decision_hgb_f1_secondary": np.array([False, False])}
    for k, v in arrays.items():
        _npy(root, f"{P['test_scores_dir']}/{k}.npy", v)
    ops = {}
    for m, tag in (("logreg", "logreg"), ("hgb", "hgb")):
        for k, op in (("primary_hex", f"{tag}_primary"), ("f1_secondary_hex", f"{tag}_f1_secondary")):
            dec = arrays[f"decision_{op}"]
            ops[op] = {"threshold_hex": TH[m][k], "dtype": TH[m]["dtype"], "operator": ">=", "alerts": int(dec.sum())}
    _w(root, P["test_results"], json.dumps({
        "table_sha256_as_read": _sha(feats), "rows": {"test": 2}, "operating_points": ops,
        "arrays": {k: {"len": len(v), "sha256": ""} for k, v in arrays.items()}}))
    _w(root, P["marker"], json.dumps({"stage": "completed", "table_sha_read": _sha(feats)}))
    _w(root, "outputs/ibm-hi-small/final_eval/score_run.log", "fixture log\n")
    _rebind(root)
    return root


def snapshot(root) -> dict:
    root = Path(root)
    return {str(f.relative_to(root)): _sha(f) for f in sorted(root.rglob("*")) if f.is_file() and not f.is_symlink()}


@pytest.fixture
def proj(tmp_path, monkeypatch):
    root = make_frozen_project(tmp_path / "proj")
    monkeypatch.chdir(root)
    return root


def _paths(root):
    return {k: str(Path(root) / v) for k, v in P.items()}


def _build(root, out="data/interim/ibm/explorer.sqlite"):
    return build_index(Path(root) / out, _paths(root), root=root)


# ------------------------------------------------------------------ baseline: the fixture builds

def test_fixture_builds_and_binds(proj):
    m = _build(proj)
    assert m["rows_tx"] == 6 and m["rows_scored"] == 4
    assert m["frozen_bindings"]["table_sha256"] == _sha(proj / P["features"])
    assert m["test_alerts"] == {"lr_primary": 1, "lr_f1": 0, "hgb_primary": 1, "hgb_f1": 0}
    side = json.loads((proj / "data/interim/ibm/explorer.sqlite.json").read_text())
    assert side["db_sha256"] == _sha(proj / "data/interim/ibm/explorer.sqlite")
    assert not list(proj.rglob(".*.tmp*"))


# ------------------------------------------------------------------ 1. file protection

TARGETS = [
    "models/logreg_v1/validation_scores.csv",                             # reviewer example 1
    "models/hgb_v1/lr0.1_it800/pipeline.joblib",                          # reviewer example 2
    "outputs/ibm-hi-small/final_eval/test_scores/score_hgb.npy",          # reviewer example 3
    "outputs/ibm-hi-small/final_eval/test_scores/new.sqlite",             # new file in a frozen directory
    "models/hgb_v1/lr0.1_it800/explorer.sqlite",                          # new file next to a frozen model
    "outputs/ibm-hi-small/final_eval/test_results",                       # sidecar would be test_results.json
    "outputs/ibm-hi-small/final_eval/TEST_SCORING.marker.json",
    "outputs/ibm-hi-small/final_eval/freeze_manifest.json.sha256",
    "outputs/ibm-hi-small/hgb/results.json",                              # artifact named by the manifest
    "data/interim/ibm/hi-small_sorted_trans.sort.json",
    "data/interim/ibm/../ibm/hi-small_features_v1_1.csv",                 # '..' alias
]


@pytest.mark.parametrize("target", TARGETS)
def test_cli_refuses_frozen_targets_and_preserves_files(proj, target, capsys):
    before = snapshot(proj)
    assert main(["explorer-index", "--out", target]) == 2
    assert "error:" in capsys.readouterr().err
    assert snapshot(proj) == before


@pytest.mark.parametrize("target", TARGETS[:4])
def test_build_index_itself_refuses_before_any_write(proj, target):
    before = snapshot(proj)
    with pytest.raises(OutputCollisionError):
        build_index(target)  # direct API call, default paths, cwd = fixture root
    assert snapshot(proj) == before


def test_refuses_symlink_hardlink_and_symlinked_directory_aliases(proj):
    ts = proj / P["test_scores_dir"]
    (proj / "alias_link.npy").symlink_to(ts / "score_hgb.npy")
    os.link(ts / "score_logreg.npy", proj / "data/interim/ibm/hard.npy")
    (proj / "data/frozen_dir_alias").symlink_to(proj / "models/logreg_v1", target_is_directory=True)
    before = snapshot(proj)
    for out in ("alias_link.npy", "data/interim/ibm/hard.npy", "data/frozen_dir_alias/x.sqlite",
                "data/frozen_dir_alias/validation_scores.csv"):
        with pytest.raises(OutputCollisionError):
            build_index(out)
    assert snapshot(proj) == before


def test_refuses_when_a_temporary_or_sidecar_name_aliases_a_frozen_file(proj):
    feats = proj / P["features"]
    os.link(feats, proj / "data/interim/ibm/.evil.sqlite.tmp")          # the index temp file
    os.link(proj / P["marker"], proj / "data/interim/ibm/.other.sqlite.json.tmp")  # the sidecar temp file
    os.link(proj / P["test_results"], proj / "data/interim/ibm/third.sqlite.json")  # the sidecar
    before = snapshot(proj)
    for out in ("data/interim/ibm/evil.sqlite", "data/interim/ibm/other.sqlite", "data/interim/ibm/third.sqlite"):
        with pytest.raises(OutputCollisionError):
            build_index(out)
    assert snapshot(proj) == before
    assert (proj / "data/interim/ibm/.evil.sqlite.tmp").exists()      # not removed either


def test_case_variant_alias_is_refused_on_case_insensitive_fs(proj):
    if not (proj / "MODELS").exists():
        pytest.skip("case-sensitive file system")
    before = snapshot(proj)
    with pytest.raises(OutputCollisionError):
        build_index("MODELS/logreg_v1/VALIDATION_SCORES.csv")
    assert snapshot(proj) == before


# ------------------------------------------------------------------ 2. frozen bindings

def _edit_json(path, fn):
    d = json.loads(Path(path).read_text())
    fn(d)
    Path(path).write_text(json.dumps(d))


def _features_and_manifest_changed_coherently(root):
    """Reviewer's case: the table read matches ITS manifest, but not the frozen experiment."""
    f = root / P["features"]
    f.write_text(f.read_text().replace(",0\n", ",1\n", 1))
    _edit_json(root / P["features_manifest"], lambda d: d["output"].update(sha256=_sha(f)))


def _freeze_names_other_table(root):
    fake = "0" * 64
    _edit_json(root / P["freeze_manifest"], lambda d: d["table"].update(sha256=fake))
    _edit_json(root / P["test_results"], lambda d: d.update(table_sha256_as_read=fake))
    _edit_json(root / P["marker"], lambda d: d.update(table_sha_read=fake))
    _rebind(root)


def _results_point_at_other_manifest(root):
    _edit_json(root / P["test_results"], lambda d: d.update(manifest_sha256="1" * 64))
    _edit_json(root / P["marker"], lambda d: d.update(results_sha256=_sha(root / P["test_results"])))


def _marker_points_at_other_results(root):
    _edit_json(root / P["marker"], lambda d: d.update(results_sha256="2" * 64))


def _marker_not_completed(root):
    _edit_json(root / P["marker"], lambda d: d.update(stage="scoring"))


def _results_threshold_differs(root):
    _edit_json(root / P["test_results"],
               lambda d: d["operating_points"]["hgb_f1_secondary"].update(threshold_hex=(1.25).hex()))
    _edit_json(root / P["marker"], lambda d: d.update(results_sha256=_sha(root / P["test_results"])))


def _flip_decision(name):
    def tamper(root):
        f = root / P["test_scores_dir"] / f"{name}.npy"
        a = np.load(f)
        a[1] = ~a[1]
        np.save(f, a)
        _rebind(root)  # hashes re-chained: only the frozen RULE can catch it
    tamper.__name__ = f"flip_{name}"
    return tamper


def _features_changed_without_manifests(root):  # caught by the streaming hash, after the tmp is written
    f = root / P["features"]
    f.write_text(f.read_text().replace(",0\n", ",1\n", 1))


TAMPERS = [
    (_features_and_manifest_changed_coherently, "feature manifest output == freeze manifest table"),
    (_freeze_names_other_table, "feature manifest output == freeze manifest table"),
    (_results_point_at_other_manifest, "test results manifest_sha256 == freeze manifest file"),
    (_marker_points_at_other_results, "marker results_sha256 == test results file"),
    (_marker_not_completed, "marker stage"),
    (_results_threshold_differs, "hgb_f1: threshold test results == freeze"),
    (_flip_decision("decision_logreg_primary"), "decision_logreg_primary does not match"),
    (_flip_decision("decision_logreg_f1_secondary"), "decision_logreg_f1_secondary does not match"),
    (_flip_decision("decision_hgb_primary"), "decision_hgb_primary does not match"),
    (_flip_decision("decision_hgb_f1_secondary"), "decision_hgb_f1_secondary does not match"),
    (_features_changed_without_manifests, "inputs differ from their manifests"),
]


@pytest.mark.parametrize("tamper,msg", TAMPERS, ids=[t.__name__ for t, _ in TAMPERS])
def test_incoherent_frozen_artifacts_block_publication_and_keep_existing_index(proj, tamper, msg):
    _build(proj)  # a valid index already exists
    db, side = proj / "data/interim/ibm/explorer.sqlite", proj / "data/interim/ibm/explorer.sqlite.json"
    keep = (_sha(db), _sha(side))
    tamper(proj)
    with pytest.raises(IndexError_) as e:
        _build(proj)
    assert msg in str(e.value)
    assert (_sha(db), _sha(side)) == keep
    assert not [f for f in proj.rglob("*") if f.name.endswith(".tmp")]


def test_cli_reports_binding_failure_with_exit_code_2(proj):
    _freeze_names_other_table(proj)
    assert main(["explorer-index"]) == 2
    assert not (proj / "data/interim/ibm/explorer.sqlite").exists()


# ------------------------------------------------------------------ 3. query limits

@pytest.fixture
def fixture_db(proj):
    _build(proj)
    return proj / "data/interim/ibm/explorer.sqlite"


BAD = [dict(max_edges=-1), dict(max_nodes=1), dict(max_nodes=0), dict(max_nodes=-5), dict(max_edges=201),
       dict(max_nodes=81), dict(hops=0), dict(hops=3), dict(max_edges=True), dict(max_edges=1.5),
       dict(max_nodes="30"), dict(max_edges=-1, max_nodes=1)]


@pytest.mark.parametrize("kw", BAD, ids=[json.dumps(k) for k in BAD])
def test_api_case_rejects_invalid_limits_before_any_query(fixture_db, monkeypatch, kw):
    def no_query(*a, **k):
        raise AssertionError("database opened despite invalid limits")
    monkeypatch.setattr(api, "connect", no_query)
    with pytest.raises(ValueError):
        api.case(fixture_db, 14, **kw)


@pytest.mark.parametrize("kw", BAD[:8], ids=[json.dumps(k) for k in BAD[:8]])
def test_api_context_rejects_invalid_limits(fixture_db, kw):
    con = api.connect(fixture_db)
    ev = dict(con.execute(f"SELECT {api.TX_COLS} FROM tx WHERE source_line = 14").fetchone())
    with pytest.raises(ValueError):
        api.context(con, ev, **kw)


@pytest.mark.parametrize("hops", [1, 2])
@pytest.mark.parametrize("max_edges", [0, 1, 2, 200])
@pytest.mark.parametrize("max_nodes", [2, 3, 80])
def test_budgets_hold_and_event_accounts_always_fit(fixture_db, hops, max_edges, max_nodes):
    c = api.case(fixture_db, 14, hops=hops, max_edges=max_edges, max_nodes=max_nodes)["context"]
    assert c["edges"][0]["role"] == "event" and c["edges"][0]["source_line"] == 14
    assert len(c["edges"]) - 1 <= max_edges                       # history only; event drawn in addition
    assert len(c["nodes"]) <= max_nodes
    assert set(c["focus_accounts"]) <= set(c["nodes"])           # payer and payee always drawn
    assert c["counts"]["hop1_history_shown"] + c["counts"]["hop1_history_omitted"] == c["counts"]["hop1_history_total"]
    assert "history" in c["limits"]["meaning"]


def test_alerts_reject_invalid_paging(fixture_db):
    con = api.connect(fixture_db)
    for kw in (dict(page=0), dict(page=-1), dict(page_size=0), dict(page_size=201), dict(page=True), dict(page=1.0)):
        with pytest.raises(ValueError):
            api.alerts(con, **kw)
    assert api.alerts(con, page=1, page_size=200)["total"] == 2


@pytest.fixture
def http(fixture_db, monkeypatch):
    from http.server import ThreadingHTTPServer
    monkeypatch.setattr(api, "overview", lambda root: {})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(str(fixture_db), "."))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


BAD_QS = ["max_edges=-1&max_nodes=1", "max_edges=-1", "max_nodes=1", "max_nodes=0", "max_edges=201",
          "max_nodes=81", "hops=3", "hops=0", "max_edges=abc", "max_edges=%2B5", "max_edges=5.0",
          "max_edges=", "max_edges=1e2", "max_nodes=%201", "reveal_labels=2", "reveal_labels=true"]


@pytest.mark.parametrize("qs", BAD_QS)
def test_http_rejects_invalid_limits_with_400_before_history(http, monkeypatch, qs):
    def boom(*a, **k):
        raise RuntimeError("history queried")
    monkeypatch.setattr(api, "_history", boom)
    monkeypatch.setattr(api, "_count_history", boom)
    code, body = _get(f"{http}/api/case/14?{qs}")
    assert code == 400, body
    assert "error" in body


def test_http_case_paths_and_valid_limits(http):
    assert _get(f"{http}/api/case/-14")[0] == 400
    assert _get(f"{http}/api/case/14abc")[0] == 400
    assert _get(f"{http}/api/case/999")[0] == 404
    code, body = _get(f"{http}/api/case/14?max_edges=0&max_nodes=2")
    assert code == 200
    ctx = body["context"]
    assert len(ctx["edges"]) == 1 and len(ctx["nodes"]) == 2 and body["simulator_label"] == {"revealed": False}
    code, body = _get(f"{http}/api/case/15?max_edges=200&max_nodes=80&hops=2&reveal_labels=1")
    assert code == 200 and body["simulator_label"]["revealed"] is True


@pytest.mark.parametrize("qs", ["page=0", "page=-1", "page_size=0", "page_size=201", "page=abc", "page_size=1.5"])
def test_http_alerts_reject_invalid_paging(http, qs):
    assert _get(f"{http}/api/alerts?{qs}")[0] == 400
    assert _get(f"{http}/api/alerts?page=1&page_size=200")[0] == 200
