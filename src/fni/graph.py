"""Transaction network: accounts are nodes, each transfer is one directed edge.

We use ``networkx.MultiDiGraph`` so that:
* direction is preserved (``u -> v`` is the payer -> payee),
* repeated transfers between the same pair stay as separate parallel edges,
  each keyed by its ``tx_id`` (no silent aggregation).

``aggregate_pairs`` provides an explicit, opt-in aggregated view (one edge per
ordered pair *per currency*) for when a simple graph is needed.
"""

from __future__ import annotations

from collections import defaultdict, deque
from decimal import Decimal

import networkx as nx

from .ingest import Transaction


def build_graph(txs: list[Transaction]) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for t in txs:
        for node, bank, acct in ((t.source, t.from_bank, t.from_account),
                                 (t.target, t.to_bank, t.to_account)):
            if node not in g:
                g.add_node(node, bank=bank, account=acct)
        g.add_edge(
            t.source, t.target, key=t.tx_id,
            tx_id=t.tx_id, line_no=t.line_no,
            timestamp=t.timestamp.isoformat(sep=" ", timespec="minutes"),
            amount_paid=t.amount_paid, payment_currency=t.payment_currency,
            amount_received=t.amount_received, receiving_currency=t.receiving_currency,
            payment_format=t.payment_format, label=t.label,
        )
    # Number of label-1 transfers INCIDENT to each account. A self-transfer is
    # one transfer: it is counted once, not once as "out" and once as "in".
    nx.set_node_attributes(g, 0, "n_label_1_edges")
    for u, v, d in g.edges(data=True):
        if d["label"] == 1:
            g.nodes[u]["n_label_1_edges"] += 1
            if v != u:
                g.nodes[v]["n_label_1_edges"] += 1
    return g


def counterparties(g: nx.MultiDiGraph, n: str) -> set[str]:
    """Distinct accounts that sent to or received from ``n``, excluding ``n`` itself."""
    return (set(g.successors(n)) | set(g.predecessors(n))) - {n}


def neighborhood(g: nx.MultiDiGraph, center: str, hops: int = 1, max_nodes: int = 40,
                 direction: str = "both", max_edges: int | None = None) -> tuple[nx.MultiDiGraph, dict]:
    """Breadth-first ego network around ``center`` for PRESENTATION.

    ``g`` is never modified; a copy of the selected part is returned.

    ``direction``: "out" follows money forward, "in" backward, "both" either.

    Node budget (``max_nodes``): nodes closer to the center win; ties are broken
    by total degree, then by name.

    Edge budget (``max_edges``): a node budget does not bound edges (30 nodes
    can carry hundreds of parallel transfers), so transfers among the selected
    nodes are ranked by (hop of the nearer endpoint, hop of the farther
    endpoint, timestamp, tx_id) and the first ``max_edges`` are kept.
    Accounts left with no drawn transfer (other than the center) are dropped.

    Both selections are deterministic and never look at labels, so a view
    cannot be biased towards (or away from) label-1 transfers.
    """
    if center not in g:
        raise KeyError(f"Account {center!r} not found in graph")
    if direction not in ("in", "out", "both"):
        raise ValueError("direction must be 'in', 'out' or 'both'")

    def nbrs(n):
        out = set()
        if direction in ("out", "both"):
            out |= set(g.successors(n))
        if direction in ("in", "both"):
            out |= set(g.predecessors(n))
        out.discard(n)
        return out

    dist = {center: 0}
    frontier = deque([center])
    while frontier:
        n = frontier.popleft()
        if dist[n] >= hops:
            continue
        for m in nbrs(n):
            if m not in dist:
                dist[m] = dist[n] + 1
                frontier.append(m)

    reachable_edges = g.subgraph(dist).number_of_edges()
    candidates = sorted(dist, key=lambda n: (dist[n], -g.degree(n), n))
    selected = set(candidates[:max_nodes])
    edges = sorted(
        g.subgraph(selected).edges(keys=True, data=True),
        key=lambda e: (min(dist[e[0]], dist[e[1]]), max(dist[e[0]], dist[e[1]]),
                       e[3]["timestamp"], e[2]))
    edge_budget_hit = max_edges is not None and len(edges) > max_edges
    if edge_budget_hit:
        edges = edges[:max_edges]
        selected = {center} | {u for u, *_ in edges} | {v for _, v, *_ in edges}

    sub = nx.MultiDiGraph()
    sub.add_nodes_from((n, {**g.nodes[n], "hop": dist[n]}) for n in sorted(selected))
    sub.add_edges_from((u, v, k, dict(d)) for u, v, k, d in edges)
    info = {
        "center": center, "hops": hops, "direction": direction,
        "max_nodes": max_nodes, "max_edges": max_edges,
        "reachable_nodes": len(dist), "reachable_edges": reachable_edges,
        "shown_nodes": sub.number_of_nodes(), "shown_edges": sub.number_of_edges(),
        "omitted_nodes": len(dist) - sub.number_of_nodes(),
        "omitted_edges": reachable_edges - sub.number_of_edges(),
        "node_budget_hit": len(dist) > max_nodes,
        "edge_budget_hit": edge_budget_hit,
    }
    info["truncated"] = info["omitted_nodes"] > 0 or info["omitted_edges"] > 0
    return sub, info


def aggregate_pairs(g: nx.MultiDiGraph) -> nx.DiGraph:
    """Opt-in aggregated view: one edge per ordered (u, v); totals kept per currency."""
    agg = nx.DiGraph()
    agg.add_nodes_from(g.nodes(data=True))
    acc: dict[tuple[str, str], dict] = defaultdict(lambda: {"n_tx": 0, "paid_by_currency": defaultdict(Decimal)})
    for u, v, d in g.edges(data=True):
        a = acc[(u, v)]
        a["n_tx"] += 1
        a["paid_by_currency"][d["payment_currency"]] += d["amount_paid"]
    for (u, v), a in acc.items():
        agg.add_edge(u, v, n_tx=a["n_tx"], paid_by_currency=dict(a["paid_by_currency"]))
    return agg
