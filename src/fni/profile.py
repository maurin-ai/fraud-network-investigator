"""Streaming profile of a transaction file, and extraction of a time window.

Neither function builds a graph or keeps the transactions in memory. Each row is
validated with the same rules as ``ingest`` and then discarded. What is kept
grows with the number of distinct MINUTES (about 14k for 10 days), accounts and
currencies, not with the number of rows. The one exception is the
exact-duplicate check, which needs memory per row: it keeps the digests of the
rows of the minutes still "open" (see ``_DupTracker``).

Window rule (pre-registered before the IBM file was available; see
docs/ML_PROTOCOL.md section 10): start at the first minute of the file, add
WHOLE minutes in chronological order, and stop before the minute that would
push the count of rows above ``max_rows``. The rule uses only timestamps, never
labels.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .ingest import _validate_row, sha256_of
from .schema import TIMESTAMP_FORMAT, match_header

MAX_EXAMPLES = 50


class _DupTracker:
    """Exact duplicates always share a timestamp. Keep digests per minute and
    forget a minute once the reader is more than ``horizon`` minutes past it. If a
    row arrives for an already-forgotten minute (the file is badly out of order),
    the count becomes a lower bound and is flagged."""

    def __init__(self, horizon_minutes: int = 60):
        self.horizon = horizon_minutes
        self.open: dict[datetime, set[bytes]] = {}
        self.closed_before: datetime | None = None
        self.duplicates = 0
        self.exact = True

    def add(self, ts: datetime, row: list[str]) -> bool:
        if self.closed_before is not None and ts < self.closed_before:
            self.exact = False
        digest = hashlib.blake2b("\x1f".join(c.strip() for c in row).encode(), digest_size=12).digest()
        bucket = self.open.setdefault(ts, set())
        dup = digest in bucket
        if dup:
            self.duplicates += 1
        else:
            bucket.add(digest)
        if len(self.open) > self.horizon * 2:
            newest = max(self.open)
            for m in [m for m in self.open if (newest - m).total_seconds() > self.horizon * 60]:
                del self.open[m]
                self.closed_before = m if self.closed_before is None else max(self.closed_before, m)
        return dup


def profile_file(path: str | Path, limit: int | None = None) -> dict:
    path = Path(path)
    sha = sha256_of(path)
    rows = accepted = 0
    rejected = Counter()
    rejected_examples: list[dict] = []
    warnings = Counter()
    per_minute: dict[datetime, list[int]] = defaultdict(lambda: [0, 0])  # [rows, label_1]
    per_day: dict[str, Counter] = defaultdict(Counter)
    inversions = 0
    max_backward_min = 0.0
    first_inversion_line = None
    prev_ts: datetime | None = None   # running maximum
    prev_row_ts: datetime | None = None  # previous accepted row
    adjacent_inversions = 0
    dups = _DupTracker()
    # account currency evidence (bitmasks of currency indices)
    ccy_index: dict[str, int] = {}
    acct = defaultdict(lambda: [0, 0, 0])  # pay_as_from, recv_as_to, recv_ccy_on_rows_where_from
    pair_rates: dict[tuple[str, str], list] = {}

    def bit(c: str) -> int:
        if c not in ccy_index:
            ccy_index[c] = len(ccy_index)
        return 1 << ccy_index[c]

    with open(path, "r", newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if header is None:
            raise ValueError(f"{path} is empty")
        schema = match_header(header)
        for row in reader:
            if limit is not None and rows >= limit:
                break
            line_no = reader.line_num
            if not row or all(not c.strip() for c in row):
                warnings["blank_line_skipped"] += 1
                continue
            rows += 1
            tx, reasons = _validate_row(row, line_no, schema.n_columns, schema.labeled, warnings)
            if tx is None:
                for r in reasons:
                    rejected[r] += 1
                if len(rejected_examples) < MAX_EXAMPLES:
                    rejected_examples.append({"line_no": line_no, "reasons": reasons, "raw": row})
                continue
            accepted += 1
            ts = tx.timestamp
            if prev_ts is not None and ts < prev_ts:
                inversions += 1
                max_backward_min = max(max_backward_min, (prev_ts - ts).total_seconds() / 60)
                first_inversion_line = first_inversion_line or line_no
            if prev_row_ts is not None and ts < prev_row_ts:
                adjacent_inversions += 1
            prev_row_ts = ts
            prev_ts = ts if prev_ts is None else max(prev_ts, ts)
            m = per_minute[ts]
            m[0] += 1
            lab = "unlabeled" if tx.label is None else str(tx.label)
            per_day[ts.date().isoformat()][lab] += 1
            if tx.label == 1:
                m[1] += 1
            if dups.add(ts, row):
                warnings["exact_duplicate_row"] += 1
            s, d = tx.source, tx.target
            acct[s][0] |= bit(tx.payment_currency)
            acct[d][1] |= bit(tx.receiving_currency)
            acct[s][2] |= bit(tx.receiving_currency)
            if tx.payment_currency != tx.receiving_currency and tx.amount_paid > 0:
                rate = float(tx.amount_received / tx.amount_paid)
                st = pair_rates.setdefault((tx.payment_currency, tx.receiving_currency), [0, rate, rate])
                st[0] += 1
                st[1] = min(st[1], rate)
                st[2] = max(st[2], rate)

    def single(mask: int) -> bool:
        return mask != 0 and mask & (mask - 1) == 0

    both = [a for a in acct if acct[a][0] and acct[a][1]]
    evidence = {
        "accounts_seen_as_payer_and_payee": len(both),
        "share_single_currency_if_received_belongs_to_payee": (
            sum(single(acct[a][0] | acct[a][1]) for a in both) / len(both) if both else None),
        "share_single_currency_if_received_belongs_to_payer": (
            sum(single(acct[a][0] | acct[a][2]) for a in both) / len(both) if both else None),
        "explanation": (
            "If each account holds one currency, then under the payee reading (received amount "
            "and currency belong to the To account) an account's payment currency (as payer) "
            "and receiving currency (as payee) should agree. Under the literal Kaggle text "
            "('of From account') the payer's own receiving currency should agree instead. A "
            "clearly higher share for one reading is evidence for it, not proof."),
        "cross_currency_pairs": {
            f"{a} -> {b}": {"rows": n, "min_received_per_paid": lo, "max_received_per_paid": hi}
            for (a, b), (n, lo, hi) in sorted(pair_rates.items(), key=lambda kv: -kv[1][0])[:30]},
    }

    minutes = sorted(per_minute)
    label_1 = sum(v[1] for v in per_minute.values())
    return {
        "source_path": str(path),
        "source_sha256": sha,
        "source_bytes": path.stat().st_size,
        "labeled": schema.labeled,
        "rows_read": rows,
        "accepted": accepted,
        "rejected": rows - accepted,
        "rejection_reasons": dict(sorted(rejected.items())),
        "rejected_examples": rejected_examples,
        "warnings": dict(sorted(warnings.items())),
        "exact_duplicates_count_is_exact": dups.exact,
        "first_timestamp": minutes[0].isoformat(sep=" ", timespec="minutes") if minutes else None,
        "last_timestamp": minutes[-1].isoformat(sep=" ", timespec="minutes") if minutes else None,
        "distinct_minutes": len(minutes),
        "distinct_accounts": len(acct),
        "label_1": label_1,
        "label_0": accepted - label_1 if schema.labeled else 0,
        "order": {
            "rows_earlier_than_a_previous_row": inversions,
            "rows_earlier_than_a_previous_row_meaning": (
                "rows whose timestamp is earlier than the MAXIMUM seen so far; one early "
                "late-dated row makes most later rows count. Not an adjacent-inversion count."),
            "adjacent_inversions": adjacent_inversions,
            "max_backward_jump_minutes": max_backward_min,
            "first_out_of_order_line": first_inversion_line,
            "is_non_decreasing": inversions == 0,
        },
        "per_day": {d: dict(sorted(c.items())) for d, c in sorted(per_day.items())},
        "amount_semantics_evidence": evidence,
        "per_minute": [[m.isoformat(sep=" ", timespec="minutes"), *per_minute[m]] for m in minutes],
    }


def choose_window(per_minute: list[list], max_rows: int) -> dict:
    """Pre-registered rule: from the first minute, whole minutes, stop before exceeding max_rows."""
    total = 0
    end_idx = 0
    for i, (_, n, _l1) in enumerate(per_minute):
        if total + n > max_rows:
            break
        total += n
        end_idx = i + 1
    if end_idx == 0:
        raise ValueError(f"The first minute alone has more than {max_rows} rows")
    first, last = per_minute[0][0], per_minute[end_idx - 1][0]
    nxt = per_minute[end_idx][0] if end_idx < len(per_minute) else None
    return {"rule": "first minute of file; whole minutes; stop before exceeding max_rows",
            "max_rows": max_rows, "start_inclusive": first, "last_minute_included": last,
            "end_exclusive": nxt, "minutes": end_idx, "rows_expected": total}


def extract_window(src: str | Path, dest: str | Path, start: str, end_exclusive: str | None,
                   linemap: str | Path | None = None) -> dict:
    """Copy the header and every line whose timestamp is in [start, end) VERBATIM.

    Rows whose timestamp cannot be parsed cannot be placed in time. They are not
    copied, and their count is returned.
    """
    lo = datetime.strptime(start, "%Y-%m-%d %H:%M")
    hi = datetime.strptime(end_exclusive, "%Y-%m-%d %H:%M") if end_exclusive else None
    copied = unplaceable = 0
    first_line = last_line = None
    contiguous = True
    prev_copied_line = None
    mapf = open(linemap, "w", newline="") if linemap else None
    if mapf:
        mapf.write("window_line,source_line\n")
    with open(src, "r", newline="", encoding="utf-8") as fin, \
            open(dest, "w", newline="", encoding="utf-8") as fout:
        header = fin.readline()
        fout.write(header)
        for line_no, line in enumerate(fin, start=2):
            ts_text = line.split(",", 1)[0].strip()
            try:
                ts = datetime.strptime(ts_text, TIMESTAMP_FORMAT)
            except ValueError:
                unplaceable += 1
                continue
            if ts >= lo and (hi is None or ts < hi):
                fout.write(line)
                copied += 1
                if mapf:
                    mapf.write(f"{copied + 1},{line_no}\n")
                if prev_copied_line is not None and line_no != prev_copied_line + 1:
                    contiguous = False
                prev_copied_line = line_no
                first_line = first_line or line_no
                last_line = line_no
    if mapf:
        mapf.close()
    return {"rows_copied": copied, "unplaceable_rows_skipped": unplaceable,
            "source_first_line": first_line, "source_last_line": last_line,
            "source_lines_contiguous": contiguous,
            "line_mapping": ("window line k (header = 1) is source line k + "
                             f"{first_line - 2}" if contiguous and first_line else
                             "not contiguous; see the .linemap.csv file")}


def write_profile(profile: dict, out: Path) -> None:
    per_minute = profile["per_minute"]
    slim = {k: v for k, v in profile.items() if k != "per_minute"}
    (out / "profile.json").write_text(json.dumps(slim, indent=2, default=str) + "\n")
    with open(out / "per_minute.csv", "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["minute", "rows", "label_1"])
        w.writerows(per_minute)
