"""Chronological train/validation/test split REPORT (no model training here).

Rules (see docs/ML_PROTOCOL.md):
* Transactions are ordered by timestamp. All transactions that share a
  timestamp go to the SAME partition: same-minute events have no known order,
  so cutting between them would invent one.
* A timestamp group goes to the partition whose quota was not yet filled when
  the group starts (cumulative count BEFORE the group). Partitions can
  therefore differ slightly from the requested fractions.
* Exact duplicate rows share their timestamp, so they can never cross a
  boundary. "Repeated transfers" (same payer, payee, amounts, currencies and
  format at different times) can cross; they are counted, not removed.
* Each partition reports whether it contains both classes. When one does not,
  the split is flagged ``insufficient_for_evaluation`` and no metric may be
  reported for that partition.
"""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

from .ingest import IngestResult, Transaction, load_transactions

PARTITIONS = ("train", "validation", "test")


def chronological_split(txs: list[Transaction], fractions=(0.70, 0.15, 0.15)) -> dict[str, list[Transaction]]:
    if len(fractions) != 3 or any(f < 0 for f in fractions) or abs(sum(fractions) - 1) > 1e-9:
        raise ValueError("fractions must be three non-negative numbers summing to 1")
    ordered = sorted(txs, key=lambda t: (t.timestamp, t.line_no))
    n = len(ordered)
    limits = (fractions[0] * n, (fractions[0] + fractions[1]) * n)
    parts: dict[str, list[Transaction]] = {p: [] for p in PARTITIONS}
    done = 0
    for _, group in groupby(ordered, key=lambda t: t.timestamp):
        group = list(group)
        name = "train" if done < limits[0] else ("validation" if done < limits[1] else "test")
        parts[name].extend(group)
        done += len(group)
    return parts


def _repeat_key(t: Transaction) -> tuple:
    return (t.source, t.target, t.amount_paid, t.payment_currency, t.amount_received,
            t.receiving_currency, t.payment_format)


def split_report(result: IngestResult, fractions=(0.70, 0.15, 0.15)) -> tuple[dict, dict[str, list[Transaction]]]:
    parts = chronological_split(result.accepted, fractions)
    per: dict[str, dict] = {}
    for name, txs in parts.items():
        labels = Counter(t.label for t in txs)
        both = labels.get(0, 0) > 0 and labels.get(1, 0) > 0
        per[name] = {
            "transactions": len(txs),
            "label_1": labels.get(1, 0),
            "label_0": labels.get(0, 0),
            "unlabeled": labels.get(None, 0),
            "share_label_1": round(labels.get(1, 0) / len(txs), 4) if txs else None,
            "first_timestamp": txs[0].timestamp.isoformat(sep=" ", timespec="minutes") if txs else None,
            "last_timestamp": txs[-1].timestamp.isoformat(sep=" ", timespec="minutes") if txs else None,
            "distinct_timestamps": len({t.timestamp for t in txs}),
            "has_both_classes": both,
            "metrics_allowed": both,
        }

    # Boundary checks: strictly increasing time across partitions, no shared timestamp.
    ts_part: dict = defaultdict(set)
    for name, txs in parts.items():
        for t in txs:
            ts_part[t.timestamp].add(name)
    shared_ts = sum(1 for v in ts_part.values() if len(v) > 1)

    exact = defaultdict(set)
    repeats = defaultdict(set)
    for name, txs in parts.items():
        for t in txs:
            exact[(t.timestamp, *_repeat_key(t), t.label)].add(name)
            repeats[_repeat_key(t)].add(name)

    insufficient = [p for p in PARTITIONS if not per[p]["has_both_classes"]]
    report = {
        "requested_fractions": dict(zip(PARTITIONS, fractions)),
        "rule": "chronological; whole timestamp groups per partition; ties never split",
        "partitions": per,
        "timestamps_shared_across_partitions": shared_ts,
        "exact_duplicates_crossing_partitions": sum(1 for v in exact.values() if len(v) > 1),
        "repeated_transfers_crossing_partitions": sum(1 for v in repeats.values() if len(v) > 1),
        "repeated_transfers_policy": "kept; counted here; features must not use future repeats",
        "status": "insufficient_for_evaluation" if insufficient else "ok",
        "partitions_without_both_classes": insufficient,
        "note": ("Illustrative split for protocol testing only. No model was trained and no "
                 "detection performance may be claimed from this report."),
    }
    return report, parts


def split_report_cli(path: str, out_dir: str, fractions, limit=None, dataset_name=None) -> dict:
    from .pipeline import make_provenance, prepare_out_dir

    src, out = Path(path), Path(out_dir)
    names = ("split_report.json", "split_assignments.csv")
    prepare_out_dir(src, out, names)
    result = load_transactions(src, limit=limit)
    report, parts = split_report(result, fractions)
    report = {"provenance": make_provenance(src, result, dataset_name, limit), **report}
    (out / "split_report.json").write_text(json.dumps(report, indent=2) + "\n")
    with open(out / "split_assignments.csv", "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["tx_id", "line_no", "partition"])  # no labels, no features
        for name in PARTITIONS:
            for t in parts[name]:
                w.writerow([t.tx_id, t.line_no, name])
    return report
