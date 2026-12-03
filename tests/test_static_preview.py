"""Static browser preview (`fni explorer-static`): FNI synthetic data only, precomputed views, relative URLs."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urljoin

import pytest

from fni.explorer import api, static_preview
from fni.explorer.demo import DB_NAME, build_demo
from fni.explorer.static_preview import GENERATOR, VIEWS, PreviewError, export_static, validate_site
from fni.notices import notices_text
from fni.safety import OutputCollisionError

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data/synthetic/fni-synthetic-v1_trans.csv"


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _norm(x):
    return json.loads(json.dumps(x, default=str))


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("pages") / "explorer-static"
    export_static(out, root=ROOT)
    return out


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    out = tmp_path_factory.mktemp("demo")
    build_demo(out, root=ROOT)
    return out / DB_NAME


def _json(p):
    return json.loads(Path(p).read_text())


def test_export_runs_from_a_checkout_without_ibm_artifacts(tmp_path):
    clean = tmp_path / "checkout"
    shutil.copytree(ROOT / "src", clean / "src")
    shutil.copy(ROOT / "LICENSE", clean / "LICENSE")
    r = subprocess.run([sys.executable, "-m", "fni", "explorer-static", "--out", "outputs/explorer-static"], cwd=clean,
                       env={**os.environ, "PYTHONPATH": str(clean / "src")}, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr
    site = clean / "outputs/explorer-static"
    assert (site / "index.html").is_file() and json.loads(r.stdout)["files"] > 40
    assert sorted(p.name for p in (clean / "outputs").iterdir()) == ["explorer-static"]   # nothing else, no staging left
    assert not any(p.suffix in (".sqlite", ".npy", ".joblib") for p in site.rglob("*"))
    assert not any("HI-Small" in p.name for p in site.rglob("*"))


def test_every_view_matches_api_case_for_the_same_transaction_and_limits(site, demo_db):
    ov = _json(site / "data/overview.json")
    assert [v["id"] for v in ov["supported_views"]] == ["hop1", "hop2"]
    assert {(v["max_edges"], v["max_nodes"]) for v in VIEWS} == {(60, 30)}
    for c in ov["cases"]:
        assert [v["id"] for v in c["views"]] == ["hop1", "hop2"]
        for v in c["views"]:
            p = _json(site / v["data"])
            expect = api.case(demo_db, c["event"], hops=v["hops"], max_edges=v["max_edges"], max_nodes=v["max_nodes"])
            assert p["case"] == _norm(expect)
            assert p["limits"] == {"hops": v["hops"], "max_edges": v["max_edges"], "max_nodes": v["max_nodes"]}
            assert p["guided_case"]["event"] == p["case"]["source_line"] == c["event"]          # guide bound to its line
            assert p["figure"]["data"]                                                          # graph data present


def test_source_hash_licensing_and_no_ibm_content(site):
    ov = _json(site / "data/overview.json")
    ds = ov["dataset"]
    assert ds["name"] == "FNI synthetic demonstration data — not IBM data"
    assert _sha(site / ov["source_csv"]) == ds["source_csv_sha256"] == _sha(SAMPLE)
    assert ds["license"]["spdx"] == "MIT" and ov["model"]["available"] is False
    assert (site / "LICENSE.txt").read_text() == (ROOT / "LICENSE").read_text()
    assert _sha(site / "assets/PublicSans.ttf") == _sha(ROOT / "src/fni/explorer/static_preview/PublicSans.ttf")
    assert (site / "assets/PublicSans-OFL.txt").read_text() == (ROOT / "src/fni/explorer/static_preview/PublicSans-OFL.txt").read_text()
    for rep in (site / "reports").glob("*.json"):
        r = _json(rep)
        assert r["dataset"]["source_csv_sha256"] == ds["source_csv_sha256"] and r["dataset"]["license"]["spdx"] == "MIT"
        assert r["mode"] == "demo" and r["model_decision"]["available"] is False
    for rep in (site / "reports").glob("*.html"):
        t = rep.read_text()
        assert '<a href="https://spdx.org/licenses/MIT.html">' in t and "CDLA" not in t and "<script" not in t.lower()


def test_default_payloads_are_label_free_and_labels_are_separate(site):
    for p in [site / "data/overview.json", *(site / "data/cases").glob("*.json")]:
        txt = p.read_text()
        assert "event_label" not in txt and "context_labels" not in txt and "retrospective_simulator_labels" not in txt
    for p in (site / "data/cases").glob("*.json"):
        assert _json(p)["case"]["simulator_label"] == {"revealed": False}
    labels = sorted((site / "data/labels").glob("*.json"))
    assert len(labels) == 6 and all(_json(p)["simulator_label"]["revealed"] is True for p in labels)
    ov = _json(site / "data/overview.json")
    for c in ov["cases"]:
        for v in c["views"]:
            default_json, labelled_json = _json(site / v["report_json"]), _json(site / v["report_json_labels"])
            assert "retrospective_simulator_labels" not in default_json
            assert "retrospective_simulator_labels" in labelled_json
            assert "Retrospective section" not in (site / v["report_html"]).read_text()
            assert "Retrospective section" in (site / v["report_html_labels"]).read_text()
    # the page loads label files only from the reveal handler
    app = (site / "assets/app.js").read_text()
    assert app.count("getJSON(v.labels)") == 1 and "reveal-labels" in app


def test_urls_are_relative_and_the_site_works_under_a_project_prefix(site, tmp_path):
    html = (site / "index.html").read_text()
    assert 'src="assets/plotly.min.js"' in html and 'href="assets/style.css"' in html
    assert "https://cdn" not in html and 'src="/' not in html and 'href="/' not in html
    app = (site / "assets/app.js").read_text()
    assert 'getJSON("data/overview.json")' in app and 'fetch("/' not in app and "location.hash" in app
    www = tmp_path / "www"
    shutil.copytree(site, www / "fraud-network-investigator")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(www)))
    httpd.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/fraud-network-investigator/"
    try:
        man = _json(site / "preview-manifest.json")
        for rel in man["files"]:                                  # every file resolves relative to the page URL
            with urllib.request.urlopen(urljoin(base, rel)) as r:
                assert r.status == 200
        with urllib.request.urlopen(base) as r:
            assert b"static preview" in r.read()
    finally:
        httpd.shutdown()


def test_notices_and_manifest(site):
    assert (site / "THIRD_PARTY_NOTICES.txt").read_text() == notices_text()
    assert "plotly.js v4.1.1" in (site / "notices.html").read_text()
    assert 'href="notices.html"' in (site / "index.html").read_text()
    man = _json(site / "preview-manifest.json")
    assert man["generator"] == GENERATOR
    assert man["plotly_js_sha256"] == _sha(site / "assets/plotly.min.js")
    assert all(not Path(rel).name.startswith(".") for rel in man["files"])     # Pages artifacts skip hidden files
    info = validate_site(site)
    assert info["bytes"] < static_preview.MAX_SITE_BYTES


@pytest.mark.parametrize("tamper,msg", [
    (lambda s: (s / "data/cases/circular-hop1.json").write_text(
        (s / "data/cases/circular-hop1.json").read_text().replace('"revealed": false', '"revealed": true, "event_label": 1')),
     "changed after the manifest"),
    (lambda s: (s / "extra.sqlite").write_text("x"), "not allowed"),
    (lambda s: (s / "index.html").write_text((s / "index.html").read_text().replace(
        'src="assets/plotly.min.js"', 'src="https://cdn.example/plotly.js"')), "changed after the manifest"),
])
def test_validation_rejects_a_tampered_site(site, tmp_path, tamper, msg):
    copy = tmp_path / "copy"
    shutil.copytree(site, copy)
    tamper(copy)
    with pytest.raises(PreviewError, match=msg):
        validate_site(copy)


def _snap(root):
    return {str(p.relative_to(root)): _sha(p) for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def _fake_root(tmp_path):
    root = tmp_path / "repo"
    (root / "data/synthetic").mkdir(parents=True)
    shutil.copy(SAMPLE, root / "data/synthetic" / SAMPLE.name)
    (root / "src").mkdir()
    (root / "src/keep.py").write_text("x = 1\n")
    (root / "outputs/ibm-hi-small").mkdir(parents=True)
    (root / "outputs/ibm-hi-small/test_results.json").write_text("{}")
    shutil.copy(ROOT / "LICENSE", root / "LICENSE")
    return root


@pytest.mark.parametrize("out", [".", "src", "data/synthetic", "outputs/ibm-hi-small", "outputs", "data"])
def test_export_refuses_source_and_benchmark_locations(tmp_path, out):
    root = _fake_root(tmp_path)
    before = _snap(root)
    with pytest.raises(OutputCollisionError):
        export_static(root / out, root=root)
    assert _snap(root) == before


def test_existing_folder_that_is_not_a_preview_is_never_replaced(tmp_path):
    root = _fake_root(tmp_path)
    out = root / "outputs/explorer-static"
    out.mkdir(parents=True)
    (out / "notes.txt").write_text("mine")
    with pytest.raises(OutputCollisionError, match="not written by"):
        export_static(out, root=root)
    assert (out / "notes.txt").read_text() == "mine"
    link = root / "outputs/link-site"
    link.symlink_to(root / "src", target_is_directory=True)
    with pytest.raises(OutputCollisionError):
        export_static(link, root=root)
    assert (root / "src/keep.py").read_text() == "x = 1\n"


def test_failed_validation_keeps_the_previous_preview(tmp_path, monkeypatch):
    root = _fake_root(tmp_path)
    out = root / "outputs/explorer-static"
    export_static(out, root=root)
    before = _snap(out)

    def boom(site):
        raise PreviewError("injected validation failure")
    monkeypatch.setattr(static_preview, "validate_site", boom)
    with pytest.raises(PreviewError, match="injected"):
        export_static(out, root=root)
    assert _snap(out) == before
    assert sorted(p.name for p in out.parent.iterdir()) == ["explorer-static", "ibm-hi-small"]   # staging removed
