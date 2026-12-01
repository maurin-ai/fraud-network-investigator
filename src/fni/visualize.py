"""Self-contained interactive HTML report (Plotly network + data summary).

Each network view is a small ego network (bounded by ``max_nodes``). Every
transfer is drawn as its own curved arrow, so parallel transfers stay visible.
Hover a node for account details, hover the dot in the middle of an edge for
the transfer details.
"""

from __future__ import annotations

import html
import json
import math

import networkx as nx
import plotly.graph_objects as go
import plotly.io as pio
from plotly.offline import get_plotlyjs

from .graph import counterparties
from .notices import notices_html

EDGE_STYLE = {
    1: ("Transfer labeled 1 in dataset", "#c2410c"),
    0: ("Transfer labeled 0 in dataset", "#94a3b8"),
    None: ("Transfer (unlabeled)", "#2563eb"),
}
NODE_STYLE = {
    "focus": ("Focus account", "#111827"),
    "label1": ("Account touching a label-1 transfer", "#ea580c"),
    "other": ("Other account", "#0ea5e9"),
}


def _bezier(p0, p1, curvature):
    (x0, y0), (x1, y1) = p0, p1
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    dx, dy = x1 - x0, y1 - y0
    cx, cy = mx - dy * curvature, my + dx * curvature
    pts = []
    for i in range(21):
        t = i / 20
        pts.append(((1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t ** 2 * x1,
                    (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t ** 2 * y1))
    return pts


def _loop(p, radius=0.06):
    x, y = p
    return [(x + radius * math.cos(a) - radius, y + radius * math.sin(a) + radius)
            for a in [i / 20 * 2 * math.pi for i in range(21)]]


def _edge_hover(u, v, d) -> str:
    amt = f"{d['amount_paid']} {d['payment_currency']}"
    if d["receiving_currency"] != d["payment_currency"] or d["amount_received"] != d["amount_paid"]:
        amt += f" → received {d['amount_received']} {d['receiving_currency']}"
    lab = "unlabeled" if d["label"] is None else f"{d['label']} (dataset label)"
    return (f"<b>{html.escape(d['tx_id'])}</b> (source line {d['line_no']})<br>"
            f"{html.escape(u)} → {html.escape(v)}<br>{d['timestamp']}<br>"
            f"{html.escape(amt)}<br>{html.escape(d['payment_format'])}<br>label: {lab}")


def network_figure(sub: nx.MultiDiGraph, info: dict, full: nx.MultiDiGraph) -> go.Figure:
    pos = nx.spring_layout(nx.Graph(sub), seed=7, k=1.6 / math.sqrt(max(len(sub), 1)), iterations=200)
    center = info["center"]

    # Group parallel/antiparallel edges by unordered pair to assign curvatures.
    groups: dict[tuple, list] = {}
    for u, v, k, d in sub.edges(keys=True, data=True):
        groups.setdefault(tuple(sorted((u, v))), []).append((u, v, k, d))

    lines = {lab: ([], []) for lab in EDGE_STYLE}
    mids = {lab: ([], [], []) for lab in EDGE_STYLE}
    annotations = []
    for (a, b), edges in groups.items():
        edges.sort(key=lambda e: (e[3]["timestamp"], e[2]))
        n = len(edges)
        for i, (u, v, k, d) in enumerate(edges):
            if u == v:
                pts = _loop(pos[u], 0.04 + 0.02 * i)
            else:
                curv = (i - (n - 1) / 2) * 0.18 if n > 1 else 0.0
                if (u, v) != (a, b):  # opposite direction -> mirror so it bends the other way
                    curv = -curv
                pts = _bezier(pos[u], pos[v], curv)
            xs, ys = lines[d["label"]]
            xs += [p[0] for p in pts] + [None]
            ys += [p[1] for p in pts] + [None]
            mx, my, mt = mids[d["label"]]
            m = pts[len(pts) // 2]
            mx.append(m[0]); my.append(m[1]); mt.append(_edge_hover(u, v, d))
            if u != v:
                annotations.append(dict(
                    x=pts[-1][0], y=pts[-1][1], ax=pts[-4][0], ay=pts[-4][1],
                    xref="x", yref="y", axref="x", ayref="y", showarrow=True,
                    arrowhead=3, arrowsize=1.2, arrowwidth=1.3, standoff=9,
                    arrowcolor=EDGE_STYLE[d["label"]][1], text=""))

    fig = go.Figure()
    for lab, (name, color) in EDGE_STYLE.items():
        xs, ys = lines[lab]
        if not xs:
            continue
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", name=name, hoverinfo="skip",
                                 line=dict(color=color, width=2 if lab == 1 else 1.2),
                                 legendgroup=str(lab)))
        mx, my, mt = mids[lab]
        fig.add_trace(go.Scatter(x=mx, y=my, mode="markers", hovertext=mt, hoverinfo="text",
                                 marker=dict(size=7, color=color, symbol="diamond"),
                                 showlegend=False, legendgroup=str(lab)))

    cats = {c: ([], [], [], [], []) for c in NODE_STYLE}
    for nd, attrs in sub.nodes(data=True):
        cat = "focus" if nd == center else ("label1" if attrs.get("n_label_1_edges") else "other")
        fx, fy, ft, fs, fl = cats[cat]
        x, y = pos[nd]
        fx.append(x); fy.append(y)
        hover = (f"<b>{html.escape(nd)}</b><br>bank {html.escape(attrs['bank'])}, "
                 f"account {html.escape(attrs['account'])}<br>hops from focus: {attrs['hop']}<br>"
                 f"in full graph: out {full.out_degree(nd)} / in {full.in_degree(nd)} transfers, "
                 f"{len(counterparties(full, nd))} counterparties<br>"
                 f"transfers labeled 1 (dataset): {attrs.get('n_label_1_edges', 0)}")
        ft.append(hover)
        fs.append(10 + 3 * math.sqrt(full.degree(nd)))
        fl.append(attrs["account"] if cat != "other" or len(sub) <= 30 else "")
    for cat, (name, color) in NODE_STYLE.items():
        fx, fy, ft, fs, fl = cats[cat]
        if not fx:
            continue
        fig.add_trace(go.Scatter(
            x=fx, y=fy, mode="markers+text", name=name, hovertext=ft, hoverinfo="text",
            text=fl, textposition="top center", textfont=dict(size=10),
            marker=dict(size=fs, color=color, line=dict(width=1.5, color="white"))))

    omitted = ""
    if info["truncated"]:
        budgets = [b for b, hit in (("node", info["node_budget_hit"]), ("transfer", info["edge_budget_hit"])) if hit]
        omitted = (f"<br><span style='color:#b45309'>Not drawn: {info['omitted_nodes']} account(s) and "
                   f"{info['omitted_edges']} transfer(s) ({' and '.join(budgets)} budget). "
                   f"Display limit only; the analysis uses the full graph.</span>")
    fig.update_layout(
        title=dict(text=f"Ego network of {html.escape(center)} · {info['hops']} hop(s), direction "
                        f"{info['direction']} · showing {info['shown_nodes']} of {info['reachable_nodes']} "
                        f"accounts and {info['shown_edges']} of {info['reachable_edges']} transfers{omitted}",
                   font=dict(size=13)),
        annotations=annotations, showlegend=True, hovermode="closest",
        legend=dict(orientation="h", y=-0.05), margin=dict(l=10, r=10, t=70, b=40),
        xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor="x"),
        plot_bgcolor="white", height=640,
    )
    return fig


def _table(rows: list[dict], cols: list[str]) -> str:
    head = "".join(f"<th>{html.escape(c)}</th>" for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(r.get(c, '')))}</td>" for c in cols) + "</tr>"
                   for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


CSS = """
:root{--fg:#111827;--muted:#4b5563;--line:#e5e7eb;--bg:#ffffff;--panel:#f8fafc;--warn:#fff7ed;--warnline:#fdba74}
body{font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:var(--fg);background:var(--bg);margin:0}
main{max-width:1180px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 8px;border-bottom:1px solid var(--line);padding-bottom:4px}
.muted{color:var(--muted)}.prov{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px 14px;font-size:12.5px}
.prov code{word-break:break-all}.warn{background:var(--warn);border:1px solid var(--warnline);border-radius:6px;padding:10px 14px;margin:12px 0}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:12px 0}
.kpi{border:1px solid var(--line);border-radius:6px;padding:8px 12px}.kpi b{display:block;font-size:20px}
table{border-collapse:collapse;width:100%;margin:6px 0 14px;font-size:13px;display:block;overflow-x:auto}
th,td{border-bottom:1px solid var(--line);padding:4px 8px;text-align:left;white-space:nowrap}th{background:var(--panel)}
.empty{background:var(--warn);border:1px solid var(--warnline);border-radius:6px;padding:14px}
select{font-size:14px;padding:4px;max-width:100%}.cols{display:grid;grid-template-columns:1fr 1fr;gap:18px}
@media(max-width:800px){.cols{grid-template-columns:1fr}}
.notices{border:1px solid var(--line);border-radius:6px;padding:8px 12px;font-size:12.5px}
.notices pre{white-space:pre-wrap;font-size:11.5px;max-height:480px;overflow:auto}
"""


def _ts(date_range: dict | None, key: str) -> str:
    return date_range[key].replace("T", " ")[:16] if date_range else "—"


def render_report(summary: dict, ingest_report: dict, provenance: dict,
                  views: list[tuple[str, go.Figure]], rejected_preview: list[dict]) -> str:
    s = summary
    kp = [("Accepted transactions", s["n_transactions"]), ("Accounts (bank:id)", s["n_accounts"]),
          ("Banks", s["n_banks"]), ("Rejected rows", ingest_report["rejected"]),
          ("First timestamp", _ts(s["date_range"], "min")),
          ("Last timestamp", _ts(s["date_range"], "max"))]
    kpis = "".join(f'<div class="kpi"><span class="muted">{html.escape(k)}</span><b>{html.escape(str(v))}</b></div>'
                   for k, v in kp)

    def ccy_rows(d):
        return [{"currency": c, **v} for c, v in d.items()]

    ccy_cols = ["currency", "count", "total", "min", "median", "max"]
    lab = s["label_distribution"]
    lab_rows = [{"label": k, "transactions": v} for k, v in lab["counts"].items()]
    top_cols = ["account", "unique_counterparties", "out_counterparties", "in_counterparties",
                "out_tx", "in_tx", "labeled_1_tx"]
    top_cols2 = ["account", "total_tx", "out_tx", "in_tx", "unique_counterparties", "labeled_1_tx"]

    options, divs = [], []
    for i, (label, fig) in enumerate(views):
        options.append(f'<option value="{i}">{html.escape(label)}</option>')
        div = pio.to_html(fig, include_plotlyjs=False, full_html=False, div_id=f"net{i}",
                          config={"displaylogo": False, "responsive": True})
        divs.append(f'<div class="netview" id="view{i}" style="display:{"block" if i == 0 else "none"}">{div}</div>')

    if not views:
        divs = ['<p class="empty"><b>No valid transactions: there is nothing to draw.</b> '
                'Every data row was rejected or the file has only a header. See the ingestion '
                'report below for the reasons.</p>']
    rej_reasons = [{"reason": k, "rows": v} for k, v in ingest_report["rejection_reasons"].items()]
    warn_rows = [{"warning": k, "rows": v} for k, v in ingest_report["warnings"].items()]
    js = get_plotlyjs()
    notices = notices_html(js)  # refuses if the bundle is not the version the notices cover
    plotly_js = f"<script>{js}</script>"  # inline: the page works offline
    prov_json = json.dumps(provenance).replace("</", "<\\/")

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fraud Network Investigator</title><style>{CSS}</style>{plotly_js}</head>
<body><main>
<h1>Fraud Network Investigator — exploratory network view</h1>
<div class="muted">Delivery 1: ingestion, descriptive analysis and transaction network. No model has been trained.</div>
<div class="prov"><b>Data source:</b> {html.escape(provenance['dataset'])}<br>
<b>File:</b> <code>{html.escape(provenance['source_path'])}</code><br>
<b>SHA-256:</b> <code>{html.escape(provenance['source_sha256'])}</code> · {provenance['source_bytes']} bytes<br>
<b>Generated:</b> {html.escape(provenance['generated_at'])} by <code>{html.escape(provenance['tool'])}</code></div>
<div class="warn"><b>How to read this.</b> Colors marked “label 1” come from the dataset's own
<code>Is Laundering</code> column — they are <b>dataset labels, not predictions</b>. Shapes such as cycles,
fan-in or fan-out are common in legitimate activity too (payroll, merchants, rent); a pattern on its own is
<b>not evidence</b> of illicit activity.</div>

<h2>Summary</h2><div class="kpis">{kpis}</div>
<div class="cols"><div><h3>Amount paid, by payment currency</h3>{_table(ccy_rows(s['amount_paid_by_payment_currency']), ccy_cols)}</div>
<div><h3>Amount received, by receiving currency</h3>{_table(ccy_rows(s['amount_received_by_receiving_currency']), ccy_cols)}</div></div>
<p class="muted">Totals are never added across currencies and no exchange rates are applied.
Cross-currency transfers: {s['cross_currency_transfers']} · self-transfers: {s['self_transfers']}.</p>
<div class="cols"><div><h3>Dataset labels</h3>{_table(lab_rows, ['label', 'transactions'])}
<p class="muted">{html.escape(lab['note'])} Accounts touching ≥1 label-1 transfer: {s['accounts_touching_label_1_tx']}.</p></div>
<div><h3>Payment formats</h3>{_table([{'format': k, 'transactions': v} for k, v in s['payment_formats'].items()], ['format', 'transactions'])}</div></div>

<h2>Transaction network</h2>
{f'<p>Choose a focus account: <select id="viewsel" onchange="showView(this.value)">{"".join(options)}</select></p>' if views else ''}
<p class="muted">Nodes are accounts (bank:account). Every arrow is one transfer from payer to payee; repeated
transfers between the same pair are drawn as separate curves. Hover the diamond on an edge for transfer details.
Other accounts: <code>python -m fni demo --focus BANK:ACCOUNT</code>.</p>
{''.join(divs)}

<h2>Most connected and most active accounts</h2>
<h3>By unique counterparties</h3>{_table(s['top_accounts_by_unique_counterparties'], top_cols)}
<h3>By number of transfers (in + out)</h3>{_table(s['top_accounts_by_transaction_count'], top_cols2)}

<h2>Ingestion report</h2>
<p>Rows read: {ingest_report['rows_read']} · accepted: {ingest_report['accepted']} · rejected: {ingest_report['rejected']}
· exact duplicates kept: {ingest_report['exact_duplicate_rows_kept']}</p>
<div class="cols"><div><h3>Rejection reasons</h3>{_table(rej_reasons, ['reason', 'rows'])}</div>
<div><h3>Warnings (rows accepted)</h3>{_table(warn_rows, ['warning', 'rows'])}</div></div>
<h3>Rejected rows (first {len(rejected_preview)})</h3>{_table(rejected_preview, ['line_no', 'reasons', 'raw_cells_json'])}

<h2>Limitations and inconsistencies</h2><ul>{''.join(f'<li>{html.escape(x)}</li>' for x in s['inconsistencies_and_limitations'])}</ul>
<script>
function showView(i){{document.querySelectorAll('.netview').forEach(function(el){{el.style.display='none'}});
var el=document.getElementById('view'+i);el.style.display='block';
var g=document.getElementById('net'+i);if(window.Plotly&&g){{Plotly.Plots.resize(g)}}}}
</script>
<h2>Third-party software</h2>
<p class="muted">This page embeds the plotly.js library so that it works offline. plotly.js and the components
bundled with it keep their own licenses; their notices are reproduced below and in
<code>THIRD_PARTY_NOTICES.md</code> of the project.</p>
{notices}
<script type="application/json" id="fni-provenance">{prov_json}</script>
</main></body></html>"""
