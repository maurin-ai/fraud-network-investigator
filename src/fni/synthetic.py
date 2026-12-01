"""Deterministic, clearly-labeled synthetic transactions in the IBM CSV layout.

THIS IS NOT IBM DATA. It is a small hand-designed dataset ("FNI synthetic v1")
created for this project so the pipeline can be run and tested without the
real files (which require a Kaggle login). It reuses the IBM *column layout*
only, so the same loader works on both.

Contents (all values invented):
* background transfers among ordinary accounts (label 0);
* benign structures that LOOK like typologies: payroll fan-out, merchant
  fan-in, repeated rent payments, reinvestment self-transfers (label 0);
* injected typologies labeled 1, named after the patterns IBM documents:
  CYCLE, FAN-IN, FAN-OUT, SCATTER-GATHER;
* cross-currency transfers; the same account id at two different banks;
* a few intentionally invalid rows and one exact duplicate row.

The benign look-alikes exist on purpose: a fan-out shape alone is not
evidence of laundering.
"""

from __future__ import annotations

import csv
import io
import json
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .schema import IBM_HEADER, TIMESTAMP_FORMAT

DATASET_NAME = "FNI synthetic v1 (NOT IBM data)"
DATASET_VERSION = "fni-synthetic-v1"
DEFAULT_SEED = 20260901
START = datetime(2022, 9, 1, 0, 0)
DAYS = 14
BANKS = ("900", "901", "902", "903", "904")
CENT = Decimal("0.01")
# Fixed illustrative conversion rates (NOT real market data).
RATES_FROM_USD = {"US Dollar": Decimal("1"), "Euro": Decimal("0.95"), "Bitcoin": Decimal("0.00005")}


@dataclass
class _Row:
    ts: datetime
    from_bank: str
    from_acct: str
    to_bank: str
    to_acct: str
    amount_received: Decimal
    receiving_currency: str
    amount_paid: Decimal
    payment_currency: str
    payment_format: str
    label: int
    pattern: str | None = None  # pattern id, used for the ground-truth sidecar

    def cells(self) -> list[str]:
        return [
            self.ts.strftime(TIMESTAMP_FORMAT),
            self.from_bank, self.from_acct, self.to_bank, self.to_acct,
            f"{self.amount_received:.2f}" if self.receiving_currency != "Bitcoin" else f"{self.amount_received:.6f}",
            self.receiving_currency,
            f"{self.amount_paid:.2f}" if self.payment_currency != "Bitcoin" else f"{self.amount_paid:.6f}",
            self.payment_currency, self.payment_format, str(self.label),
        ]


def _money(x: float) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


class _Gen:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.rows: list[_Row] = []

    def acct(self) -> tuple[str, str]:
        return self.rng.choice(BANKS), "F" + "".join(self.rng.choice("0123456789ABCDEF") for _ in range(8))

    def ts(self, day: int | None = None) -> datetime:
        d = self.rng.randrange(DAYS) if day is None else day
        return START + timedelta(days=d, minutes=self.rng.randrange(24 * 60))

    def add(self, ts, src, dst, amount: Decimal, fmt: str, label: int, pattern=None,
            pay_ccy="US Dollar", recv_ccy=None):
        recv_ccy = recv_ccy or pay_ccy
        if recv_ccy == pay_ccy:
            received = amount
        else:
            usd = amount / RATES_FROM_USD[pay_ccy]
            q = Decimal("0.000001") if recv_ccy == "Bitcoin" else CENT
            received = (usd * RATES_FROM_USD[recv_ccy]).quantize(q, rounding=ROUND_HALF_UP)
        self.rows.append(_Row(ts, src[0], src[1], dst[0], dst[1], received, recv_ccy,
                              amount, pay_ccy, fmt, label, pattern))


def generate(seed: int = DEFAULT_SEED, n_background: int = 300, n_accounts: int = 150) -> tuple[str, dict]:
    """Return (csv_text, ground_truth_dict). Pure function of its arguments."""
    g = _Gen(seed)
    rng = g.rng
    people = [g.acct() for _ in range(n_accounts)]
    # Same account id at two different banks -> must be two distinct nodes.
    twin_a, twin_b = ("900", "F00SHARED"), ("903", "F00SHARED")
    people += [twin_a, twin_b]

    fmts = ["ACH", "Cheque", "Credit Card", "Wire", "Cash"]
    weights = [35, 15, 30, 10, 10]

    # 1) Background noise (label 0)
    for _ in range(n_background):
        src, dst = rng.sample(people, 2)
        amt = _money(rng.lognormvariate(5.5, 1.1))
        ccy = "Euro" if rng.random() < 0.15 else "US Dollar"
        g.add(g.ts(), src, dst, amt, rng.choices(fmts, weights)[0], 0, pay_ccy=ccy)
    # twin accounts transact with each other in both directions
    g.add(g.ts(2), twin_a, twin_b, Decimal("150.00"), "Wire", 0)
    g.add(g.ts(3), twin_b, twin_a, Decimal("75.00"), "Wire", 0)

    # 2) Benign look-alikes (label 0)
    company = g.acct()
    staff = rng.sample(people, 8)
    for emp in staff:  # payroll fan-out, same morning
        g.add(START + timedelta(days=13, hours=9, minutes=rng.randrange(30)), company, emp,
              _money(rng.uniform(2800, 4200)), "ACH", 0, pattern="BENIGN-PAYROLL-FANOUT")
    merchant = g.acct()
    for cust in rng.sample(people, 10):  # merchant fan-in
        g.add(g.ts(), cust, merchant, _money(rng.uniform(15, 120)), "Credit Card", 0,
              pattern="BENIGN-MERCHANT-FANIN")
    tenant, landlord = rng.sample(people, 2)
    for day in (0, 7, 13):  # repeated identical transfers -> parallel edges
        g.add(START + timedelta(days=day, hours=10), tenant, landlord, Decimal("1200.00"),
              "ACH", 0, pattern="BENIGN-REPEATED-RENT")
    for _ in range(3):  # reinvestment self-transfers, as seen in IBM data
        a = rng.choice(people)
        g.add(g.ts(), a, a, _money(rng.uniform(5, 50)), "Reinvestment", 0)
    for _ in range(4):  # cross-currency, label 0
        src, dst = rng.sample(people, 2)
        g.add(g.ts(), src, dst, _money(rng.uniform(200, 900)), "Wire", 0,
              pay_ccy="US Dollar", recv_ccy="Euro")
    src, dst = rng.sample(people, 2)
    g.add(g.ts(), src, dst, _money(rng.uniform(300, 600)), "Bitcoin", 0,
          pay_ccy="US Dollar", recv_ccy="Bitcoin")

    # 3) Injected typologies (label 1). Fresh accounts so shapes are visible.
    #    CYCLE: A -> B -> C -> D -> A, amount shrinking a little each hop.
    cyc = [g.acct() for _ in range(4)]
    amt = Decimal("9400.00")
    t = START + timedelta(days=4, hours=8)
    for i in range(4):
        g.add(t, cyc[i], cyc[(i + 1) % 4], amt, "Wire", 1, pattern="CYCLE")
        amt = (amt * Decimal("0.97")).quantize(CENT)
        t += timedelta(hours=rng.randrange(3, 9))
    # one ordinary payment into the cycle from the background (label 0)
    g.add(START + timedelta(days=3), rng.choice(people), cyc[0], Decimal("310.00"), "ACH", 0)

    #    FAN-IN: 7 sources -> 1 collector within a few hours.
    collector = g.acct()
    t = START + timedelta(days=6, hours=11)
    for _ in range(7):
        g.add(t + timedelta(minutes=rng.randrange(240)), g.acct(), collector,
              _money(rng.uniform(4000, 4900)), "Cash", 1, pattern="FAN-IN")
    #    FAN-OUT: the collector distributes to 6 new accounts the next day.
    t = START + timedelta(days=7, hours=9)
    for _ in range(6):
        g.add(t + timedelta(minutes=rng.randrange(180)), collector, g.acct(),
              _money(rng.uniform(4300, 4700)), "Wire", 1, pattern="FAN-OUT")
    #    SCATTER-GATHER: S -> 4 mules -> T
    s, tgt = g.acct(), g.acct()
    mules = [g.acct() for _ in range(4)]
    t = START + timedelta(days=9, hours=14)
    for m in mules:
        a = _money(rng.uniform(2000, 2500))
        g.add(t + timedelta(minutes=rng.randrange(60)), s, m, a, "ACH", 1, pattern="SCATTER-GATHER")
        g.add(t + timedelta(hours=20, minutes=rng.randrange(60)), m, tgt,
              (a * Decimal("0.98")).quantize(CENT), "ACH", 1, pattern="SCATTER-GATHER")

    # Sort by time like the IBM files (stable on ties via the original order).
    rows = sorted(g.rows, key=lambda r: r.ts)
    lines: list[list[str]] = [r.cells() for r in rows]
    patterns_of_line: list[str | None] = [r.pattern for r in rows]

    # 4) Exact duplicate of a valid row (kept by the loader, counted in report).
    dup_at = 50
    original_row, dup_row = lines[dup_at], list(lines[dup_at])
    lines.insert(dup_at + 1, dup_row)
    patterns_of_line.insert(dup_at + 1, patterns_of_line[dup_at])

    # 5) Intentionally invalid rows, inserted at fixed positions.
    invalid = [
        ("bad timestamp", ["2022-09-03 10:00", "900", "FBADROW01", "901", "FBADROW02",
                           "10.00", "US Dollar", "10.00", "US Dollar", "ACH", "0"]),
        ("negative amount", ["2022/09/04 10:00", "900", "FBADROW01", "901", "FBADROW02",
                             "-5.00", "US Dollar", "-5.00", "US Dollar", "ACH", "0"]),
        ("non-numeric amount", ["2022/09/05 10:00", "900", "FBADROW01", "901", "FBADROW02",
                                "12,50", "US Dollar", "abc", "US Dollar", "ACH", "0"]),
        ("missing receiver account", ["2022/09/06 10:00", "900", "FBADROW01", "901", "",
                                      "10.00", "US Dollar", "10.00", "US Dollar", "ACH", "0"]),
        ("invalid label", ["2022/09/07 10:00", "900", "FBADROW01", "901", "FBADROW02",
                           "10.00", "US Dollar", "10.00", "US Dollar", "ACH", "yes"]),
        ("wrong column count", ["2022/09/08 10:00", "900", "FBADROW01", "901", "FBADROW02",
                                "10.00", "US Dollar", "10.00"]),
    ]
    step = len(lines) // (len(invalid) + 1)
    for k, (why, cells) in enumerate(invalid):
        pos = step * (k + 1) + k
        lines.insert(pos, cells)
        patterns_of_line.insert(pos, f"INVALID:{why}")

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(IBM_HEADER)
    w.writerows(lines)

    truth: dict = {
        "dataset": DATASET_NAME,
        "version": DATASET_VERSION,
        "seed": seed,
        "generator": "fni.synthetic.generate",
        "params": {"n_background": n_background, "n_accounts": n_accounts},
        "warning": "Invented data for software testing. Not IBM data, not real people, "
                   "not real exchange rates. Labels are designed ground truth, not predictions.",
        "patterns": {},
        "invalid_rows": [],
        # line numbers are 1-based physical lines; the header is line 1
        "exact_duplicate": {
            "original_line": next(i for i, l in enumerate(lines) if l is original_row) + 2,
            "duplicate_line": next(i for i, l in enumerate(lines) if l is dup_row) + 2,
        },
    }
    for idx, p in enumerate(patterns_of_line):
        line_no = idx + 2  # header is line 1
        if p is None:
            continue
        if p.startswith("INVALID:"):
            truth["invalid_rows"].append({"line_no": line_no, "why": p.split(":", 1)[1]})
        else:
            truth["patterns"].setdefault(p, []).append(line_no)
    return buf.getvalue(), truth


def write_dataset(out_dir: str | Path, seed: int = DEFAULT_SEED, **kw) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    text, truth = generate(seed, **kw)
    csv_path = out_dir / f"{DATASET_VERSION}_trans.csv"
    truth_path = out_dir / f"{DATASET_VERSION}_ground_truth.json"
    csv_path.write_text(text, encoding="utf-8", newline="")
    truth_path.write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")
    return csv_path, truth_path
