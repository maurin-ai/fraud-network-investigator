"""`python -m fni window`: choose a whole-minute window and copy it, with a sidecar manifest."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .ingest import sha256_of
from .profile import choose_window, extract_window, profile_file
from .safety import assert_no_collision


def window_command(src: str, dest: str, max_rows: int, profile_dir: str | None) -> dict:
    src_p, dest_p = Path(src), Path(dest)
    side = dest_p.with_suffix(".window.json")
    linemap = dest_p.with_suffix(".linemap.csv")
    assert_no_collision([src_p], [dest_p, side, linemap])
    if profile_dir:
        prof = json.loads((Path(profile_dir) / "profile.json").read_text())
        with open(Path(profile_dir) / "per_minute.csv", newline="") as fh:
            r = csv.reader(fh)
            next(r)
            per_minute = [[m, int(n), int(l1)] for m, n, l1 in r]
        src_sha = sha256_of(src_p)
        if prof["source_sha256"] != src_sha:
            raise ValueError("profile.json was computed for a different file (SHA-256 mismatch)")
    else:
        prof = profile_file(src_p)
        per_minute, src_sha = prof["per_minute"], prof["source_sha256"]
    win = choose_window(per_minute, max_rows)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    copy = extract_window(src_p, dest_p, win["start_inclusive"], win["end_exclusive"], linemap)
    manifest = {
        "derived_from": {"path": str(src_p), "sha256": src_sha},
        "window": win,
        "copy": copy,
        "window_sha256": sha256_of(dest_p),
        "rows_match_profile": copy["rows_copied"] >= win["rows_expected"],
        "note": ("Rows copied verbatim. Count can exceed rows_expected only by rows the "
                 "profile rejected for non-timestamp reasons (they are kept so that ingest "
                 "reports them)."),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": f"fni {__version__}",
    }
    side.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
