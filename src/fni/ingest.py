"""Load and validate transaction CSV files without modifying the source.

Design notes
------------
* Columns are mapped by position (see ``schema.py``) because the IBM header
  repeats ``Account``.
* Accounts are identified by ``"<bank>:<account>"``. Bank codes are kept as
  strings so leading zeros (e.g. ``"010"``) are not lost.
* Money is parsed with ``Decimal`` (no binary float rounding). Amount and
  currency are always stored together and never summed across currencies.
* Every source row gets a stable ``tx_id`` derived from its physical line
  number in the file (``L<line>``). Duplicate rows are kept: in a transaction
  log two identical rows can be two real transfers.
* The source file is opened read-only; a SHA-256 of its bytes is recorded so
  any result can be traced back to (and checked against) the exact input.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .schema import (
    IBM_COLUMNS,
    KNOWN_IBM_CURRENCIES,
    KNOWN_IBM_PAYMENT_FORMATS,
    TIMESTAMP_FORMAT,
    match_header,
)


def account_key(bank: str, account: str) -> str:
    """Global account identifier: bank code + account id."""
    return f"{bank}:{account}"


@dataclass(frozen=True)
class Transaction:
    tx_id: str
    line_no: int
    timestamp: datetime
    from_bank: str
    from_account: str
    to_bank: str
    to_account: str
    amount_paid: Decimal
    payment_currency: str
    amount_received: Decimal
    receiving_currency: str
    payment_format: str
    label: int | None  # dataset label "Is Laundering"; None when file is unlabeled

    @property
    def source(self) -> str:
        return account_key(self.from_bank, self.from_account)

    @property
    def target(self) -> str:
        return account_key(self.to_bank, self.to_account)


@dataclass
class Rejection:
    line_no: int
    reasons: list[str]
    raw: list[str]


@dataclass
class IngestResult:
    source_path: str
    source_sha256: str
    source_bytes: int
    labeled: bool
    rows_read: int = 0
    accepted: list[Transaction] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)
    warnings: Counter = field(default_factory=Counter)
    duplicate_rows: int = 0
    truncated_at_limit: bool = False

    def report(self) -> dict:
        reasons = Counter()
        for r in self.rejected:
            for reason in r.reasons:
                reasons[reason] += 1
        return {
            "source_path": self.source_path,
            "source_sha256": self.source_sha256,
            "source_bytes": self.source_bytes,
            "schema": "ibm_aml_trans_v1" + ("" if self.labeled else "_unlabeled"),
            "rows_read": self.rows_read,
            "accepted": len(self.accepted),
            "rejected": len(self.rejected),
            "rejection_reasons": dict(sorted(reasons.items())),
            "rejection_note": "A row can have several reasons; counts are per reason.",
            "warnings": dict(sorted(self.warnings.items())),
            "exact_duplicate_rows_kept": self.duplicate_rows,
            "truncated_at_limit": self.truncated_at_limit,
        }


def sha256_of(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_amount(raw: str, name: str, reasons: list[str]) -> Decimal | None:
    try:
        value = Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        reasons.append(f"invalid_{name}")
        return None
    if not value.is_finite():
        reasons.append(f"invalid_{name}")
        return None
    if value < 0:
        reasons.append(f"negative_{name}")
        return None
    return value


def _validate_row(
    row: list[str], line_no: int, n_columns: int, labeled: bool, warnings: Counter
) -> tuple[Transaction | None, list[str]]:
    reasons: list[str] = []
    if len(row) != n_columns:
        return None, [f"wrong_column_count:{len(row)}"]

    v = {name: row[i].strip() for i, (name, _) in enumerate(IBM_COLUMNS[:n_columns])}

    try:
        ts = datetime.strptime(v["timestamp"], TIMESTAMP_FORMAT)
    except ValueError:
        reasons.append("invalid_timestamp")
        ts = None

    for f in ("from_bank", "from_account", "to_bank", "to_account"):
        if not v[f]:
            reasons.append(f"missing_{f}")

    paid = _parse_amount(v["amount_paid"], "amount_paid", reasons)
    received = _parse_amount(v["amount_received"], "amount_received", reasons)

    for f in ("payment_currency", "receiving_currency", "payment_format"):
        if not v[f]:
            reasons.append(f"missing_{f}")

    label: int | None = None
    if labeled:
        if v["is_laundering"] in ("0", "1"):
            label = int(v["is_laundering"])
        else:
            reasons.append("invalid_label")

    if reasons:
        return None, reasons

    # Non-fatal observations: accepted, but counted in the report.
    if paid == 0 or received == 0:
        warnings["zero_amount"] += 1
    for f in ("payment_currency", "receiving_currency"):
        if v[f] not in KNOWN_IBM_CURRENCIES:
            warnings[f"unknown_currency:{v[f]}"] += 1
    if v["payment_format"] not in KNOWN_IBM_PAYMENT_FORMATS:
        warnings[f"unknown_payment_format:{v['payment_format']}"] += 1
    if v["payment_currency"] != v["receiving_currency"]:
        warnings["cross_currency_transfer"] += 1
    elif paid != received:
        warnings["same_currency_paid_differs_from_received"] += 1
    if (v["from_bank"], v["from_account"]) == (v["to_bank"], v["to_account"]):
        warnings["self_transfer"] += 1

    tx = Transaction(
        tx_id=f"L{line_no}",
        line_no=line_no,
        timestamp=ts,
        from_bank=v["from_bank"],
        from_account=v["from_account"],
        to_bank=v["to_bank"],
        to_account=v["to_account"],
        amount_paid=paid,
        payment_currency=v["payment_currency"],
        amount_received=received,
        receiving_currency=v["receiving_currency"],
        payment_format=v["payment_format"],
        label=label,
    )
    return tx, []


def load_transactions(path: str | os.PathLike, limit: int | None = None) -> IngestResult:
    """Read an IBM-format transaction CSV and validate every row.

    ``limit`` stops after N data rows (useful to sample huge files; note the
    these are the first N PHYSICAL rows: neither a random sample nor, for the unsorted
    IBM HI-Small file, a time window).
    """
    path = Path(path)
    result = IngestResult(
        source_path=str(path),
        source_sha256=sha256_of(path),
        source_bytes=path.stat().st_size,
        labeled=False,
    )
    seen: set[tuple[str, ...]] = set()
    with open(path, "r", newline="", encoding="utf-8") as fh:  # read-only
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError(f"{path} is empty") from None
        schema = match_header(header)
        result.labeled = schema.labeled
        for row in reader:
            if limit is not None and result.rows_read >= limit:
                result.truncated_at_limit = True
                break
            line_no = reader.line_num  # physical line (header is line 1)
            if not row or all(not c.strip() for c in row):
                result.warnings["blank_line_skipped"] += 1
                continue
            result.rows_read += 1
            tx, reasons = _validate_row(
                row, line_no, schema.n_columns, schema.labeled, result.warnings
            )
            if tx is None:
                result.rejected.append(Rejection(line_no, reasons, row))
                continue
            key = tuple(c.strip() for c in row)
            if key in seen:
                result.duplicate_rows += 1
            else:
                seen.add(key)
            result.accepted.append(tx)
    return result


def write_rejections_csv(result: IngestResult, out_path: str | os.PathLike) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["line_no", "reasons", "raw_cells_json"])
        for r in result.rejected:
            # cells as a JSON list: unambiguous even when a cell contains a comma
            w.writerow([r.line_no, ";".join(r.reasons), json.dumps(r.raw, ensure_ascii=False)])
