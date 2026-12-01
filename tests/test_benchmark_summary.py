"""reports/benchmark-v1/summary.json: aggregate only, no paths or per-row data, regenerable."""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = ROOT / "reports/benchmark-v1/summary.json"


def test_summary_is_aggregate_and_free_of_local_paths():
    text = SUMMARY.read_text()
    assert not re.search(r"(/Users/|/home/|[A-Za-z]:\\\\)", text)
    assert "source_line" not in text
    s = json.loads(text)
    for k in ("dataset", "features", "partitions", "candidates", "thresholds", "validation", "test",
              "limitations", "sources"):
        assert k in s
    assert s["features"]["count"] == 27 and s["thresholds"]["operator"] == ">="
    assert all(not Path(v["path"]).is_absolute() and len(v["sha256"]) == 64 for v in s["sources"].values())
    # nothing longer than a handful of numbers: no per-row arrays
    def walk(o):
        if isinstance(o, list):
            assert len(o) <= 40
            for x in o:
                walk(x)
        elif isinstance(o, dict):
            for x in o.values():
                walk(x)
    walk(s)


@pytest.mark.skipif(not (ROOT / "outputs/ibm-hi-small/final_eval/test_results.json").exists(),
                    reason="frozen IBM results not present (clean checkout)")
def test_summary_equals_a_fresh_build_from_the_frozen_sources(monkeypatch):
    monkeypatch.chdir(ROOT)
    sys.path.insert(0, str(ROOT / "scripts"))
    import make_benchmark_summary as mbs
    assert mbs.build() == json.loads(SUMMARY.read_text())
