"""Third-party notices for the plotly.js bundle that the HTML reports embed (offline use).

The reports inline the whole plotly.js bundle shipped with the plotly Python package. The MIT and
BSD-3-Clause licenses of plotly.js and of the components bundled with it require their notices to
travel with every copy, including a single HTML file downloaded on its own. ``notices_html`` returns a
collapsible section with the full text of ``third_party/plotly_bundle_notices.txt``. It refuses to run
when the installed bundle is not byte-identical (SHA-256) to the bundle those notices were prepared for
(``third_party/plotly_bundle_inventory.json``), so an upgrade cannot silently publish HTML files with
stale notices. To refresh them: ``scripts/build_third_party_notices.py``.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

NOTICES_FILE = Path(__file__).parent / "third_party" / "plotly_bundle_notices.txt"
INVENTORY_FILE = Path(__file__).parent / "third_party" / "plotly_bundle_inventory.json"
NOTICED_PLOTLYJS_VERSION = "4.1.1"


class NoticesOutOfDate(RuntimeError):
    pass


def bundled_plotlyjs_version(js: str) -> str:
    m = re.search(r"plotly\.js v([0-9][0-9A-Za-z.\-]*)", js[:500])
    if not m:
        raise NoticesOutOfDate("cannot read the plotly.js version from the bundle header")
    return m.group(1)


def notices_text() -> str:
    return NOTICES_FILE.read_text(encoding="utf-8")


def notices_html(js: str) -> str:
    version = bundled_plotlyjs_version(js)
    inv = json.loads(INVENTORY_FILE.read_text(encoding="utf-8"))
    if version != NOTICED_PLOTLYJS_VERSION or hashlib.sha256(js.encode()).hexdigest() != inv["embedded_bundle_sha256"]:
        raise NoticesOutOfDate(
            f"the installed plotly.js bundle (v{version}) is not the bundle {NOTICES_FILE.name} was prepared for "
            f"(v{NOTICED_PLOTLYJS_VERSION}, sha256 {inv['embedded_bundle_sha256'][:12]}…); run "
            "scripts/build_third_party_notices.py before generating reports")
    return ('<details class="notices" id="third-party-notices"><summary>Third-party software notices: '
            f'plotly.js v{version} (MIT) and the packages bundled with it (MIT, BSD-3-Clause, ISC, Zlib)</summary>'
            f'<pre>{html.escape(notices_text())}</pre></details>')
