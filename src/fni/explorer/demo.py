"""Self-contained explorer demo on FNI synthetic demonstration data (NOT IBM data).

``build_demo`` regenerates the project's deterministic synthetic sample (``fni.synthetic``), validates it
with the normal ingestion rules, and writes a separate, demo-only SQLite database with the explorer's
schema. It needs no IBM file, no model, no frozen evaluation output and no network.

What the demo database contains, and what it deliberately does not:
* ``tx``: every accepted row of the demo CSV; ``source_line`` is the physical line of that CSV, so every
  transfer stays traceable. ``partition`` is ``demo``.
* ``labels``: the generator's designed ground truth ("Is Laundering" column). As in the benchmark index it
  is a separate table that normal connections cannot read (SQLite authorizer); only an explicit,
  retrospective reveal reads it.
* ``scored`` and ``features`` exist (same schema as the benchmark) but are EMPTY: there is no model in
  the demo, so no score or decision is shown rather than an invented one.
* ``meta``: ``mode = demo``, the dataset identity and the three guided cases. The server switches to demo
  behaviour from this key; it never reads benchmark artifacts in demo mode.

Guided cases are authored examples of transaction structures, chosen by hand from the generator's
design. They are not cases found by a model, and a structure alone is not evidence of wrongdoing.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from ..ingest import load_transactions, sha256_of
from ..safety import OutputCollisionError, _same, assert_no_collision, assert_no_input_inside
from ..synthetic import DATASET_VERSION, DEFAULT_SEED, generate
from .index import DEFAULT_PATHS, INDEXES, SCHEMA

DEMO_PORT = 8810                       # the benchmark explorer uses 8800
DEFAULT_OUT = "outputs/explorer-demo"
DB_NAME = "explorer-demo.sqlite"
DATASET_LABEL = "FNI synthetic demonstration data — not IBM data"
CSV_NAME = f"{DATASET_VERSION}_trans.csv"
TRUTH_NAME = f"{DATASET_VERSION}_ground_truth.json"

# Repository files and folders the demo must never overwrite or write into.
PROTECTED_FILES = [*DEFAULT_PATHS.values(), "data/synthetic/" + CSV_NAME, "data/synthetic/" + TRUTH_NAME,
                   "reports/benchmark-v1/summary.json", "configs/hgb_hi_small_v1.json",
                   "data/interim/ibm/explorer.sqlite", "data/interim/ibm/explorer.sqlite.json"]
PROTECTED_DIRS = ["data/raw", "data/interim", "models", "outputs/ibm-hi-small", "data/synthetic", "src", "tests",
                  "configs", "reports", "docs"]

# Authored guided cases. ``event`` is a line of the demo CSV; ``structure`` lists the lines that form the
# structure (all strictly earlier than the event's minute, except the event itself). Titles are neutral.
GUIDED_CASES = [
    {"id": "circular", "title": "Circular transfers", "event": 123, "structure": [98, 110, 119, 123],
     "limits": {"hops": 2, "max_edges": 60, "max_nodes": 30},
     "summary": "Four accounts pass a similar, slightly decreasing USD amount around a loop; the selected "
                "transfer returns the money to the account that started it.",
     "inspect": ["Follow the arrows: each leg goes from one account to the next, and this transfer closes the loop.",
                 "Compare amounts and times along the loop in the timeline.",
                 "Hops = 2 is needed to see the legs that do not touch this payer or payee directly.",
                 "Circular flows also occur legitimately (for example internal treasury moves)."]},
    {"id": "collection-hub", "title": "Transfers accumulating at a collection hub", "event": 174,
     "structure": [166, 168, 169, 171, 172, 173, 174], "limits": {"hops": 1, "max_edges": 60, "max_nodes": 30},
     "summary": "Several different accounts send similar cash amounts to the same account within a few hours; "
                "the selected transfer is the last of them.",
     "inspect": ["Count the distinct payers into the payee and how close in time the deposits are.",
                 "Compare amounts and the payment format in the timeline.",
                 "Check the per-currency summary for the payee.",
                 "Merchants and collection accounts receive many payments for ordinary reasons."]},
    {"id": "payroll-like", "title": "Payroll-like distribution to multiple recipients", "event": 348,
     "structure": [341, 342, 343, 344, 345, 346, 347, 348], "limits": {"hops": 1, "max_edges": 60, "max_nodes": 30},
     "summary": "One account sends ACH payments of similar size to several different recipients on the same "
                "morning; the selected transfer is the last of them.",
     "inspect": ["Count the recipients and the spread of amounts.",
                 "Two payments share one minute (09:07): both are earlier than this event, so both are shown.",
                 "Compare with the collection-hub case: the direction of the flow is reversed.",
                 "A one-to-many shape on its own does not show why payments were made."]},
]
NOTES = [
    "This is FNI synthetic demonstration data, generated for this project. It is not IBM data and not real people.",
    "There is no model in this demo: no score or decision exists, and none is shown.",
    "Guided cases are authored examples of transaction structures, not cases detected by a model. "
    "A structure alone is not evidence of wrongdoing.",
    "The generator's designed labels are hidden by default and can be revealed retrospectively per case.",
]


def _guard(out: Path, root: Path, outputs: list[Path]) -> None:
    """Refuse, before any write, outputs that alias repository data or lie inside protected folders."""
    files = [root / p for p in PROTECTED_FILES]
    dirs = [root / d for d in PROTECTED_DIRS]
    assert_no_collision(files + dirs, outputs)
    for o in outputs:
        anc = [o.resolve().parent, *o.resolve().parent.parents]
        for d in dirs:
            if any(_same(a, d) for a in anc):
                raise OutputCollisionError(f"Output {o} lies inside protected folder {d}; choose another --out.")
    assert_no_input_inside(files, [out])


def build_demo(out_dir: str | Path = DEFAULT_OUT, root: str | Path = ".", seed: int = DEFAULT_SEED) -> dict:
    """Build the demo CSV, ground truth, database and manifest. Deterministic for a given seed.

    Everything is prepared and validated in a fresh, private staging folder inside ``out_dir`` first: the CSV
    is ingested, the database built, the guided cases verified and the database closed. Only then are the four
    files moved into place (``os.replace``). Any failure before that point leaves a previously published demo
    complete and consistent (CSV, database and the CSV hash it records), and removes only the staging folder
    this call created."""
    import shutil
    import tempfile

    out, root = Path(out_dir), Path(root)
    csv_p, truth_p, db_p = out / "data" / CSV_NAME, out / "data" / TRUTH_NAME, out / DB_NAME
    manifest_p = out / "explorer-demo.json"
    final = [csv_p, truth_p, db_p, manifest_p]
    _guard(out, root, final)                         # before anything is created
    out.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".build-", dir=out))   # new, private folder: no pre-existing names
    try:
        s_csv, s_truth, s_db, s_man = (stage / CSV_NAME, stage / TRUTH_NAME, stage / DB_NAME, stage / "manifest.json")
        text, truth = generate(seed)
        s_csv.write_text(text, encoding="utf-8", newline="")
        s_truth.write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")
        ing = load_transactions(s_csv)
        rep = {**ing.report(), "source_path": f"data/{CSV_NAME}"}
        dataset, cases = _build_db(s_db, ing, rep, seed)
        if sha256_of(s_csv) != dataset["source_csv_sha256"]:
            raise RuntimeError("staged CSV does not match the hash recorded in the staged database")
        manifest = {"mode": "demo", "database": DB_NAME, "dataset": dataset, "ingestion": rep,
                    "guided_cases": [c["id"] for c in cases]}
        s_man.write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")
        # --- publish: every file is complete and validated; each move is atomic
        csv_p.parent.mkdir(parents=True, exist_ok=True)
        for src, dst in ((s_csv, csv_p), (s_truth, truth_p), (s_db, db_p), (s_man, manifest_p)):
            os.replace(src, dst)
    finally:
        shutil.rmtree(stage, ignore_errors=True)    # only the staging folder this call created
    return manifest


def _build_db(db_path: Path, ing, rep: dict, seed: int) -> tuple[dict, list[dict]]:
    """Write and validate the demo database at ``db_path`` (a new file). The connection is always closed."""
    t0 = min(t.timestamp for t in ing.accepted)
    rows = sorted(ing.accepted, key=lambda t: t.line_no)
    dataset = {"name": DATASET_LABEL, "short_name": "FNI synthetic demo", "version": DATASET_VERSION,
               "nature": "synthetic transactions generated by this project (fni.synthetic); not IBM data",
               "generator": "fni.synthetic.generate", "seed": seed, "source_file": f"data/{CSV_NAME}",
               "source_csv_sha256": rep["source_sha256"],
               "source_csv_sha256_origin": "computed from the demo CSV when the demo was built",
               "source_identifier": f"{DATASET_VERSION}:seed={seed}",
               "attribution": "FNI synthetic demonstration data, generated by the Fraud Network Investigator "
                              "project's code (fni.synthetic). Contains no IBM data.",
               "license": {"name": "MIT License (the Fraud Network Investigator project's license)",
                           "spdx": "MIT", "url": "https://spdx.org/licenses/MIT.html"},
               "rows_read": rep["rows_read"], "accepted": rep["accepted"], "rejected": rep["rejected"],
               "first": min(t.timestamp for t in rows).strftime("%Y-%m-%d %H:%M"),
               "last": max(t.timestamp for t in rows).strftime("%Y-%m-%d %H:%M"),
               "labels_note": "Designed ground truth of the generator ('Is Laundering' column), hidden by "
                              "default; not a prediction and not an investigation outcome."}
    cases = [dict(c) for c in GUIDED_CASES]
    meta = {"mode": "demo", "dataset": dataset, "guided_cases": cases, "notes": NOTES}
    con = sqlite3.connect(db_path)
    try:
        con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
        con.executemany("INSERT INTO tx VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (t.line_no, int((t.timestamp - t0).total_seconds() // 60), t.timestamp.strftime("%Y-%m-%d %H:%M"),
             t.source, t.target, str(t.amount_paid), t.payment_currency, str(t.amount_received),
             t.receiving_currency, t.payment_format, "demo") for t in rows])
        con.executemany("INSERT INTO labels VALUES (?,?)", [(t.line_no, int(t.label)) for t in rows])
        con.executemany("INSERT INTO meta VALUES (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
        con.executescript(INDEXES)
        con.commit()
        _verify_cases(con, cases)
    finally:
        con.close()
    return dataset, cases


def _verify_cases(con: sqlite3.Connection, cases: list[dict]) -> None:
    """Each guided case must open an existing transaction whose structure is visible in its context."""
    from . import api
    con.row_factory = sqlite3.Row
    for c in cases:
        ev = con.execute(f"SELECT {api.TX_COLS} FROM tx WHERE source_line = ?", (c["event"],)).fetchone()
        if ev is None:
            raise RuntimeError(f"guided case {c['id']}: line {c['event']} is not an accepted transaction")
        ctx = api.context(con, dict(ev), **c["limits"])
        shown = {e["source_line"] for e in ctx["edges"]}
        missing = [line for line in c["structure"] if line not in shown]
        if missing:
            raise RuntimeError(f"guided case {c['id']}: structure lines {missing} not in the bounded context")
    con.row_factory = None
