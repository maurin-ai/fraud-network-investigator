"""Modeling base for the first (tabular) experiment, kept separate from the
visualization graph. No NetworkX, no full in-memory table.

Two streaming steps:

1. ``external_sort``: the IBM file is NOT time-ordered, so the rows are sorted
   on disk by (timestamp text, source line) in chunks of ``chunk_rows``, and the
   chunks are then k-way merged with ``heapq.merge``. The output keeps the exact
   IBM schema, with every line copied verbatim, plus a ``.linemap.csv``
   (sorted line -> source line). Peak memory is bounded by the chunk size.
   ``YYYY/MM/DD HH:MM`` sorts correctly as text, so no parsing is needed to sort.

2. ``build_features``: reads the sorted file one MINUTE at a time. Features of
   every row in a minute are computed from the state *before* that minute (rule
   §4.2: same-minute events never see each other). After the batch, the state is
   updated with all of the minute's rows. The state is per account (fixed-width
   arrays) plus a dict of seen (payer, payee) pairs. Labels are written to the
   target column only, never read by the feature code. A test checks this.
"""

from __future__ import annotations

import csv
import hashlib
import heapq
import io
import os
import json
import math
import tempfile
from array import array
from datetime import datetime
from pathlib import Path

from .ingest import _validate_row
from .schema import match_header

TS_LEN = 16  # "YYYY/MM/DD HH:MM"

FEATURES = [
    # transaction's own fields (known at prediction time)
    "log10_amount_paid", "log10_amount_received", "payment_currency", "receiving_currency",
    "payment_format", "is_cross_currency", "is_self_transfer", "is_same_bank", "hour", "day_of_week",
    # payer history strictly before this minute
    "src_out_tx", "src_in_tx", "src_out_cp", "src_in_cp", "src_min_since_last_out",
    "src_min_since_first_seen", "src_n_pay_currencies", "src_is_new",
    # payee history strictly before this minute
    "dst_out_tx", "dst_in_tx", "dst_out_cp", "dst_in_cp", "dst_min_since_last_in",
    "dst_min_since_first_seen", "dst_is_new",
    # pair history strictly before this minute
    "pair_prev_tx", "reverse_pair_prev_tx",
]
ID_COLUMNS = ["source_line", "timestamp", "minute_index", "partition"]
TARGET = "target_is_laundering"  # evaluation/training target ONLY; never a feature


# ---------------------------------------------------------------- 1. sort

def external_sort(src: str | Path, dest: str | Path, linemap: str | Path,
                  chunk_rows: int = 500_000, late_after: str = "2022/09/10 23:59") -> dict:
    src, dest = Path(src), Path(dest)
    stats = {"rows": 0, "adjacent_inversions": 0, "max_adjacent_backward_minutes": 0.0,
             "chunks": 0, "chunk_rows": chunk_rows, "unplaceable_rows": 0,
             f"rows_after_{late_after.replace('/', '-').replace(' ', 'T')}": 0}
    late_key = f"rows_after_{late_after.replace('/', '-').replace(' ', 'T')}"
    late_lines: list[int] = []
    tmpdir = Path(tempfile.mkdtemp(prefix="fni-sort-", dir=dest.parent))
    chunk_files: list[Path] = []
    prev_key = None

    def flush(buf):
        buf.sort()
        p = tmpdir / f"chunk_{len(chunk_files):04d}.tsv"
        with open(p, "w", encoding="utf-8", newline="") as fh:
            for key, ln, line in buf:
                fh.write(f"{key}\t{ln}\t{line}")
        chunk_files.append(p)

    with open(src, "r", encoding="utf-8", newline="") as fin:
        header = fin.readline()
        buf = []
        for ln, line in enumerate(fin, start=2):
            key = line[:TS_LEN]
            try:
                datetime.strptime(key, "%Y/%m/%d %H:%M")
            except ValueError:
                stats["unplaceable_rows"] += 1
                continue
            if not line.endswith("\n"):
                line += "\n"
            stats["rows"] += 1
            if prev_key is not None and key < prev_key:
                stats["adjacent_inversions"] += 1
                back = (datetime.strptime(prev_key, "%Y/%m/%d %H:%M")
                        - datetime.strptime(key, "%Y/%m/%d %H:%M")).total_seconds() / 60
                stats["max_adjacent_backward_minutes"] = max(stats["max_adjacent_backward_minutes"], back)
            prev_key = key
            if key > late_after:
                stats[late_key] += 1
                late_lines.append(ln)
            buf.append((key, ln, line))
            if len(buf) >= chunk_rows:
                flush(buf)
                buf = []
        if buf:
            flush(buf)
    stats["chunks"] = len(chunk_files)

    def read_chunk(p):
        with open(p, "r", encoding="utf-8", newline="") as fh:
            for rec in fh:
                key, ln, line = rec.split("\t", 2)
                yield key, int(ln), line

    with open(dest, "w", encoding="utf-8", newline="") as fout, \
            open(linemap, "w", encoding="utf-8", newline="") as fmap:
        fout.write(header)
        fmap.write("sorted_line,source_line\n")
        for i, (_key, ln, line) in enumerate(heapq.merge(*(read_chunk(p) for p in chunk_files)), start=2):
            fout.write(line)
            fmap.write(f"{i},{ln}\n")
    for p in chunk_files:
        p.unlink()
    tmpdir.rmdir()
    if late_lines:
        late_lines.sort()
        stats["late_rows_source_line_min_median_max"] = [
            late_lines[0], late_lines[len(late_lines) // 2], late_lines[-1]]
    return stats


# ---------------------------------------------------------------- 2. partitions

def partition_bounds(per_minute: list[list], fractions=(0.6, 0.2, 0.2),
                     primary_end: str | None = "2022-09-11 00:00") -> dict:
    """Whole-minute chronological boundaries from a profile's per-minute counts.

    Minutes at or after ``primary_end`` form the ``tail`` partition, which is
    reported separately and is not part of train/validation/test.
    """
    mins = sorted(per_minute, key=lambda r: r[0])
    primary = [m for m in mins if primary_end is None or m[0] < primary_end]
    n = sum(m[1] for m in primary)
    limits = (fractions[0] * n, (fractions[0] + fractions[1]) * n)
    starts = {}
    done = 0
    for minute, cnt, _ in primary:
        name = "train" if done < limits[0] else ("validation" if done < limits[1] else "test")
        starts.setdefault(name, minute)
        done += cnt
    return {"fractions": dict(zip(("train", "validation", "test"), fractions)),
            "validation_start": starts.get("validation"), "test_start": starts.get("test"),
            "tail_start": primary_end, "rule": "whole minutes; cumulative count before the minute"}


def partition_of(minute_text: str, b: dict) -> str:
    if b["tail_start"] and minute_text >= b["tail_start"]:
        return "tail"
    if b["test_start"] and minute_text >= b["test_start"]:
        return "test"
    if b["validation_start"] and minute_text >= b["validation_start"]:
        return "validation"
    return "train"


# ---------------------------------------------------------------- 3. features

class _State:
    """Per-account history in compact fixed-width arrays (index = account id)."""

    FIELDS = ("out_tx", "in_tx", "out_cp", "in_cp", "last_out", "last_in", "first_seen", "pay_ccy")

    def __init__(self):
        self.ids: dict[str, int] = {}
        for f in self.FIELDS:
            setattr(self, f, array("q"))
        self.pairs: dict[int, int] = {}

    def get(self, acct: str) -> int | None:
        return self.ids.get(acct)

    def ensure(self, acct: str, minute: int) -> int:
        i = self.ids.get(acct)
        if i is None:
            i = len(self.ids)
            if i >= 1 << 20:
                raise OverflowError("more than 2^20 accounts: widen the pair key")
            self.ids[acct] = i
            for f in self.FIELDS:
                getattr(self, f).append(-1 if f in ("last_out", "last_in") else 0)
            self.first_seen[i] = minute
        return i


def _log10(x) -> str:
    return f"{math.log10(float(x)):.5f}" if x > 0 else ""


def _features_for(tx, minute: int, st: _State, ccy_bit) -> list:
    s = st.get(tx.source)
    d = st.get(tx.target)
    t = tx.timestamp
    row = [_log10(tx.amount_paid), _log10(tx.amount_received), tx.payment_currency,
           tx.receiving_currency, tx.payment_format,
           int(tx.payment_currency != tx.receiving_currency), int(tx.source == tx.target),
           int(tx.from_bank == tx.to_bank), t.hour, t.weekday()]
    if s is None:
        row += [0, 0, 0, 0, "", "", 0, 1]
    else:
        row += [st.out_tx[s], st.in_tx[s], st.out_cp[s], st.in_cp[s],
                minute - st.last_out[s] if st.last_out[s] >= 0 else "",
                minute - st.first_seen[s], bin(st.pay_ccy[s]).count("1"), 0]
    if d is None:
        row += [0, 0, 0, 0, "", "", 1]
    else:
        row += [st.out_tx[d], st.in_tx[d], st.out_cp[d], st.in_cp[d],
                minute - st.last_in[d] if st.last_in[d] >= 0 else "",
                minute - st.first_seen[d], 0]
    if s is None or d is None:
        row += [0, 0]
    else:
        row += [st.pairs.get((s << 20) | d, 0), st.pairs.get((d << 20) | s, 0)]
    return row


def _update(tx, minute: int, st: _State, ccy_bit) -> None:
    s = st.ensure(tx.source, minute)
    d = st.ensure(tx.target, minute)
    key = (s << 20) | d
    prev = st.pairs.get(key, 0)
    st.pairs[key] = prev + 1
    st.out_tx[s] += 1
    st.in_tx[d] += 1
    if prev == 0 and s != d:  # a self-transfer is not a counterparty (tx and pair counts still move)
        st.out_cp[s] += 1
        st.in_cp[d] += 1
    st.last_out[s] = minute
    st.last_in[d] = minute
    st.pay_ccy[s] |= ccy_bit(tx.payment_currency)


class IntegrityError(ValueError):
    """Inputs of the feature build are inconsistent; no table is published."""


class _HashingReader(io.RawIOBase):
    """Binary reader that hashes exactly the bytes handed to the caller."""

    def __init__(self, path):
        self._fh = open(path, "rb")
        self.sha = hashlib.sha256()
        self.bytes = 0

    def readable(self):
        return True

    def readinto(self, b):
        n = self._fh.readinto(b)
        if n:
            self.sha.update(memoryview(b)[:n])
            self.bytes += n
        return n

    def close(self):
        self._fh.close()
        super().close()


def _text(path):
    raw = _HashingReader(path)
    return raw, io.TextIOWrapper(io.BufferedReader(raw, 1 << 20), encoding="utf-8", newline="")


def build_features(sorted_csv: str | Path, linemap: str | Path, out_csv: str | Path,
                   bounds: dict, origin: datetime | None = None, expected: dict | None = None) -> dict:
    """Write the feature table atomically: a temporary file in the same folder is
    renamed onto ``out_csv`` only after every integrity check has passed."""
    out_csv = Path(out_csv)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out_csv.name}.", suffix=".tmp", dir=out_csv.parent)
    os.close(fd)
    try:
        stats = _build_features(sorted_csv, linemap, tmp_name, bounds, origin)
        _check_expected(stats, expected or {})
        os.replace(tmp_name, out_csv)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return stats


def _check_expected(stats: dict, expected: dict) -> None:
    """Compare what was actually read with what the sort manifest promised."""
    got = {**stats["inputs_as_read"], "rows": stats["rows"],
           "source_lines_not_in_map": stats["integrity"]["source_lines_not_in_map"]}
    bad = {k: (v, got.get(k)) for k, v in expected.items() if v is not None and got.get(k) != v}
    if bad:
        raise IntegrityError(f"inputs differ from the sort manifest (expected, read): {bad}")


def _build_features(sorted_csv, linemap, out_csv, bounds, origin=None) -> dict:
    ccy_index: dict[str, int] = {}

    def ccy_bit(c):
        if c not in ccy_index:
            ccy_index[c] = len(ccy_index)
        return 1 << ccy_index[c]

    st = _State()
    counts: dict[str, dict] = {}
    rejected = 0
    dup_rows = 0
    zero_amount = 0
    raw_in, fin = _text(sorted_csv)
    raw_map, fmap = _text(linemap)
    seen_source = bytearray()  # one byte per source line: each must appear exactly once
    prev_minute_text = ""
    n_rows = 0
    with fin, fmap, open(out_csv, "w", newline="", encoding="utf-8") as fout:
        reader = csv.reader(fin)
        schema = match_header(next(reader))
        mapr = csv.reader(fmap)
        if next(mapr, None) != ["sorted_line", "source_line"]:
            raise IntegrityError(f"{linemap}: unexpected header")
        w = csv.writer(fout, lineterminator="\n")
        w.writerow(ID_COLUMNS + FEATURES + [TARGET])
        batch: list = []
        batch_minute_text = None

        def process(batch, minute_text):
            nonlocal dup_rows
            ts = datetime.strptime(minute_text, "%Y/%m/%d %H:%M")
            minute = int((ts - origin).total_seconds() // 60)
            part = partition_of(ts.strftime("%Y-%m-%d %H:%M"), bounds)
            seen = set()
            for src_line, row, tx in batch:  # 1) features from state BEFORE the minute
                key = tuple(c.strip() for c in row)
                if key in seen:
                    dup_rows += 1
                seen.add(key)
                c = counts.setdefault(part, {"rows": 0, "label_1": 0, "label_0": 0,
                                             "first": ts.isoformat(sep=" ", timespec="minutes"), "last": None})
                c["rows"] += 1
                c["label_1" if tx.label == 1 else "label_0"] += 1
                c["last"] = ts.isoformat(sep=" ", timespec="minutes")
                w.writerow([src_line, ts.isoformat(sep=" ", timespec="minutes"), minute, part]
                           + _features_for(tx, minute, st, ccy_bit) + [tx.label])
            for _, _, tx in batch:  # 2) then update the state with the whole minute
                _update(tx, minute, st, ccy_bit)

        end = object()
        while True:
            m, row = next(mapr, end), next(reader, end)
            if m is end and row is end:
                break
            if m is end or row is end:
                which = "line map" if m is end else "sorted CSV"
                raise IntegrityError(f"{which} ended first after {n_rows} data rows: the files differ in length")
            n_rows += 1
            if len(m) != 2 or not m[0].isdigit() or not m[1].isdigit():
                raise IntegrityError(f"line map row {n_rows + 1} is malformed: {m!r}")
            sorted_line, src_line = int(m[0]), int(m[1])
            if sorted_line != reader.line_num:
                raise IntegrityError(f"line map says sorted line {sorted_line}, CSV is at line {reader.line_num}")
            if src_line >= len(seen_source):
                seen_source.extend(b"\0" * (src_line + 1 - len(seen_source)))
            if seen_source[src_line]:
                raise IntegrityError(f"source line {src_line} mapped twice")
            seen_source[src_line] = 1
            if not row:
                raise IntegrityError(f"sorted CSV line {reader.line_num} is empty")
            mt_check = row[0].strip()
            if mt_check < prev_minute_text:
                raise IntegrityError(f"sorted CSV line {reader.line_num} breaks chronological order "
                                     f"({mt_check} < {prev_minute_text})")
            prev_minute_text = mt_check
            tx, reasons = _validate_row(row, sorted_line, schema.n_columns, schema.labeled, _NullCounter())
            if tx is None:
                rejected += 1
                continue
            if origin is None:
                origin = tx.timestamp
            if tx.amount_paid == 0 or tx.amount_received == 0:
                zero_amount += 1
            mt = row[0].strip()
            if mt != batch_minute_text and batch:
                process(batch, batch_minute_text)
                batch = []
            batch_minute_text = mt
            batch.append((src_line, row, tx))
        if batch:
            process(batch, batch_minute_text)
        fin.read()   # drain buffers so the hash covers the whole file
        fmap.read()
    # each mapped source line appears once (checked above); lines absent from the map are
    # rows the sort could not place in time; their number must match the sort manifest
    gaps = max(len(seen_source) - 2, 0) - n_rows
    return {"partitions": counts, "rejected_rows": rejected, "exact_duplicate_rows": dup_rows,
            "exact_duplicates_count_is_exact": True, "zero_amount_rows": zero_amount,
            "accounts": len(st.ids), "distinct_pairs": len(st.pairs),
            "currencies": sorted(ccy_index), "origin_minute": origin.isoformat(sep=" ") if origin else None,
            "rows": n_rows,
            "inputs_as_read": {"sorted_csv_sha256": raw_in.sha.hexdigest(), "sorted_csv_bytes": raw_in.bytes,
                               "linemap_sha256": raw_map.sha.hexdigest(), "linemap_bytes": raw_map.bytes},
            "integrity": {"lengths_equal": True, "lines_aligned": True, "chronological": True,
                          "source_lines_unique": True, "source_lines_not_in_map": gaps}}


class _NullCounter(dict):
    def __missing__(self, key):
        return 0

    def __setitem__(self, key, value):
        pass
