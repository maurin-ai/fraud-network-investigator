"""Rebuild the third-party notices for the plotly.js bundle embedded in the HTML reports.

Run by hand when the plotly Python package (and so the embedded plotly.js) changes. Needs network
access to unpkg.com, github.com / raw.githubusercontent.com. Uses curl (system TLS verification).

  PYTHONPATH=src .venv/bin/python scripts/build_third_party_notices.py

Evidence chain, recorded in src/fni/third_party/plotly_bundle_inventory.json:
1. The bundle that plotly.offline.get_plotlyjs() returns must be byte-identical to the published npm file
   plotly.js-dist-min@<version>/plotly.min.js (otherwise the script stops).
2. The packages actually bundled are read from the unminified build of the same release,
   plotly.js-dist@<version>/plotly.js: esbuild writes a "// node_modules/<package>/<file>" comment for
   every module it includes. Nested copies (node_modules/a/node_modules/b) are kept apart.
3. Each package's exact version comes from plotly.js's package-lock.json at tag v<version>.
4. License text, in this order of preference:
   a. license/copying/notice files in the npm package of that exact version (unpkg);
   b. the same files in the package's GitHub repository, at tag v<version> or <version>, else the
      default branch (master/main) -- the ref used is recorded;
   c. if no license file exists anywhere checked: the license statement of the package's own README
      (exact version) and the declared license and author in its package.json, together with the
      standard text of that license from SPDX. These packages are flagged "no license file published".
5. plotly.js's own license: LICENSE at tag v<version>.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "src/fni/third_party"
LICENSE_FILE = re.compile(r"^(licen[cs]e|copying|notice)([.\-_].*)?$", re.I)
SPDX_TEXT = "https://raw.githubusercontent.com/spdx/license-list-data/main/text/{}.txt"


def curl(url: str, dest: Path | None = None) -> tuple[int, str]:
    cmd = ["curl", "-sS", "-f", "-L", "--max-time", "90", url] + (["-o", str(dest)] if dest else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout


def must(url: str) -> str:
    rc, txt = curl(url)
    if rc:
        sys.exit(f"download failed ({rc}): {url}")
    return txt


def bundled_packages(unminified: str) -> list[tuple[str, str]]:
    seen: dict[tuple[str, str], None] = {}
    for p in re.findall(r"^\s*// (node_modules/\S+)", unminified, re.M):
        parts = p.split("/")
        i = len(parts) - 1 - parts[::-1].index("node_modules")
        name = parts[i + 1] + ("/" + parts[i + 2] if parts[i + 1].startswith("@") else "")
        seen.setdefault((name, "/".join(parts[:i])), None)
    return list(seen)


def repo_of(pkg_json: dict) -> tuple[str, str] | None:
    repo = pkg_json.get("repository")
    repo = repo.get("url") if isinstance(repo, dict) else repo
    m = re.search(r"github\.com[/:]([^/]+)/([^/#]+?)(?:\.git)?(?:#.*)?$", repo or "")
    return m.groups() if m else None


def readme_statement(spec: str, names: list[str]) -> str | None:
    readme = [n for n in names if re.match(r"^readme(\.md|\.markdown|\.txt)?$", n, re.I)]
    if not readme:
        return None
    rc, txt = curl(f"https://unpkg.com/{spec}/{readme[0]}")
    m = re.search(r"(?ims)^#+\s*licen[cs]e\s*$\n+(.{0,400}?)(?=^#|\Z)", txt) if rc == 0 else None
    return m.group(1).strip().split("\n\n")[0].strip() if m else None  # first paragraph only


def collect(row: dict, work: Path) -> dict:
    spec = f"{row['name']}@{row['version']}"
    rc, meta = curl(f"https://unpkg.com/{spec}/?meta")
    if rc:
        rc, meta = curl(f"https://unpkg.com/{spec}/?meta")
    if rc:
        return row | {"status": "ERROR: npm package metadata not reachable", "texts": []}
    names = [f["path"].lstrip("/") for f in json.loads(meta).get("files", []) if "/" not in f["path"].lstrip("/")]
    pkg = json.loads(must(f"https://unpkg.com/{spec}/package.json"))
    row = row | {"declared_license": pkg.get("license") or pkg.get("licenses"), "author": pkg.get("author")}
    texts = []
    for n in sorted(n for n in names if LICENSE_FILE.match(n)):
        rc, txt = curl(f"https://unpkg.com/{spec}/{n}")
        if rc == 0:
            texts.append({"source": f"https://unpkg.com/{spec}/{n}", "text": txt})
    if texts:
        return row | {"status": "license file in the npm package of this exact version", "texts": texts}
    gh = repo_of(pkg)
    if gh:
        owner, repo = gh
        for ref in (f"v{row['version']}", row["version"], "master", "main"):
            for fn in ("LICENSE", "LICENSE.md", "LICENSE.txt", "license", "license.md", "LICENCE"):
                rc, txt = curl(f"https://github.com/{owner}/{repo}/raw/{ref}/{fn}")
                if rc == 0 and txt.strip() and "<html" not in txt[:200].lower():
                    pinned = ref in (f"v{row['version']}", row["version"])
                    return row | {"status": ("license file in the GitHub repository at the version tag" if pinned else
                                             f"license file in the GitHub repository, default branch '{ref}' "
                                             "(not pinned to the bundled version)"),
                                  "texts": [{"source": f"https://github.com/{owner}/{repo}/blob/{ref}/{fn}", "text": txt}]}
    statement = readme_statement(spec, names)
    return row | {"status": "NO LICENSE FILE PUBLISHED (npm package and GitHub repository checked); declared "
                            "license from package.json, statement from the README of this version",
                  "readme_statement": statement, "texts": []}


def strip_line_ends(text: str) -> str:
    """Remove trailing spaces/tabs at line ends (some upstream texts have them); nothing else changes."""
    return "\n".join(line.rstrip(" \t") for line in text.split("\n"))


def main() -> int:
    from plotly.offline import get_plotlyjs
    import plotly

    js = get_plotlyjs()
    version = re.search(r"plotly\.js v([0-9][0-9A-Za-z.\-]*)", js[:300]).group(1)
    work = Path(tempfile.mkdtemp(prefix="fni-notices-"))
    rc, _ = curl(f"https://unpkg.com/plotly.js-dist-min@{version}/plotly.min.js", work / "min.js")
    npm_min = (work / "min.js").read_bytes() if rc == 0 else b""
    if hashlib.sha256(npm_min).digest() != hashlib.sha256(js.encode()).digest():
        sys.exit("the embedded bundle is not byte-identical to plotly.js-dist-min@" + version)
    unmin = must(f"https://unpkg.com/plotly.js-dist@{version}/plotly.js")
    lock = json.loads(must(f"https://raw.githubusercontent.com/plotly/plotly.js/v{version}/package-lock.json"))["packages"]
    rows = []
    for name, nest in bundled_packages(unmin):
        key = (nest + "/" if nest else "") + "node_modules/" + name
        e = lock[key]
        rows.append({"name": name, "version": e["version"], "lock_path": key, "lock_license": e.get("license")})
    with ThreadPoolExecutor(8) as ex:
        inv = list(ex.map(lambda r: collect(r, work), rows))
    missing_text = [r for r in inv if not r["texts"]]
    spdx = {}
    for r in missing_text:
        lic = r.get("declared_license") or r.get("lock_license")
        if isinstance(lic, str) and lic not in spdx:
            spdx[lic] = must(SPDX_TEXT.format(lic))
    plotly_license = must(f"https://raw.githubusercontent.com/plotly/plotly.js/v{version}/LICENSE")

    meta = {"generated": str(date.today()), "plotly_python": plotly.__version__, "plotly_js": version,
            "embedded_bundle_sha256": hashlib.sha256(js.encode()).hexdigest(),
            "evidence": {
                "bundle_identity": f"byte-identical to https://unpkg.com/plotly.js-dist-min@{version}/plotly.min.js",
                "bundled_modules": f"module comments of https://unpkg.com/plotly.js-dist@{version}/plotly.js",
                "versions": f"https://github.com/plotly/plotly.js/blob/v{version}/package-lock.json",
                "plotly_license": f"https://github.com/plotly/plotly.js/blob/v{version}/LICENSE"},
            "packages": [{k: v for k, v in r.items() if k != "texts"} | {"text_sources": [t["source"] for t in r["texts"]]}
                         for r in inv]}
    (OUT_DIR / "plotly_bundle_inventory.json").write_text(json.dumps(meta, indent=1, default=str) + "\n")
    (OUT_DIR / "plotly_bundle_notices.txt").write_text(render(version, plotly.__version__, js, plotly_license, inv, spdx))
    print(f"{len(inv)} bundled package instances; {len(missing_text)} without a published license file")
    return 0


def render(version, plotly_py, js, plotly_license, inv, spdx) -> str:
    sep = "\n\n" + "=" * 79 + "\n"
    n_nofile = sum(1 for r in inv if not r["texts"])
    head = f"""THIRD-PARTY SOFTWARE NOTICES — plotly.js v{version} bundle

The interactive HTML reports written by `fni demo` (outputs/*/network.html) embed the complete plotly.js
v{version} bundle from the plotly Python package {plotly_py}, so that they work offline. This notice is part of
every such HTML file and of THIRD_PARTY_NOTICES.md. The project's own code is under the MIT License (LICENSE).

How this list was established (scripts/build_third_party_notices.py; details and every source URL in
src/fni/third_party/plotly_bundle_inventory.json):
- the embedded bundle is byte-identical to the npm file plotly.js-dist-min@{version}/plotly.min.js;
- the bundled packages are the {len(inv)} package instances named by the module comments of the unminified
  build of the same release, plotly.js-dist@{version}/plotly.js;
- versions come from plotly.js's package-lock.json at tag v{version};
- texts are reproduced verbatim except that trailing spaces at line ends are removed;
- license texts come from the npm package of each exact version; otherwise from the package's GitHub
  repository (the ref is given; a default branch is not pinned to the bundled version); otherwise, for the
  {n_nofile} packages that publish no license file, from the declared license and author in package.json,
  the license statement in the package's README, and the standard license text from SPDX.
"""
    inv_lines = ["Inventory (package@version — license — source of the text)", ""]
    for r in inv:
        lic = r.get("declared_license") or r.get("lock_license")
        src = r["texts"][0]["source"] if r["texts"] else "no license file published; see section 4"
        inv_lines.append(f"- {r['name']}@{r['version']} — {lic} — {src}")
    parts = [head, "\n".join(inv_lines),
             f"1. plotly.js v{version}\n\nBundle header (verbatim):\n" + js[:js.index("*/") + 2]
             + f"\n\nLICENSE at tag v{version} (verbatim):\n\n" + plotly_license.strip()]
    groups: dict[str, list[str]] = {}
    for r in inv:
        for t in r["texts"]:
            groups.setdefault(t["text"].strip(), []).append(f"{r['name']}@{r['version']} ({t['source']})")
    body = ["2. License texts of the bundled packages (verbatim; packages with an identical text are grouped)"]
    for text, who in groups.items():
        body.append("--- " + "; ".join(who) + "\n\n" + text)
    parts.append("\n\n".join(body))
    nofile = ["4. Packages that publish no license file", "",
              "The npm package of the exact version and the GitHub repository (version tags and default branch) were",
              "checked. Shown: the license and author declared in package.json, and the README's license statement",
              "(exact version). The standard text of the declared license follows each group.", ""]
    for lic in sorted(spdx):
        for r in inv:
            if not r["texts"] and (r.get("declared_license") or r.get("lock_license")) == lic:
                a = r.get("author")
                a = a.get("name") if isinstance(a, dict) else a
                a = re.sub(r"\s*<[^>]*>", "", a or "not stated").strip()
                st = (r.get("readme_statement") or "no license statement in the README").replace("\n", " ")
                nofile.append(f"- {r['name']}@{r['version']}: declared {lic}; author (package.json): {a}; README: \"{st}\"")
        nofile += ["", f"Standard {lic} text (SPDX, https://spdx.org/licenses/{lic}.html):", "", spdx[lic].strip(), ""]
    comments = [c.replace("\\n", "\n") for c in re.findall(r"/\*[\s\S]*?\*/", js)]
    kept = []
    for c in comments:
        if re.search(r"licen[sc]e|copyright|\(c\)", c, re.I) and len(c) < 2000 and c not in kept:
            kept.append(c)
    parts.append("3. License comments preserved inside the bundle (verbatim)\n\n" + "\n\n".join(kept))
    parts.append("\n".join(nofile).rstrip())
    text = strip_line_ends(sep.join(parts)) + "\n"
    if "</script" in text.lower() or "</pre" in text.lower():
        raise SystemExit("notice text contains an HTML end tag")
    return text


if __name__ == "__main__":
    sys.exit(main())
