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
LOCAL_INDEX = ROOT / "src/fni/explorer/static/index.html"   # the local explorer page shares prepareFigure
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    site = tmp_path_factory.mktemp("client") / "explorer-static"
    export_static(site, root=ROOT)
    r = subprocess.run([NODE, str(HARNESS), str(site), str(LOCAL_INDEX)], capture_output=True, text=True, timeout=120)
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


# ---- graph preparation never modifies the cached figure (regression: repeated compact scaling 21 -> 15 -> 11 px)

PHONE = {"payerSize": 21, "payeeSize": 21, "otherSize": 11, "otherMode": "markers", "eventStandoff": 11,
         "chips": [["<b>Payer</b>", -22, 11], ["<b>Payee</b>", 22, 11]], "payerColor": "#1d4ed8"}
DESKTOP_DARK = {"payerSize": 30, "payeeSize": 30, "otherSize": 15, "otherMode": "markers+text", "eventStandoff": 16,
                "payerColor": "#7aa2ff"}


def _matches(look, expected):
    return all(look[k] == v for k, v in expected.items())


@pytest.mark.parametrize("scenario,expected", [("revealHidePhone", PHONE), ("revealHideDesktopDark", DESKTOP_DARK)])
def test_reveal_hide_cycles_keep_graph_sizes_and_style(results, scenario, expected):
    r = results[scenario]
    assert r["revealed"] == [True, False] * 3 and r["plotCount"] == 7
    assert _matches(r["first"], expected), r["first"]
    for look in r["looks"]:
        assert look == r["first"], "a reveal or hide changed the graph's appearance"
    assert all(r["identical"]), "every redraw must equal the first drawing exactly"


@pytest.mark.parametrize("scenario,expected", [("revisitPhone", PHONE),
                                               ("revisitDesktop", {**DESKTOP_DARK, "payerColor": "#1d4ed8"})])
def test_revisiting_a_cached_case_keeps_its_appearance(results, scenario, expected):
    r = results[scenario]
    assert r["fetches"] == 1, "the case must really come from the cache on revisits"
    assert r["circularSame"] and r["payrollSame"]
    assert _matches(r["circular"], expected) and r["circularLast"] == r["circular"]


def test_phone_and_desktop_preparation_never_modify_the_original_figure(results):
    r = results["preparationIsPure"]
    assert r["localFound"], "prepareFigure was not found in the local explorer page"
    assert {c["impl"] for c in r["cases"]} == {"app", "local"} and len(r["cases"]) == 2 * 4 * 6
    for c in r["cases"]:
        where = f"{c['impl']} {c['view']} {c['opts']}"
        assert c["unchanged"], f"{where}: the original figure was modified"
        assert c["newObject"] and c["repeatable"], where
        assert c["originalPayerSize"] == 30, where
        assert c["payerSize"] == (21 if c["opts"]["graphWidth"] < 560 else 30), where


def test_both_pages_share_the_same_prepare_figure():
    def extract(text):
        start = text.index("function prepareFigure(")
        return text[start:text.index("\n}\n", start) + 3]
    app = (ROOT / "src/fni/explorer/static_preview/app.js").read_text()
    assert extract(app) == extract(LOCAL_INDEX.read_text())
    assert "JSON.parse(JSON.stringify(original))" in extract(app)


def test_every_drawn_transfer_has_a_timeline_link_to_the_graph(results):
    views = results["timelineLinks"]
    assert len(views) == 6
    for key, r in views.items():
        assert r["buttons"] == r["edges"] == r["hover"], key     # one line button per drawn transfer, all in the graph
        assert r["inspectorLine"] == r["event"], key             # the inspector names the selected transaction's line
