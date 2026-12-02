"""Client-side behaviour of the static preview's app.js, with controlled request completion order.

Runs tests/js/static_preview_harness.js (plain Node, no dependency) against a freshly exported site: the REAL
assets/app.js executes in an isolated vm context with a minimal DOM, a fetch that can hold responses, and a
recording Plotly. Skipped only where Node.js is not installed.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from fni.explorer.static_preview import export_static

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "tests/js/static_preview_harness.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    site = tmp_path_factory.mktemp("client") / "explorer-static"
    export_static(site, root=ROOT)
    r = subprocess.run([NODE, str(HARNESS), str(site)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out.pop("unhandledRejections") == [], "app.js let an asynchronous error escape"
    for name, res in out.items():
        assert "harnessError" not in res, f"{name}: {res.get('harnessError')}"
    return out


def _is_case(state, title, line, view_key):
    assert state["h1"] == title and state["transactionLine"] == line
    assert state["title"].startswith(title)
    assert state["reports"][:2] == [f"reports/fni-case-{view_key}.html", f"reports/fni-case-{view_key}.json"]


def test_an_older_case_response_never_overwrites_a_newer_navigation(results):
    r = results["outOfOrderCases"]
    assert "data/cases/circular-hop2.json" in r["requests"]          # the older request really was in flight
    for state in (r["beforeRelease"], r["after"]):
        assert state["hash"] == "#/case/payroll-like/hop1"
        _is_case(state, "Payroll-like distribution to multiple recipients", 348, "payroll-like-hop1")
    assert r["expectedPlot"], "the graph must be the current case's graph"


def test_a_late_label_response_is_ignored_after_navigation(results):
    r = results["navigationDuringLabelRequest"]
    for state in (r["beforeRelease"], r["after"]):
        assert state["hash"] == "#/case/circular/hop1" and not state["hasRetro"]
        _is_case(state, "Circular transfers", 123, "circular-hop1")
        assert not any("with-labels" in u for u in state["reports"])
    assert r["expectedPlot"]
    assert not r["back"]["hasRetro"], "a reveal for a page the visitor left must not be applied later"
    rv = r["revealedNow"]                                              # an ordinary reveal still works
    assert rv["hasRetro"] and "reports/fni-case-payroll-like-hop1-with-labels.html" in rv["reports"]


def test_skip_link_focuses_main_without_changing_the_route(results):
    r = results["skipLink"]
    assert r["prevented"] is True and r["focused"] == "main"
    assert r["after"]["hash"] == r["before"]["hash"] == "#/case/collection-hub/hop2"
    _is_case(r["after"], "Transfers accumulating at a collection hub", 174, "collection-hub-hop2")


def test_malformed_hash_shows_a_readable_error_and_recovers(results):
    r = results["malformedHashes"]
    for state in (r["atLoad"], r["later"]):
        assert state["statusClass"] == "status error" and "malformed" in state["status"]
        assert state["introLink"] and state["h1"] is None and state["reports"] == []
    assert r["recovered"]["home"] and r["recovered"]["status"] == ""
    _is_case(r["afterRecovery"], "Circular transfers", 123, "circular-hop1")


def test_index_keeps_the_skip_link_target():
    html = (ROOT / "src/fni/explorer/static_preview/index.html").read_text()
    assert '<a class="skip" href="#main">' in html and 'id="main" tabindex="-1"' in html
