"""Plotly figure of a bounded case context (reuses the curve helpers of ``fni.visualize``).

One arrow per transfer (source_line), so direction, self-transfers and repeated transfers stay
visible. The figure never shows simulator labels: they live in a separate, opt-in panel.
"""

from __future__ import annotations

import html
import math

import networkx as nx
import plotly.graph_objects as go

from ..visualize import _bezier, _loop

ROLE_STYLE = {"event": ("This transaction", "#d9480f", 3.0), "history": ("Earlier transfer", "#94a3b8", 1.2)}


def figure(ctx: dict) -> go.Figure:
    g = nx.MultiDiGraph()
    g.add_nodes_from(ctx["nodes"])
    for e in ctx["edges"]:
        g.add_edge(e["src"], e["dst"], key=e["source_line"], **e)
    pos = nx.spring_layout(nx.Graph(g), seed=7, k=1.8 / math.sqrt(max(len(g), 1)), iterations=200)
    groups: dict = {}
    for u, v, k, d in g.edges(keys=True, data=True):
        groups.setdefault(tuple(sorted((u, v))), []).append((u, v, k, d))
    lines = {r: ([], []) for r in ROLE_STYLE}
    mids = {r: ([], [], []) for r in ROLE_STYLE}
    ann = []
    for (a, b), es in groups.items():
        es.sort(key=lambda e: (e[3]["minute"], e[2]))
        n = len(es)
        for i, (u, v, k, d) in enumerate(es):
            if u == v:
                pts = _loop(pos[u], 0.04 + 0.02 * i)
            else:
                curv = (i - (n - 1) / 2) * 0.18 if n > 1 else 0.0
                pts = _bezier(pos[u], pos[v], -curv if (u, v) != (a, b) else curv)
            r = d["role"]
            lines[r][0].extend([p[0] for p in pts] + [None])
            lines[r][1].extend([p[1] for p in pts] + [None])
            m = pts[len(pts) // 2]
            amt = f"{d['amount_paid']} {d['pay_ccy']}"
            if d["recv_ccy"] != d["pay_ccy"] or d["amount_received"] != d["amount_paid"]:
                amt += f" → {d['amount_received']} {d['recv_ccy']}"
            mids[r][0].append(m[0]); mids[r][1].append(m[1])
            mids[r][2].append(f"<b>source_line {d['source_line']}</b> ({ROLE_STYLE[r][0].lower()})<br>"
                              f"{html.escape(u)} → {html.escape(v)}<br>{d['ts']}<br>{html.escape(amt)}<br>"
                              f"{html.escape(d['fmt'])}")
            if u != v:
                ann.append(dict(x=pts[-1][0], y=pts[-1][1], ax=pts[-4][0], ay=pts[-4][1], xref="x", yref="y",
                                axref="x", ayref="y", showarrow=True, arrowhead=3, arrowsize=1.1,
                                arrowwidth=ROLE_STYLE[r][2] * 0.8, standoff=8, arrowcolor=ROLE_STYLE[r][1], text=""))
    fig = go.Figure()
    for r in ("history", "event"):
        name, color, width = ROLE_STYLE[r]
        if lines[r][0]:
            fig.add_trace(go.Scatter(x=lines[r][0], y=lines[r][1], mode="lines", name=name, hoverinfo="skip",
                                     line=dict(color=color, width=width), legendgroup=r))
            fig.add_trace(go.Scatter(x=mids[r][0], y=mids[r][1], mode="markers", hovertext=mids[r][2],
                                     hoverinfo="text", marker=dict(size=7, color=color, symbol="diamond"),
                                     showlegend=False, legendgroup=r))
    ev = ctx["edges"][0]
    role_of = {ev["src"]: "Payer of this transaction", ev["dst"]: "Payee of this transaction"}
    if ev["src"] == ev["dst"]:
        role_of[ev["src"]] = "Payer and payee (self-transfer)"
    colors = {"Payer of this transaction": "#1d4ed8", "Payee of this transaction": "#0f766e",
              "Payer and payee (self-transfer)": "#7c3aed", "Other account": "#64748b"}
    for label, color in colors.items():
        ns = [n for n in g.nodes if role_of.get(n, "Other account") == label]
        if not ns:
            continue
        fig.add_trace(go.Scatter(
            x=[pos[n][0] for n in ns], y=[pos[n][1] for n in ns], mode="markers+text", name=label,
            text=[n.split(":", 1)[1] for n in ns], textposition="top center", textfont=dict(size=10),
            hovertext=[f"<b>{html.escape(n)}</b><br>shown here: out {g.out_degree(n)} / in {g.in_degree(n)} transfers"
                       for n in ns], hoverinfo="text",
            marker=dict(size=[18 if n in role_of else 11 for n in ns], color=color,
                        line=dict(width=1.5, color="white"))))
    fig.update_layout(annotations=ann, showlegend=True, hovermode="closest", height=520,
                      legend=dict(orientation="h", y=-0.04), margin=dict(l=8, r=8, t=8, b=30),
                      xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor="x"),
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
    return fig
