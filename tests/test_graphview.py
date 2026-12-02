"""The explorer's case graph (fni.explorer.graphview.figure): every transfer stays visible and traceable.

Synthetic contexts with the same shape as api.case()["context"]: the selected transaction first, then earlier
transfers (hop 1 and hop 2), including a repeated pair and a self-transfer.
"""

import json
import math
import re

from fni.explorer.graphview import figure


def _e(line, src, dst, minute, role="history", hop=1, **extra):
    return dict(source_line=line, minute=minute, ts=f"2022-09-0{1 + minute // 1440} 0{minute % 10}:00", src=src,
                dst=dst, amount_paid=f"{line}.00", pay_ccy="Euro", amount_received=f"{line}.00", recv_ccy="Euro",
                fmt="ACH", partition="demo", role=role, hop=hop, **extra)


def _ctx(**extra):
    edges = [_e(90, "1:A", "1:B", 500, "event", 0, **extra),
             _e(11, "1:E", "1:A", 10, **extra),               # paid the payer
             _e(12, "1:A", "1:F", 20, **extra),               # paid by the payer
             _e(13, "1:B", "1:C", 30, **extra),               # repeated transfer, same direction
             _e(14, "1:B", "1:C", 40, **extra),
             _e(15, "1:C", "1:B", 45, **extra),               # and one back
             _e(16, "1:C", "1:C", 50, **extra),               # self-transfer
             _e(17, "1:D", "1:C", 60, hop=2, **extra)]        # hop 2
    return {"nodes": ["1:A", "1:B", "1:C", "1:D", "1:E", "1:F"], "edges": edges}


def _fig(ctx):
    return json.loads(figure(ctx).to_json())


def _nodes(f):
    pos = {}
    for t in f["data"]:
        if str(t.get("meta", "")).startswith("node-"):
            for x, y, h in zip(t["x"], t["y"], t["hovertext"]):
                pos[re.match(r"<b>([^<]+)</b>", h).group(1)] = (x, y)
    return pos


def _hover_points(f):
    out = {}
    for t in f["data"]:
        if str(t.get("meta", "")).endswith("-hover"):
            for x, y, h in zip(t["x"], t["y"], t["hovertext"]):
                line = int(re.match(r"<b>Line (\d+)</b>", h).group(1))
                assert line not in out, f"line {line} has two hover points"
                out[line] = (t["meta"][:-len("-hover")], (x, y), h)
    return out


def _arrows(f):
    return [a for a in f["layout"]["annotations"] if a.get("showarrow")]


def test_every_transfer_is_drawn_once_with_its_details():
    ctx = _ctx()
    f = _fig(ctx)
    pts = _hover_points(f)
    assert sorted(pts) == sorted(e["source_line"] for e in ctx["edges"])
    for e in ctx["edges"]:
        tag, _, h = pts[e["source_line"]]
        assert f"{e['src']} → {e['dst']}" in h and f"{e['amount_paid']} Euro" in h and e["ts"] in h
    assert pts[90][0] == "edge-event" and pts[17][0] == "edge-hop2" and pts[13][0] == "edge-history"
    assert "self-transfer" in pts[16][2]
    assert len(_arrows(f)) == len(ctx["edges"])


def test_arrows_point_at_the_payee_of_each_transfer():
    ctx = _ctx()
    f = _fig(ctx)
    pos = _nodes(f)
    arrows = _arrows(f)
    straight = [e for e in ctx["edges"] if e["src"] != e["dst"]]
    for a in arrows:
        assert a["axref"] == "pixel" and a["ayref"] == "pixel" and a["standoff"] > 0
    # each non-loop arrow's head sits on its payee and its tail lies on the payer's side
    heads = {}
    for a in arrows:
        heads.setdefault((round(a["x"], 6), round(a["y"], 6)), []).append(a)
    for e in straight:
        hx, hy = pos[e["dst"]]
        cands = heads.get((round(hx, 6), round(hy, 6)), [])
        sx, sy = pos[e["src"]]
        towards_src = [a for a in cands if (-a["ax"]) * (hx - sx) + a["ay"] * (hy - sy) > 0]  # pixel y points down
        assert towards_src, f"no arrow into {e['dst']} from the side of {e['src']}"


def test_repeated_transfers_get_distinct_curves():
    pts = _hover_points(_fig(_ctx()))
    mids = {pts[n][1] for n in (13, 14, 15)}
    assert len(mids) == 3


def test_payer_left_payee_right_and_focus_chips():
    f = _fig(_ctx())
    pos = _nodes(f)
    assert pos["1:A"][0] < pos["1:B"][0] and pos["1:A"][1] == pos["1:B"][1]
    metas = {t.get("meta") for t in f["data"]}
    assert {"node-payer", "node-payee", "node-other"} <= metas
    chips = [a for a in f["layout"]["annotations"] if not a.get("showarrow")]
    assert [c["name"] for c in chips] == ["label-node-payer", "label-node-payee"]
    # chips come first, so no arrowhead is drawn under a chip
    names = [a["name"] for a in f["layout"]["annotations"]]
    assert names[:2] == ["label-node-payer", "label-node-payee"]


def test_no_account_sits_on_the_selected_transaction():
    f = _fig(_ctx())
    pos = _nodes(f)
    (ax, ay), (bx, by) = pos["1:A"], pos["1:B"]
    for n, (x, y) in pos.items():
        if n in ("1:A", "1:B"):
            continue
        assert not (ax <= x <= bx and abs(y - ay) < 0.4), n


def test_self_transfer_selected_transaction_is_one_node():
    ctx = {"nodes": ["1:A", "1:C"], "edges": [_e(90, "1:A", "1:A", 500, "event", 0), _e(11, "1:C", "1:A", 10)]}
    f = _fig(ctx)
    metas = [t.get("meta") for t in f["data"]]
    assert "node-self" in metas and "node-payer" not in metas and "node-payee" not in metas
    assert sorted(_hover_points(f)) == [11, 90]
    assert len(_arrows(f)) == 2


def test_figure_is_deterministic_and_ignores_labels():
    base = json.dumps(_fig(_ctx()), sort_keys=True)
    assert json.dumps(_fig(_ctx()), sort_keys=True) == base
    labelled = _ctx(label=1, is_laundering=1, pattern="FAN-IN")
    assert json.dumps(_fig(labelled), sort_keys=True) == base
    text = json.dumps(_fig(labelled))
    assert "FAN-IN" not in text and "laundering" not in text.lower()


def test_layout_meta_supports_the_page_sizing():
    f = _fig(_ctx())
    meta = f["layout"]["meta"]
    assert meta["aspect"] > 0 and len(meta["x_range"]) == 2 and len(meta["y_range"]) == 2
    assert f["layout"]["yaxis"]["scaleanchor"] == "x"
    x0, x1 = f["layout"]["xaxis"]["range"]
    for x, y in _nodes(f).values():
        assert x0 < x < x1 and not math.isnan(y)
