"""Third-party notices travel with every HTML report that embeds plotly.js (offline)."""

import re
from pathlib import Path

import pytest
from plotly.offline import get_plotlyjs

from fni.notices import (NOTICED_PLOTLYJS_VERSION, NoticesOutOfDate, bundled_plotlyjs_version, notices_html,
                         notices_text)
from fni.pipeline import run

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = [
    "Copyright (c) 2016-2024 Plotly Technologies Inc.",            # plotly.js v4.1.1 LICENSE
    "The above copyright notice and this permission notice shall be included in",
    "Copyright (c) 2023, MapLibre contributors",                   # maplibre-gl-js v6.9.0 LICENSE.txt
    "Redistributions in binary form must reproduce the above copyright notice",
    "Copyright (c) 2020, Mapbox", "Copyright (C) 2011 by Evan Wallace", "Copyright 2010-2016 Mike Bostock",
    "Copyright 2008 Fair Oaks Labs, Inc.",                         # ieee754 (BSD-3-Clause)
    "Sean Connelly", "Jon Schlinkert", "Sindre Sorhus", "Feross Aboukhadijeh", "Kyle Simpson",
    "Joyent, Inc. and other Node contributors",
]


def test_installed_bundle_is_the_version_the_notices_cover():
    assert bundled_plotlyjs_version(get_plotlyjs()) == NOTICED_PLOTLYJS_VERSION


def test_every_license_comment_preserved_in_the_bundle_is_reproduced():
    text = notices_text()
    comments = [c.replace("\\n", "\n") for c in re.findall(r"/\*[\s\S]*?\*/", get_plotlyjs())]
    kept = [c for c in comments if re.search(r"licen[sc]e|copyright|\(c\)", c, re.I) and len(c) < 2000]
    assert kept, "the bundle should carry some license comments"
    for c in kept:  # verbatim, except trailing spaces at line ends (removed for the whole notice)
        assert "\n".join(line.rstrip(" \t") for line in c.split("\n")) in text


def test_notices_contain_the_full_license_texts():
    text = notices_text()
    for needle in REQUIRED:
        assert needle in text, needle


def test_root_notices_file_carries_the_embedded_text_verbatim():
    assert notices_text() in (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")


def test_generator_refuses_a_bundle_version_without_notices():
    with pytest.raises(NoticesOutOfDate):
        notices_html("/**\n* plotly.js v9.9.9\n*/")


def _assert_standalone_report(page: str):
    assert 'id="third-party-notices"' in page
    import html
    assert html.escape(notices_text()) in page  # the complete, current notices travel with the file
    for needle in REQUIRED[:4]:
        assert needle in page.replace("&quot;", '"').replace("&#x27;", "'")
    assert not re.search(r"<script[^>]+src=", page), "the report must not load scripts from the network"
    assert "plotly.js v" + NOTICED_PLOTLYJS_VERSION in page


def test_newly_generated_report_embeds_the_notices_and_stays_offline(tmp_path):
    run(str(ROOT / "data/synthetic/fni-synthetic-v1_trans.csv"), str(tmp_path / "demo"))
    _assert_standalone_report((tmp_path / "demo" / "network.html").read_text(encoding="utf-8"))


@pytest.mark.parametrize("folder", ["demo-synthetic", "demo-synthetic-focus", "demo-synthetic-edge-budget"])
def test_committed_reports_embed_the_notices(folder):
    _assert_standalone_report((ROOT / "outputs" / folder / "network.html").read_text(encoding="utf-8"))


def test_inventory_is_bound_to_the_embedded_bundle_and_covers_every_package():
    import hashlib
    import json
    from fni.notices import INVENTORY_FILE
    inv = json.loads(INVENTORY_FILE.read_text(encoding="utf-8"))
    assert inv["embedded_bundle_sha256"] == hashlib.sha256(get_plotlyjs().encode()).hexdigest()
    text = notices_text()
    assert len(inv["packages"]) == 165
    for p in inv["packages"]:
        assert f"{p['name']}@{p['version']}" in text, p["name"]
        if p["text_sources"]:
            assert "NO LICENSE FILE" not in p["status"]
        else:  # declared-only packages are explicitly listed with their declaration
            assert p["status"].startswith("NO LICENSE FILE PUBLISHED")
            assert f"- {p['name']}@{p['version']}: declared " in text
