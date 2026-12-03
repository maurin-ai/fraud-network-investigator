"""Plotly figure of a bounded case context (reuses the curve helpers of ``fni.visualize``).

One arrow per transfer (source_line), so direction, self-transfers and repeated transfers stay visible.
The figure never shows simulator labels, and nothing in it depends on them: the layout uses only the
structure of the drawn transfers (who paid whom, and when).

Layout (deterministic, structural; no random spring layout):
* the selected transaction is a thick horizontal arrow: payer on the left, payee on the right (a
  self-transfer is one node in the centre);
* direction decides the side: accounts that PAID the payer sit top-left and accounts the payer PAID
  sit bottom-left; accounts the payee PAID sit top-right and accounts that PAID the payee sit
  bottom-right. A group that is alone on its side uses the whole half. Accounts linked to both payer
  and payee sit on the centre line, above or below the selected transaction;
* within a group, accounts are ordered by the time of their first transfer with the focus account, so
  reading an arc follows the timeline;
* hop-2 accounts fan out beyond the hop-1 account that links them;
* a final pass keeps accounts apart and away from the selected transaction's arrow.

Theme: the figure carries the light palette; ``meta``/``name`` tags (``edge-history``, ``edge-hop2``,
``edge-event``, ``node-payer``, ``node-payee``, ``node-self``, ``node-other``) let the page switch to the
dark palette without recomputing anything.
"""

from __future__ import annotations

import html
import math

import networkx as nx
import plotly.graph_objects as go

from ..visualize import _bezier, _loop

# light palette (the page swaps in the dark one by tag)
EDGE_STYLE = {  # tag: (legend name, colour, width, dash)
    "edge-history": ("Earlier transfer", "#8fa69c", 1.8, "solid"),
    "edge-hop2": ("Earlier transfer (hop 2)", "#8fa69c", 1.6, "dash"),
    "edge-event": ("Selected transaction", "#b4261a", 4.5, "solid"),
}
NODE_STYLE = {  # tag: (legend name, colour, marker size)
    "node-payer": ("Payer", "#1d4ed8", 30),
    "node-payee": ("Payee", "#0f766e", 30),
    "node-self": ("Payer and payee (self-transfer)", "#b7791f", 30),
    "node-other": ("Other account", "#5d736b", 15),
}
OUTLINE = "#ffffff"
GAP_X, GAP_Y = 0.95, 0.36  # two accounts closer than this in BOTH directions are separated (labels are wide)
EVENT_CLEARANCE = 0.45      # minimal distance between an account and the selected transaction's arrow
LEGEND_RANK = {"edge-event": 1, "node-payer": 2, "node-payee": 3, "node-self": 3, "edge-history": 4, "edge-hop2": 5,
               "node-other": 6}


def _first_minute(g: nx.MultiDiGraph, a: str, b: str) -> tuple:
    """(minute, source_line) of the earliest drawn transfer between a and b, in either direction."""
    ms = [(d["minute"], d["source_line"]) for u, v, d in g.edges(data=True) if {u, v} == {a, b}]
    return min(ms) if ms else (10 ** 12, 0)


def _spread(nodes: list, a0: float, a1: float, centre: tuple, radius: float, pos: dict, angle: dict) -> None:
    """Place ``nodes`` evenly on the arc a0 -> a1 (degrees) around ``centre``."""
    n = len(nodes)
    for i, node in enumerate(nodes):
        t = 0.5 if n == 1 else i / (n - 1)
        a = math.radians(a0 + (a1 - a0) * t)
        pos[node] = (centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a))
        angle[node] = a


def _layout(g: nx.MultiDiGraph, payer: str, payee: str) -> dict:
    pos, angle = {}, {}
    self_event = payer == payee
    focus = {payer, payee}
    neigh = {n: set() for n in g.nodes}
    for u, v in g.edges():
        if u != v:
            neigh[u].add(v)
            neigh[v].add(u)
    hop1 = sorted(n for n in g.nodes if n not in focus and neigh[n] & focus)

    def flows(n, f):  # does n pay f / does f pay n (shown transfers)
        return g.has_edge(n, f), g.has_edge(f, n)

    groups = {"P_in": [], "P_out": [], "Q_out": [], "Q_in": [], "both": []}
    for n in hop1:
        side = [f for f in dict.fromkeys((payer, payee)) if f in neigh[n]]
        if len(side) == 2:
            groups["both"].append(n)
            continue
        f = side[0]
        to_f, from_f = flows(n, f)
        if to_f and from_f:  # both directions: the earliest transfer decides
            to_f = (min(d["minute"] for d in g.get_edge_data(n, f).values())
                    <= min(d["minute"] for d in g.get_edge_data(f, n).values()))
        if f == payer:
            groups["P_in" if to_f else "P_out"].append(n)
        else:
            groups["Q_in" if to_f else "Q_out"].append(n)
    for k, f in (("P_in", payer), ("P_out", payer), ("Q_out", payee), ("Q_in", payee), ("both", payer)):
        groups[k].sort(key=lambda n, f=f: (_first_minute(g, n, f), n))

    # hop-2 children per hop-1 parent (first linking parent in sorted order)
    placed = focus | set(hop1)
    children: dict = {p: [] for p in hop1}
    for n in sorted(x for x in g.nodes if x not in placed):
        parents = sorted(neigh[n] & set(hop1)) or sorted(neigh[n] & placed)
        if parents and parents[0] in children:
            children[parents[0]].append(n)
        elif parents:
            children.setdefault(parents[0], []).append(n)
    weight = {n: 1 + 0.6 * len(children.get(n, [])) for n in hop1}

    def radius(nodes):
        return max(1.25, 0.34 * sum(weight[n] for n in nodes) + 0.6)

    # half-distance between payer and payee grows with the crowd around them, so both fans have room
    side_r = [radius(groups["P_in"] + groups["P_out"]) if groups["P_in"] or groups["P_out"] else 1.0,
              radius(groups["Q_in"] + groups["Q_out"]) if groups["Q_in"] or groups["Q_out"] else 1.0]
    h = 0.0 if self_event else max(1.0, 0.45 * max(side_r))
    P, Q = (-h, 0.0), (h, 0.0)
    pos[payer], pos[payee] = P, Q

    if self_event:
        _spread(groups["P_in"], 160, 20, P, radius(groups["P_in"]), pos, angle)
        _spread(groups["P_out"], 200, 340, P, radius(groups["P_out"]), pos, angle)
    else:
        # left side (payer): incoming top-left, outgoing bottom-left; a lone group uses the whole half
        pin, pout = groups["P_in"], groups["P_out"]
        if pin and pout:
            _spread(pin, 100, 170, P, radius(pin), pos, angle)
            _spread(pout, 190, 260, P, radius(pout), pos, angle)
        elif len(pin) >= 4 or len(pout) >= 4:
            _spread(pin or pout, 100, 260, P, radius(pin or pout), pos, angle)
        else:
            _spread(pin, 110, 160, P, radius(pin), pos, angle)
            _spread(pout, 200, 250, P, radius(pout), pos, angle)
        qout, qin = groups["Q_out"], groups["Q_in"]
        if qout and qin:
            _spread(qout, 80, 10, Q, radius(qout), pos, angle)
            _spread(qin, -10, -80, Q, radius(qin), pos, angle)
        elif len(qout) >= 4 or len(qin) >= 4:
            _spread(qout or qin, 80, -80, Q, radius(qout or qin), pos, angle)
        else:
            _spread(qout, 70, 20, Q, radius(qout), pos, angle)
            _spread(qin, -20, -70, Q, radius(qin), pos, angle)
        for i, n in enumerate(groups["both"]):
            k = i // 2 + 1
            pos[n] = (0.0, (0.95 + 0.6 * (k - 1)) * (1 if i % 2 == 0 else -1))
            angle[n] = math.pi / 2 if i % 2 == 0 else -math.pi / 2

    # hop-2: fan out beyond the parent, away from the focus pair
    for parent, kids in children.items():
        if parent not in pos:
            continue
        px, py = pos[parent]
        a = angle.get(parent, math.atan2(py, px))
        n = len(kids)
        for i, kid in enumerate(kids):
            off = 0.0 if n == 1 else (i - (n - 1) / 2) * math.radians(min(32, 96 / n))
            pos[kid] = (px + 1.2 * math.cos(a + off), py + 1.2 * math.sin(a + off))
            angle[kid] = a + off
    for n in g.nodes:  # anything not reached (should not happen): place on a far ring
        if n not in pos:
            pos[n] = (0.0, -3.0)

    # keep accounts (and their horizontal labels) apart, and off the selected transaction's arrow;
    # payer and payee stay fixed. Separation is vertical first, because labels are wider than tall.
    movable = [n for n in sorted(g.nodes) if n not in focus]
    xs = [p[0] for p in pos.values()]
    # a label is ~75 px wide; on a ~1100 px wide graph that is about 9 % of the horizontal extent
    gap_x = max(GAP_X, 0.095 * (max(xs) - min(xs) + 2.0))
    for _ in range(300):
        moved = False
        for i, a in enumerate(movable):
            for b in list(focus) + movable[i + 1:]:
                (ax, ay), (bx, by) = pos[a], pos[b]
                dx, dy = ax - bx, ay - by
                if abs(dx) < gap_x and abs(dy) < GAP_Y:
                    sgn = 1.0 if (dy > 0 or (dy == 0 and a > b)) else -1.0
                    push = (GAP_Y - abs(dy)) / (1 if b in focus else 2) + 1e-3
                    pos[a] = (ax, ay + sgn * push)
                    if b not in focus:
                        pos[b] = (bx, by - sgn * push)
                    moved = True
            ax, ay = pos[a]
            if not self_event and -h <= ax <= h and abs(ay) < EVENT_CLEARANCE:
                pos[a] = (ax, math.copysign(EVENT_CLEARANCE, ay if ay else 1.0))
                moved = True
        if not moved:
            break
    return pos


def _amount(d: dict) -> str:
    amt = f"{d['amount_paid']} {d['pay_ccy']}"
    if d["recv_ccy"] != d["pay_ccy"] or d["amount_received"] != d["amount_paid"]:
        amt += f" → received {d['amount_received']} {d['recv_ccy']}"
    return amt


def figure(ctx: dict) -> go.Figure:
    g = nx.MultiDiGraph()
    g.add_nodes_from(ctx["nodes"])
    for e in ctx["edges"]:
        g.add_edge(e["src"], e["dst"], key=e["source_line"], **e)
    ev = ctx["edges"][0]
    payer, payee = ev["src"], ev["dst"]
    pos = _layout(g, payer, payee)
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
    loop_r = 0.09 * span / 4 + 0.06

    def tag_of(d):
        return "edge-event" if d["role"] == "event" else ("edge-hop2" if d.get("hop") == 2 else "edge-history")

    groups: dict = {}
    for u, v, k, d in g.edges(keys=True, data=True):
        groups.setdefault(tuple(sorted((u, v))), []).append((u, v, k, d))
    lines = {t: ([], []) for t in EDGE_STYLE}
    mids = {t: ([], [], []) for t in EDGE_STYLE}
    ann = []
    node_size = {n: NODE_STYLE["node-payer"][2] if n in (payer, payee) else NODE_STYLE["node-other"][2] for n in g.nodes}
    for (a, b), es in groups.items():
        es.sort(key=lambda e: (e[3]["minute"], e[2]))
        n = len(es)
        for i, (u, v, k, d) in enumerate(es):
            if u == v:
                pts = _loop(pos[u], loop_r * (1 + 0.35 * i))
            else:
                curv = (i - (n - 1) / 2) * 0.22 if n > 1 else 0.0
                pts = _bezier(pos[u], pos[v], -curv if (u, v) != (a, b) else curv)
            t = tag_of(d)
            lines[t][0].extend([p[0] for p in pts] + [None])
            lines[t][1].extend([p[1] for p in pts] + [None])
            m = pts[len(pts) // 2]
            mids[t][0].append(m[0])
            mids[t][1].append(m[1])
            role = "selected transaction" if t == "edge-event" else ("earlier transfer, hop 2" if t == "edge-hop2"
                                                                     else "earlier transfer")
            mids[t][2].append(
                f"<b>Line {d['source_line']}</b> · {role}<br>{html.escape(d['ts'])}<br>"
                f"{html.escape(u)} → {html.escape(v)}<br><b>{html.escape(_amount(d))}</b><br>{html.escape(d['fmt'])}"
                + ("<br>self-transfer" if u == v else ""))
            # arrowhead at the target node's edge, pointing along the end of the curve. The tail is a fixed number of
            # PIXELS behind the head (axref="pixel"; equal axis scales keep the direction), so the head is drawn at
            # every screen size and zoom level without the arrow's own line covering a dashed edge.
            (x0, y0), (x1, y1) = pts[-3], pts[-1]
            norm = math.hypot(x1 - x0, y1 - y0) or 1.0
            standoff = node_size[v] / 2 + 1
            tail = standoff + (18 if t == "edge-event" else 12)
            ann.append(dict(x=x1, y=y1, ax=-(x1 - x0) / norm * tail, ay=(y1 - y0) / norm * tail, xref="x", yref="y",
                            axref="pixel", ayref="pixel", showarrow=True, arrowhead=2,
                            arrowsize=1.0 if t == "edge-event" else 1.3,
                            arrowwidth=EDGE_STYLE[t][2] if t == "edge-event" else EDGE_STYLE[t][2] + 0.2,
                            standoff=standoff, startstandoff=0, arrowcolor=EDGE_STYLE[t][1], text="",
                            name=t))
    fig = go.Figure()
    for t in ("edge-hop2", "edge-history", "edge-event"):
        name, color, width, dash = EDGE_STYLE[t]
        if not lines[t][0]:
            continue
        fig.add_trace(go.Scatter(x=lines[t][0], y=lines[t][1], mode="lines", name=name, hoverinfo="skip", meta=t,
                                 legendrank=LEGEND_RANK[t],
                                 line=dict(color=color, width=width, dash=dash), legendgroup=t))
        fig.add_trace(go.Scatter(x=mids[t][0], y=mids[t][1], mode="markers", hovertext=mids[t][2], meta=t + "-hover",
                                 hovertemplate="%{hovertext}<extra></extra>",
                                 marker=dict(size=9 if t == "edge-event" else 7, color=color, symbol="circle",
                                             opacity=0.9), showlegend=False, legendgroup=t))
    roles = ({payer: "node-self"} if payer == payee else {payer: "node-payer", payee: "node-payee"})
    neighbours = {n: set(g.predecessors(n)) | set(g.successors(n)) for n in g.nodes}  # customdata: 1 = hop 1, 2 = hop 2
    role_text = {"node-payer": "Payer of the selected transaction", "node-payee": "Payee of the selected transaction",
                 "node-self": "Payer and payee of the selected transaction (self-transfer)", "node-other": "Other account"}
    for tag in ("node-other", "node-payer", "node-payee", "node-self"):
        ns = [n for n in sorted(g.nodes) if roles.get(n, "node-other") == tag]
        if not ns:
            continue
        name, color, size = NODE_STYLE[tag]
        focus = tag != "node-other"
        hover = []
        for n in ns:
            outs = [d for _, _, d in g.out_edges(n, data=True)]
            ins = [d for _, _, d in g.in_edges(n, data=True)]
            hover.append(f"<b>{html.escape(n)}</b><br>{role_text[tag]}<br>"
                         f"Drawn here: sent {len(outs)} · received {len(ins)} transfer(s)")
        right = [pos[n][0] > (0.05 if payer != payee else 0.0) for n in ns]
        if focus:
            short = {"node-payer": "Payer", "node-payee": "Payee", "node-self": "Payer = payee"}[tag]
            for n in ns:
                ann.append(dict(x=pos[n][0], y=pos[n][1], xref="x", yref="y", showarrow=False, yshift=31 if tag == "node-payee" else -31,
                                text=f"<b>{short}</b> · {html.escape(n.split(':', 1)[1])}", name="label-" + tag,
                                font=dict(size=12.5, color="#10241f"), bgcolor="rgba(246,249,245,0.94)",
                                bordercolor=color, borderwidth=1.5, borderpad=3))
        fig.add_trace(go.Scatter(
            x=[pos[n][0] for n in ns], y=[pos[n][1] for n in ns], mode="markers" if focus else "markers+text",
            name=name, meta=tag, legendrank=LEGEND_RANK[tag],
            text=None if focus else [html.escape(n.split(":", 1)[1]) for n in ns],
            textposition=None if focus else ["middle right" if r else "middle left" for r in right],
            textfont=dict(size=11.5),
            hovertext=hover, hovertemplate="%{hovertext}<extra></extra>", cliponaxis=False,
            customdata=[1 if (neighbours[n] & {payer, payee}) or n in (payer, payee) else 2 for n in ns],
            marker=dict(size=size, color=color, line=dict(width=2.5 if focus else 1.5, color=OUTLINE))))
    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    padx, pady = 0.55 + 0.05 * span, 0.4 + 0.04 * span
    x0, x1, y0, y1 = min(xs) - padx, max(xs) + padx, min(ys) - pady, max(ys) + pady
    # role chips first: later annotations are drawn on top, so no arrowhead hides behind a chip
    ann = [x for x in ann if not x["showarrow"]] + [x for x in ann if x["showarrow"]]
    fig.update_layout(
        annotations=ann, showlegend=True, legend_traceorder="normal", hovermode="closest", height=520, dragmode="pan",
        legend=dict(orientation="h", y=-0.02, yanchor="top", x=0, font=dict(size=12), itemclick="toggle"),
        margin=dict(l=10, r=10, t=10, b=10), font=dict(size=12),
        hoverlabel=dict(bgcolor="#f6f9f5", bordercolor="#9bb3a9", font=dict(size=13, color="#10241f"), align="left"),
        xaxis=dict(visible=False, range=[x0, x1], fixedrange=False),
        yaxis=dict(visible=False, range=[y0, y1], scaleanchor="x", scaleratio=1, fixedrange=False),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        meta={"aspect": round((y1 - y0) / (x1 - x0), 4), "x_range": [x0, x1], "y_range": [y0, y1]})
    return fig
