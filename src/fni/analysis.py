"""Descriptive statistics over validated transactions.

Money rule: amounts are only ever aggregated WITHIN one currency. The paid
side (``amount_paid`` / ``payment_currency``) and the received side
(``amount_received`` / ``receiving_currency``) are reported separately, and
no currency conversion is attempted.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from statistics import median

from .ingest import IngestResult, Transaction


def _money_stats(values: list[Decimal]) -> dict:
    return {
        "count": len(values),
        "total": str(sum(values, Decimal(0))),
        "min": str(min(values)),
        "median": str(median(values)),
        "max": str(max(values)),
    }


def _by_currency(txs: list[Transaction], amount_attr: str, ccy_attr: str) -> dict:
    groups: dict[str, list[Decimal]] = defaultdict(list)
    for t in txs:
        groups[getattr(t, ccy_attr)].append(getattr(t, amount_attr))
    return {ccy: _money_stats(v) for ccy, v in sorted(groups.items())}


def account_activity(txs: list[Transaction]) -> dict[str, dict]:
    act: dict[str, dict] = defaultdict(lambda: {
        "out_tx": 0, "in_tx": 0, "out_counterparties": set(), "in_counterparties": set(),
        "labeled_1_tx": 0,
    })
    for t in txs:
        s, d = t.source, t.target
        act[s]["out_tx"] += 1
        act[s]["out_counterparties"].add(d)
        act[d]["in_tx"] += 1
        act[d]["in_counterparties"].add(s)
        if t.label == 1:
            act[s]["labeled_1_tx"] += 1
            if d != s:
                act[d]["labeled_1_tx"] += 1
    out = {}
    for acct, a in act.items():
        cps = a["out_counterparties"] | a["in_counterparties"]
        out[acct] = {
            "out_tx": a["out_tx"],
            "in_tx": a["in_tx"],
            # a self-transfer counts once as out and once as in
            "total_tx": a["out_tx"] + a["in_tx"],
            "out_counterparties": len(a["out_counterparties"]),
            "in_counterparties": len(a["in_counterparties"]),
            "unique_counterparties": len(cps - {acct}),  # self excluded
            "labeled_1_tx": a["labeled_1_tx"],
        }
    return out


def summarize(result: IngestResult, top_n: int = 10) -> dict:
    txs = result.accepted
    activity = account_activity(txs)
    timestamps = [t.timestamp for t in txs]
    labels = Counter("unlabeled" if t.label is None else str(t.label) for t in txs)
    banks = {t.from_bank for t in txs} | {t.to_bank for t in txs}

    def top(key: str) -> list[dict]:
        ranked = sorted(activity.items(), key=lambda kv: (-kv[1][key], kv[0]))[:top_n]
        return [{"account": k, **v} for k, v in ranked]

    accounts_with_label1 = sum(1 for a in activity.values() if a["labeled_1_tx"] > 0)
    cross = sum(1 for t in txs if t.payment_currency != t.receiving_currency)
    self_tx = sum(1 for t in txs if t.source == t.target)

    return {
        "n_transactions": len(txs),
        "n_accounts": len(activity),
        "n_banks": len(banks),
        "date_range": ({"min": min(timestamps).isoformat(), "max": max(timestamps).isoformat()}
                       if timestamps else None),
        "amount_paid_by_payment_currency": _by_currency(txs, "amount_paid", "payment_currency"),
        "amount_received_by_receiving_currency": _by_currency(
            txs, "amount_received", "receiving_currency"),
        "payment_formats": dict(Counter(t.payment_format for t in txs).most_common()),
        "label_distribution": {
            "counts": dict(sorted(labels.items())),
            "share_label_1": (labels.get("1", 0) / len(txs)) if result.labeled and txs else None,
            "note": "Dataset labels ('Is Laundering') as provided in the file. Not model predictions.",
        },
        "accounts_touching_label_1_tx": accounts_with_label1,
        "cross_currency_transfers": cross,
        "self_transfers": self_tx,
        "top_accounts_by_unique_counterparties": top("unique_counterparties"),
        "top_accounts_by_transaction_count": top("total_tx"),
        "inconsistencies_and_limitations": _limitations(result, cross, self_tx),
    }


def _limitations(result: IngestResult, cross: int, self_tx: int) -> list[str]:
    notes = []
    if not result.accepted:
        notes.append("NO VALID TRANSACTIONS: every data row was rejected or the file has only a "
                     "header. All statistics below are empty, not zero activity.")
    rep = result.report()
    if rep["rejected"]:
        notes.append(f"{rep['rejected']} row(s) rejected; see ingestion_report.json and rejected_rows.csv.")
    if rep["exact_duplicate_rows_kept"]:
        notes.append(f"{rep['exact_duplicate_rows_kept']} exact duplicate row(s) kept as separate "
                     "transfers (a log can legitimately repeat identical rows; cannot be verified).")
    if cross:
        notes.append(f"{cross} cross-currency transfer(s): paid and received amounts are in different "
                     "currencies and are reported on separate sides, never summed together.")
    if self_tx:
        notes.append(f"{self_tx} self-transfer(s) (same bank+account on both sides), kept as self-loops.")
    same_ccy_diff = rep["warnings"].get("same_currency_paid_differs_from_received", 0)
    if same_ccy_diff:
        notes.append(f"{same_ccy_diff} same-currency row(s) where paid != received (fees or data noise?).")
    unknown = {k: v for k, v in rep["warnings"].items() if k.startswith("unknown_")}
    if unknown:
        notes.append(f"Unrecognized currency/payment-format values: {unknown}.")
    if result.truncated_at_limit:
        notes.append("Input was truncated with --limit: these are the first N PHYSICAL rows, neither "
                     "a random sample nor (for an unsorted file such as IBM HI-Small) a time window.")
    if not result.labeled:
        notes.append("File has no 'Is Laundering' column; label statistics are unavailable.")
    notes.append("Timestamps have minute resolution and no time zone in the source format.")
    notes.append("Labels mark transactions, not accounts; an account touching a label-1 transaction "
                 "is not itself labeled in the source.")
    return notes
