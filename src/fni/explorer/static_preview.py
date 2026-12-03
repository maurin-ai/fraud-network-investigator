"""Static browser preview of the explorer demo, for GitHub Pages (no server, no network).

``export_static`` builds the FNI synthetic demo in a private temporary folder (``demo.build_demo``), then
PRECOMPUTES a small, explicit set of views with the same code the local explorer uses:

* for each of the three guided cases and each supported view (1 hop, 2 hops; fixed budgets): the case
  (``api.case``: temporal context, limits, per-currency summaries), its graph (``graphview.figure``) and its
  reports (``report.build_report`` / ``render_html``);
* label-free files by default; the retrospective labels and the labelled reports are separate files that the
  page loads only after an explicit reveal.

Nothing is computed in JavaScript: the page only displays these JSON files. The site contains no IBM record,
no model, no SQLite database and no frozen evaluation artifact. All URLs are relative, so the site works under
any prefix (for example ``https://<user>.github.io/fraud-network-investigator/``); navigation uses the URL hash,
so refreshing a case page works on a static host.

The site is written to a staging folder next to the output, validated (``validate_site``), and only then moved
into place. An existing output folder is replaced only if it is a previous preview (it carries
``preview-manifest.json`` written by this exporter); anything else is refused, never deleted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from ..safety import OutputCollisionError, _same
from . import api
from .demo import DB_NAME, PROTECTED_DIRS, PROTECTED_FILES, _guard, build_demo
from .graphview import figure
from .report import build_report, render_html

GENERATOR = "fni explorer-static"
DEFAULT_OUT = "outputs/explorer-static"
VIEWS = [{"id": "hop1", "label": "1 hop: payer and payee", "hops": 1, "max_edges": 60, "max_nodes": 30},
         {"id": "hop2", "label": "2 hops: + their counterparties", "hops": 2, "max_edges": 60, "max_nodes": 30}]
REPO_URL = "https://github.com/maurin-ai/fraud-network-investigator"
LOCAL_APP_URL = REPO_URL + "#a2-explorer-demo-guided-cases-on-fni-synthetic-data-no-download"
STATIC_DIR = Path(__file__).parent / "static_preview"
MAX_SITE_BYTES = 15 * 1024 * 1024
FORBIDDEN_SUFFIXES = (".sqlite", ".db", ".npy", ".joblib", ".pkl", ".parquet")


class PreviewError(RuntimeError):
    pass


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def _protect(out: Path, root: Path) -> None:
    """Before anything is written: the preview folder must not alias, contain or sit inside source or
    benchmark locations."""
    _guard(out, root, [out / "index.html", out / "preview-manifest.json"])
    for d in [root / p for p in PROTECTED_DIRS + ["outputs/ibm-hi-small", ".git", ".github"]]:
        for anc in (d.resolve(), *d.resolve().parents):
            if _same(anc, out):
                raise OutputCollisionError(f"Output {out} would contain protected location {d}; choose another --out.")


def _build_site(site: Path, root: Path) -> dict:
    from plotly.offline import get_plotlyjs

    from ..notices import notices_html, notices_text

    js = get_plotlyjs()
    notices_html(js)  # refuses unless the bundle is the one the notices were verified for (SHA-256)
    with tempfile.TemporaryDirectory(prefix="fni-static-demo-") as tmp:
        build_demo(Path(tmp) / "demo", root=root)
        db = Path(tmp) / "demo" / DB_NAME
        con = api.connect(db)
        try:
            ov = api.demo_overview(con)
        finally:
            con.close()
        ds = ov["dataset"]
        (site / "data").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(tmp) / "demo" / ds["source_file"], site / "data" / Path(ds["source_file"]).name)
        cases_out = []
        for g in ov["guided_cases"]:
            views = []
            for v in VIEWS:
                lim = {k: v[k] for k in ("hops", "max_edges", "max_nodes")}
                key = f"{g['id']}-{v['id']}"
                case = api.case(db, g["event"], **lim)                       # label-free selection
                fig = json.loads(figure(case["context"]).to_json())
                _write_json(site / "data/cases" / f"{key}.json",
                            {"view": v["id"], "limits": lim, "guided_case": g, "case": case, "figure": fig})
                rep = build_report(case, ds, "demo", g)
                _write_json(site / "reports" / f"fni-case-{key}.json", rep)
                (site / "reports" / f"fni-case-{key}.html").write_text(render_html(rep), encoding="utf-8")
                revealed = api.case(db, g["event"], **lim, reveal_labels=True)   # explicit, separate files
                _write_json(site / "data/labels" / f"{key}.json", {"view": v["id"], "source_line": g["event"],
                                                                   "simulator_label": revealed["simulator_label"]})
                rep_l = build_report(revealed, ds, "demo", g)
                _write_json(site / "reports" / f"fni-case-{key}-with-labels.json", rep_l)
                (site / "reports" / f"fni-case-{key}-with-labels.html").write_text(render_html(rep_l), encoding="utf-8")
                views.append({**v, "data": f"data/cases/{key}.json", "labels": f"data/labels/{key}.json",
                              "report_html": f"reports/fni-case-{key}.html", "report_json": f"reports/fni-case-{key}.json",
                              "report_html_labels": f"reports/fni-case-{key}-with-labels.html",
                              "report_json_labels": f"reports/fni-case-{key}-with-labels.json",
                              "counts": {"accounts": case["context"]["counts"]["nodes_shown"],
                                         "earlier_transfers": case["context"]["counts"]["history_edges_shown"]}})
            cases_out.append({**{k: g[k] for k in ("id", "title", "summary", "inspect", "structure", "event")},
                              "default_view": "hop2" if g["limits"]["hops"] == 2 else "hop1", "views": views})
    overview = {
        "project": "Fraud Network Investigator", "preview": "Static preview of the explorer demo",
        "dataset": ds, "transactions": ov["transactions"], "accounts": ov["accounts"], "currencies": ov["currencies"],
        "notes": ov["notes"], "model": ov["model"], "cases": cases_out,
        "supported_views": [{k: v[k] for k in ("id", "label", "hops", "max_edges", "max_nodes")} for v in VIEWS],
        "source_csv": "data/" + Path(ds["source_file"]).name,
        "links": {"repository": REPO_URL, "local_app": LOCAL_APP_URL, "notices": "notices.html"},
    }
    _write_json(site / "data/overview.json", overview)
    (site / "assets").mkdir(exist_ok=True)
    (site / "assets/plotly.min.js").write_text(js, encoding="utf-8")
    for name in ("index.html", "app.js", "style.css", "PublicSans.ttf", "PublicSans-OFL.txt"):
        dst = site / ("index.html" if name == "index.html" else f"assets/{name}")
        shutil.copyfile(STATIC_DIR / name, dst)
    text = notices_text()
    (site / "THIRD_PARTY_NOTICES.txt").write_text(text, encoding="utf-8")
    import html as _h
    (site / "notices.html").write_text(
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,"
        "initial-scale=1\"><title>Third-party notices — FNI static preview</title></head><body style=\"font:13px/1.45 "
        "system-ui,sans-serif;max-width:980px;margin:20px auto;padding:0 16px\"><p><a href=\"./\">← Back to the preview</a> · "
        "<a href=\"THIRD_PARTY_NOTICES.txt\">plain text</a></p><h1>Third-party software notices</h1><p>This site bundles "
        "plotly.js and the packages built into it. Their licenses and notices follow, verbatim.</p><pre style=\"white-space:"
        f"pre-wrap\">{_h.escape(text)}</pre></body></html>\n", encoding="utf-8")
    if not (root / "LICENSE").is_file():
        raise PreviewError(f"{root / 'LICENSE'} not found: run the export from the project checkout")
    shutil.copyfile(root / "LICENSE", site / "LICENSE.txt")
    files = sorted(p for p in site.rglob("*") if p.is_file())
    manifest = {"generator": GENERATOR, "dataset": {k: ds[k] for k in ("name", "version", "source_identifier",
                                                                      "source_csv_sha256")},
                "plotly_js_sha256": hashlib.sha256(js.encode()).hexdigest(), "views": [v["id"] for v in VIEWS],
                "cases": [c["id"] for c in cases_out],
                "files": {str(p.relative_to(site)): {"bytes": p.stat().st_size, "sha256": _sha(p)} for p in files}}
    _write_json(site / "preview-manifest.json", manifest)
    return manifest


def validate_site(site: str | Path) -> dict:
    """Checks the generated site before it replaces a published preview. Raises PreviewError."""
    site = Path(site)
    problems = []
    man_p = site / "preview-manifest.json"
    if not man_p.is_file():
        raise PreviewError("preview-manifest.json is missing")
    man = json.loads(man_p.read_text())
    total = 0
    for p in site.rglob("*"):
        rel = str(p.relative_to(site))
        if p.is_symlink():
            problems.append(f"symbolic link: {rel}")
        elif p.is_file():
            total += p.stat().st_size
            if p.stat().st_nlink != 1:
                problems.append(f"hard link: {rel}")
            if p.name.startswith(".") or any(part.startswith(".") for part in p.relative_to(site).parts):
                problems.append(f"hidden file: {rel}")
            if p.suffix in FORBIDDEN_SUFFIXES:
                problems.append(f"not allowed in the site: {rel}")
            if p != man_p and rel not in man["files"]:
                problems.append(f"file not in the manifest: {rel}")
            elif p != man_p and man["files"][rel]["sha256"] != _sha(p):
                problems.append(f"file changed after the manifest: {rel}")
    for rel in man["files"]:
        if not (site / rel).is_file():
            problems.append(f"missing file: {rel}")
    if total > MAX_SITE_BYTES:
        problems.append(f"site is {total} bytes, above {MAX_SITE_BYTES}")
    ov = json.loads((site / "data/overview.json").read_text())
    csv_p = site / ov["source_csv"]
    if not csv_p.is_file() or _sha(csv_p) != ov["dataset"]["source_csv_sha256"]:
        problems.append("the bundled demo CSV does not match the dataset's source_csv_sha256")
    if "not IBM data" not in ov["dataset"]["name"]:
        problems.append("the dataset is not identified as FNI synthetic data, not IBM data")
    if ov["model"]["available"] is not False:
        problems.append("the preview must state that no model exists")
    for c in ov["cases"]:
        for v in c["views"]:
            payload = json.loads((site / v["data"]).read_text())
            case = payload["case"]
            if not (payload["guided_case"]["event"] == case["source_line"] == c["event"]):
                problems.append(f"{c['id']}/{v['id']}: guided case not bound to its transaction")
            if case["simulator_label"] != {"revealed": False}:
                problems.append(f"{c['id']}/{v['id']}: default payload carries labels")
            if case["model_decision"] is not None:
                problems.append(f"{c['id']}/{v['id']}: a model decision appears in the demo")
            for key in ("report_json", "report_html"):
                txt = (site / v[key]).read_text()
                if "retrospective_simulator_labels" in txt or "Retrospective section" in txt:
                    problems.append(f"{v[key]}: default report carries labels")
            if "retrospective_simulator_labels" not in (site / v["report_json_labels"]).read_text():
                problems.append(f"{v['report_json_labels']}: labelled report lacks the retrospective section")
            if json.loads((site / v["labels"]).read_text())["simulator_label"].get("revealed") is not True:
                problems.append(f"{v['labels']}: label file is not a revealed label set")
    for name in ("index.html", "assets/app.js", "assets/style.css", "notices.html"):
        txt = (site / name).read_text()
        if re.search(r"(?:src|href)\s*=\s*[\"'](?:/|https?:|//)", txt) and name != "notices.html":
            # the only absolute links allowed are plain anchors to the repository, written by app.js
            for m in re.finditer(r"(?:src|href)\s*=\s*[\"']((?:/|https?:|//)[^\"']*)", txt):
                if not m.group(1).startswith(REPO_URL):
                    problems.append(f"{name}: non-relative reference {m.group(1)}")
        if re.search(r"<script[^>]+src\s*=\s*[\"'](?:https?:|//|/)", txt):
            problems.append(f"{name}: script loaded from outside the site")
        if re.search(r"fetch\(\s*[\"'`](?:/|https?:)", txt):
            problems.append(f"{name}: absolute fetch URL")
    notices = (site / "THIRD_PARTY_NOTICES.txt").read_text()
    from ..notices import notices_text
    if notices != notices_text() or "Plotly" not in notices:
        problems.append("third-party notices missing or different from the verified notices")
    if problems:
        raise PreviewError("static preview failed validation:\n  " + "\n  ".join(problems))
    return {"files": len(man["files"]) + 1, "bytes": total}


def export_static(out_dir: str | Path = DEFAULT_OUT, root: str | Path = ".") -> dict:
    """Build, validate and publish the static preview into ``out_dir`` (see the module docstring)."""
    out, root = Path(out_dir), Path(root)
    _protect(out, root)
    if out.exists() or out.is_symlink():
        if out.is_symlink() or not out.is_dir():
            raise OutputCollisionError(f"{out} exists and is not a preview folder; refusing to replace it.")
        prev = out / "preview-manifest.json"
        try:
            ok = json.loads(prev.read_text()).get("generator") == GENERATOR
        except (OSError, ValueError):
            ok = False
        if not ok:
            raise OutputCollisionError(f"{out} exists but was not written by `{GENERATOR}`; refusing to replace it.")
    out.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{out.name}-build-", dir=out.parent))
    old = None
    try:
        _build_site(stage, root)
        info = validate_site(stage)
        if out.exists():
            old = Path(tempfile.mkdtemp(prefix=f".{out.name}-old-", dir=out.parent))
            os.replace(out, old / "site")
        os.replace(stage, out)
    except BaseException:
        if old is not None and (old / "site").exists() and not out.exists():
            os.replace(old / "site", out)           # put the previous preview back
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
    return info
