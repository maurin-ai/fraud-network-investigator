"""Read-only queries for the explorer (no training, no re-scoring, bounded memory).

Every connection is opened read-only (``mode=ro``). Unless ``reveal_labels=True``, an SQLite
authorizer DENIES any read of the ``labels`` table. Alert listing, sorting, filtering and context
selection therefore physically cannot use simulator labels. Labels are fetched afterwards, only
on explicit reveal, for rows already selected.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np

from ..modeling import FEATURES

PARTITIONS = ("validation", "test")
SORTS = {
    "score_hgb_desc": "score_hgb DESC, source_line ASC",
    "score_lr_desc": "score_lr DESC, source_line ASC",
    "time_asc": "minute ASC, source_line ASC",
    "time_desc": "minute DESC, source_line DESC",
}
DECISION_FILTERS = ("hgb_primary", "hgb_f1", "lr_primary", "lr_f1")
MAX_PAGE_SIZE = 200
# Context limits. ``max_edges`` bounds the EARLIER transfers drawn (history); the highlighted event is
# always drawn in addition. ``max_nodes`` bounds the accounts drawn, the event's own accounts included,
# so it must leave room for both of them (2; a self-transfer needs 1).
LIMITS = {"hops": (1, 2), "max_edges": (0, 200), "max_nodes": (2, 80), "hop2_per_account": (1, 10)}


def check_limit(name: str, value) -> int:
    """Strict integer in the allowed range, else ValueError (HTTP 400). bool/float/str are refused."""
    lo, hi = LIMITS[name]
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f"{name} must be an integer in [{lo}, {hi}], got {value!r}")
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be in [{lo}, {hi}], got {value}")
    return int(value)
TX_COLS = "source_line, minute, ts, src, dst, amount_paid, pay_ccy, amount_received, recv_ccy, fmt, partition"


class LabelAccessDenied(sqlite3.DatabaseError):
    pass


def connect(db: str | Path, reveal_labels: bool = False) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{Path(db).resolve()}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    if not reveal_labels:
        def auth(action, arg1, arg2, dbname, source):
            if action == sqlite3.SQLITE_READ and arg1 == "labels":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        con.set_authorizer(auth)
    return con


# ----------------------------------------------------------------- alerts

def alerts(con, partition="test", sort="score_hgb_desc", decision=None, pay_ccy=None, fmt=None,
           account=None, page=1, page_size=50) -> dict:
    if partition not in PARTITIONS:
        raise ValueError(f"partition must be one of {PARTITIONS}")
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {list(SORTS)}")
    for name, v, hi in (("page", page, None), ("page_size", page_size, MAX_PAGE_SIZE)):
        if isinstance(v, bool) or not isinstance(v, (int, np.integer)) or v < 1 or (hi and v > hi):
            raise ValueError(f"{name} must be an integer >= 1{f' and <= {hi}' if hi else ''}, got {v!r}")
    page, page_size = int(page), int(page_size)
    where, args = ["partition = ?"], [partition]
    if decision:
        if decision not in DECISION_FILTERS:
            raise ValueError(f"decision must be one of {DECISION_FILTERS}")
        where.append(f"{decision} = 1")
    if pay_ccy:
        where.append("pay_ccy = ?")
        args.append(pay_ccy)
    if fmt:
        where.append("fmt = ?")
        args.append(fmt)
    if account:
        where.append("(src = ? OR dst = ?)")
        args += [account, account]
    w = " AND ".join(where)
    total = con.execute(f"SELECT COUNT(*) FROM scored WHERE {w}", args).fetchone()[0]
    rows = con.execute(f"SELECT * FROM scored WHERE {w} ORDER BY {SORTS[sort]} LIMIT ? OFFSET ?",
                       args + [page_size, (page - 1) * page_size]).fetchall()
    return {"total": total, "page": page, "page_size": page_size,
            "pages": (total + page_size - 1) // page_size, "rows": [dict(r) for r in rows]}


def facets(con, table: str = "scored") -> dict:
    if table not in ("scored", "tx"):
        raise ValueError("table must be scored or tx")
    return {"pay_ccy": [r[0] for r in con.execute(f"SELECT DISTINCT pay_ccy FROM {table} ORDER BY 1")],
            "fmt": [r[0] for r in con.execute(f"SELECT DISTINCT fmt FROM {table} ORDER BY 1")]}


# ----------------------------------------------------------------- mode (benchmark vs demo)

def db_meta(con) -> dict:
    return {r[0]: json.loads(r[1]) for r in con.execute("SELECT key, value FROM meta")}


def db_mode(con) -> str:
    """``demo`` for the FNI synthetic demo database, ``benchmark`` for the IBM index (no mode key)."""
    row = con.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()
    return json.loads(row[0]) if row else "benchmark"


TX_SORTS = {"time_asc": "minute ASC, source_line ASC", "time_desc": "minute DESC, source_line DESC"}


def transactions(con, sort="time_asc", pay_ccy=None, fmt=None, account=None, page=1, page_size=50) -> dict:
    """Label-free, score-free listing of transactions (demo mode: there is no model to rank them)."""
    if sort not in TX_SORTS:
        raise ValueError(f"sort must be one of {list(TX_SORTS)}")
    for name, v, hi in (("page", page, None), ("page_size", page_size, MAX_PAGE_SIZE)):
        if isinstance(v, bool) or not isinstance(v, (int, np.integer)) or v < 1 or (hi and v > hi):
            raise ValueError(f"{name} must be an integer >= 1{f' and <= {hi}' if hi else ''}, got {v!r}")
    where, args = ["1 = 1"], []
    for col, val in (("pay_ccy", pay_ccy), ("fmt", fmt)):
        if val:
            where.append(f"{col} = ?")
            args.append(val)
    if account:
        where.append("(src = ? OR dst = ?)")
        args += [account, account]
    w = " AND ".join(where)
    total = con.execute(f"SELECT COUNT(*) FROM tx WHERE {w}", args).fetchone()[0]
    rows = con.execute(f"SELECT {TX_COLS} FROM tx WHERE {w} ORDER BY {TX_SORTS[sort]} LIMIT ? OFFSET ?",
                       args + [int(page_size), (int(page) - 1) * int(page_size)]).fetchall()
    return {"total": total, "page": int(page), "page_size": int(page_size),
            "pages": (total + int(page_size) - 1) // int(page_size), "rows": [dict(r) for r in rows]}


def demo_overview(con) -> dict:
    """Overview of the demo database, from its own meta table only (no benchmark file is read)."""
    m = db_meta(con)
    n = con.execute("SELECT COUNT(*) FROM tx").fetchone()[0]
    return {"mode": "demo", "dataset": m["dataset"], "transactions": n,
            "accounts": con.execute("SELECT COUNT(*) FROM (SELECT src AS a FROM tx UNION SELECT dst FROM tx)").fetchone()[0],
            "currencies": [r[0] for r in con.execute("SELECT DISTINCT pay_ccy FROM tx ORDER BY 1")],
            "guided_cases": m["guided_cases"], "notes": m["notes"],
            "model": {"available": False,
                      "note": "No model in this demo: no score or decision exists for these transactions."}}


# ----------------------------------------------------------------- context

def _history(con, acct, minute, limit):
    """Most recent transfers of ``acct`` STRICTLY before ``minute`` (as payer or payee)."""
    q = (f"SELECT {TX_COLS} FROM tx WHERE {{col}} = ? AND minute < ? "
         "ORDER BY minute DESC, source_line DESC LIMIT ?")
    rows = {r["source_line"]: dict(r) for r in con.execute(q.format(col="src"), (acct, minute, limit))}
    rows.update({r["source_line"]: dict(r) for r in con.execute(q.format(col="dst"), (acct, minute, limit))})
    return rows


def _count_history(con, accounts, minute) -> int:
    """Distinct earlier transfers touching any of ``accounts`` (1 or 2 accounts), exact count."""
    c = 0
    for a in accounts:
        c += con.execute("SELECT COUNT(*) FROM tx WHERE src = ? AND minute < ?", (a, minute)).fetchone()[0]
        c += con.execute("SELECT COUNT(*) FROM tx WHERE dst = ? AND minute < ?", (a, minute)).fetchone()[0]
        c -= con.execute("SELECT COUNT(*) FROM tx WHERE src = ? AND dst = ? AND minute < ?", (a, a, minute)).fetchone()[0]
    if len(accounts) == 2:
        s, d = accounts
        c -= con.execute("SELECT COUNT(*) FROM tx WHERE ((src = ? AND dst = ?) OR (src = ? AND dst = ?)) "
                         "AND minute < ?", (s, d, d, s, minute)).fetchone()[0]
    return c


def context(con, event: dict, hops: int = 1, max_edges: int = 60, max_nodes: int = 30,
            hop2_per_account: int = 3) -> dict:
    """Bounded, label-free, causal context of one event.

    Rules: history = transfers with minute < event minute (other same-minute events are excluded).
    Selection by recency (minute desc, source_line desc). The event itself is always included and
    highlighted. Edges are admitted in recency order while both node and edge budgets hold.
    """
    hops, max_edges, max_nodes = (check_limit("hops", hops), check_limit("max_edges", max_edges),
                                  check_limit("max_nodes", max_nodes))
    hop2_per_account = check_limit("hop2_per_account", hop2_per_account)
    m = event["minute"]
    focus = list(dict.fromkeys([event["src"], event["dst"]]))
    if len(focus) > max_nodes:  # unreachable with the ranges above; kept as an invariant
        raise ValueError(f"max_nodes={max_nodes} cannot hold the event's {len(focus)} accounts")
    cand = {}
    for a in focus:
        cand.update(_history(con, a, m, max_edges))
    hop1_total = _count_history(con, focus, m)
    order = sorted(cand.values(), key=lambda r: (-r["minute"], -r["source_line"]))

    # With hops=2, hop 1 may use at most 2/3 of the edge budget so that hop 2 is not starved.
    hop1_budget = max_edges - (max_edges // 3 if hops == 2 else 0)
    nodes = set(focus)
    edges = [{**event, "role": "event", "hop": 0}]
    skipped_nodes = 0
    for r in order:
        if len(edges) - 1 >= hop1_budget:
            break
        new = {r["src"], r["dst"]} - nodes
        if len(nodes) + len(new) > max_nodes:
            skipped_nodes += 1
            continue
        nodes |= new
        edges.append({**r, "role": "history", "hop": 1})
    hop1_shown = len(edges) - 1

    hop2 = {"requested": hops == 2, "per_account_limit": hop2_per_account, "shown": 0,
            "note": "hop-2 transfers are capped per account; their totals are not counted"}
    if hops == 2:
        seen = {e["source_line"] for e in edges}
        neighbours = [n for n in dict.fromkeys(x for e in edges[1:] for x in (e["src"], e["dst"])) if n not in focus]
        for nb in neighbours:
            if len(edges) - 1 >= max_edges:
                break
            more = sorted(_history(con, nb, m, hop2_per_account).values(),
                          key=lambda r: (-r["minute"], -r["source_line"]))[:hop2_per_account]
            for r in more:
                if r["source_line"] in seen or len(edges) - 1 >= max_edges:
                    continue
                new = {r["src"], r["dst"]} - nodes
                if len(nodes) + len(new) > max_nodes:
                    skipped_nodes += 1
                    continue
                nodes |= new
                seen.add(r["source_line"])
                edges.append({**r, "role": "history", "hop": 2})
                hop2["shown"] += 1

    # per-currency summary of SHOWN history for the focus accounts (never summed across currencies)
    summary = {}
    for a in focus:
        out_by, in_by = {}, {}
        for e in edges[1:]:
            if e["src"] == a:
                out_by.setdefault(e["pay_ccy"], [0, 0.0])
                out_by[e["pay_ccy"]][0] += 1
                out_by[e["pay_ccy"]][1] += float(e["amount_paid"])
            if e["dst"] == a:
                in_by.setdefault(e["recv_ccy"], [0, 0.0])
                in_by[e["recv_ccy"]][0] += 1
                in_by[e["recv_ccy"]][1] += float(e["amount_received"])
        summary[a] = {"paid_out_by_payment_currency": {k: {"transfers": v[0], "total": round(v[1], 2)} for k, v in out_by.items()},
                      "received_by_receiving_currency": {k: {"transfers": v[0], "total": round(v[1], 2)} for k, v in in_by.items()}}
    return {
        "rule": "history = transfers strictly before the event's minute; same-minute events excluded; "
                "selected by recency; labels never consulted",
        "focus_accounts": focus, "nodes": sorted(nodes), "edges": edges,
        "limits": {"hops": hops, "max_edges": max_edges, "max_nodes": max_nodes, "hop1_edge_budget": hop1_budget,
                   "meaning": "max_edges counts earlier (history) transfers only; the highlighted event is drawn "
                              "in addition. max_nodes counts all accounts drawn, the event's accounts included."},
        "counts": {"hop1_history_total": hop1_total, "hop1_history_shown": hop1_shown,
                   "hop1_history_omitted": hop1_total - hop1_shown,
                   "edges_skipped_by_node_budget": skipped_nodes, "hop2": hop2,
                   "nodes_shown": len(nodes), "history_edges_shown": len(edges) - 1},
        "summary_of_shown_history": summary,
    }


# ----------------------------------------------------------------- case

def case(db, source_line: int, hops=1, max_edges=60, max_nodes=30, reveal_labels=False) -> dict:
    # limits are validated before ANY query (no history is read with an invalid budget)
    hops, max_edges, max_nodes = (check_limit("hops", hops), check_limit("max_edges", max_edges),
                                  check_limit("max_nodes", max_nodes))
    if isinstance(source_line, bool) or not isinstance(source_line, (int, np.integer)) or source_line < 1:
        raise ValueError(f"source_line must be a positive integer, got {source_line!r}")
    con = connect(db, reveal_labels=False)  # selection always label-free
    try:
        ev = con.execute(f"SELECT {TX_COLS} FROM tx WHERE source_line = ?", (source_line,)).fetchone()
        if ev is None:
            raise KeyError(f"source_line {source_line} not found")
        ev = dict(ev)
        sc = con.execute("SELECT score_lr, score_hgb, lr_primary, lr_f1, hgb_primary, hgb_f1 FROM scored "
                         "WHERE source_line = ?", (source_line,)).fetchone()
        ft = con.execute("SELECT * FROM features WHERE source_line = ?", (source_line,)).fetchone()
        ctx = context(con, ev, hops, max_edges, max_nodes)
    finally:
        con.close()
    out = {"source_line": source_line, "transaction": ev,
           "model_decision": dict(sc) if sc else None,
           "features": {f: ft[f] for f in FEATURES} if ft else None,
           "features_note": "Model inputs as stored in the feature table. Context for investigation, "
                            "not an explanation of the score.",
           "context": ctx, "simulator_label": {"revealed": False}}
    if reveal_labels:
        lcon = connect(db, reveal_labels=True)
        try:
            lines = [source_line] + [e["source_line"] for e in ctx["edges"][1:]]
            q = f"SELECT source_line, label FROM labels WHERE source_line IN ({','.join('?' * len(lines))})"
            lab = {r[0]: r[1] for r in lcon.execute(q, lines)}
        finally:
            lcon.close()
        out["simulator_label"] = {
            "revealed": True,
            "note": "Retrospective view of the simulator's 'Is Laundering' label. Not used by the model, "
                    "the alert list or the context selection.",
            "event_label": lab.get(source_line),
            "context_labels": {str(k): v for k, v in lab.items() if k != source_line},
            "context_label_1_count": sum(1 for k, v in lab.items() if k != source_line and v == 1)}
    return out


# ----------------------------------------------------------------- overview

def overview(root: str | Path = ".") -> dict:
    r = Path(root)
    fm = json.loads((r / "outputs/ibm-hi-small/final_eval/freeze_manifest.json").read_text())
    tr = json.loads((r / "outputs/ibm-hi-small/final_eval/test_results.json").read_text())
    hg = json.loads((r / "outputs/ibm-hi-small/hgb/results.json").read_text())
    lr = json.loads((r / "outputs/ibm-hi-small/baseline_logreg/results.json").read_text())
    fmn = json.loads((r / "data/interim/ibm/hi-small_features_v1_1.manifest.json").read_text())
    lr_val_ap = [g for g in lr["logistic_regression_grid"] if g["C"] == lr["selected"]["C"]][0]["validation_average_precision"]
    return {
        "mode": "benchmark",
        "data": {"name": "IBM AML-Data HI-Small", "nature": "synthetic (IBM multi-agent simulator)",
                 "license": "CDLA-Sharing-1.0", "table_sha256": fm["table"]["sha256"],
                 # original HI-Small_Trans.csv, as recorded in the feature-table manifest (never re-hashed here)
                 "original_csv_sha256": fmn.get("derived_from", {}).get("original_sha256"),
                 "note": "Synthetic data. Labels come from the simulator, not from investigations."},
        "split": {"bounds": fmn["bounds"], "partitions": fmn["stats"]["partitions"],
                  "burn_in": "2022-09-01 (history only, not used to fit)",
                  "tail": "2022-09-11 to 09-18, excluded from fitting and evaluation"},
        "models": {
            "reference": {"validation_ap": lr["reference"]["validation_average_precision"],
                          "test_ap": tr["average_precision"]["reference_constant"]},
            "logistic": {"params": "L2, C=1, class_weight=balanced", "validation_ap": lr_val_ap,
                         "test_ap": tr["average_precision"]["logreg"], "test_ap_ci95": tr["bootstrap"]["logreg_ap_ci95"]},
            "hgb": {"params": "HistGradientBoosting lr=0.1, max_iter=800, class_weight=balanced",
                    "validation_ap": [g for g in hg["grid"] if g["config_id"] == hg["selected"]["config_id"]][0]["validation_average_precision"],
                    "test_ap": tr["average_precision"]["hgb"], "test_ap_ci95": tr["bootstrap"]["hgb_ap_ci95"]},
            "paired_difference_test": {"hgb_minus_logistic_ci95": tr["bootstrap"]["diff_hgb_minus_logreg_ci95"]},
        },
        "operating_points": {
            "primary": {"definition": "top 0.5 % of VALIDATION scores (frozen threshold, operator >=)",
                        "thresholds": {"logistic": fm["thresholds"]["logreg"]["primary_hex"],
                                       "hgb": fm["thresholds"]["hgb"]["primary_hex"]},
                        "validation": {"logistic": lr["operating_point_validation"], "hgb": hg["operating_point_validation"]},
                        "test": {"logistic": tr["operating_points"]["logreg_primary"], "hgb": tr["operating_points"]["hgb_primary"]}},
            "secondary": {"definition": "F1-maximising threshold on VALIDATION (frozen, operator >=)",
                          "thresholds": {"logistic": fm["thresholds"]["logreg"]["f1_secondary_hex"],
                                         "hgb": fm["thresholds"]["hgb"]["f1_secondary_hex"]},
                          "test": {"logistic": tr["operating_points"]["logreg_f1_secondary"],
                                   "hgb": tr["operating_points"]["hgb_f1_secondary"]}},
        },
        "scores_note": "Scores are decision_function values (log-odds of class-weighted models): "
                       "ranking scores, NOT probabilities of laundering.",
    }
