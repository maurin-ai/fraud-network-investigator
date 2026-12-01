"""Direction and multiplicity of transfers in the network; analysis by currency."""

from decimal import Decimal

import pytest

from fni.analysis import summarize
from fni.graph import aggregate_pairs, build_graph, neighborhood
from fni.ingest import load_transactions
from fni.schema import IBM_HEADER


@pytest.fixture
def result(tmp_path):
    rows = [
        "2022/09/01 00:00,1,A,2,B,100.00,US Dollar,100.00,US Dollar,ACH,0",   # A->B
        "2022/09/02 00:00,1,A,2,B,100.00,US Dollar,100.00,US Dollar,ACH,0",   # A->B again (same)
        "2022/09/03 00:00,1,A,2,B,50.00,Euro,50.00,Euro,Wire,1",              # A->B in euros
        "2022/09/04 00:00,2,B,1,A,10.00,US Dollar,10.00,US Dollar,ACH,0",     # B->A (reverse)
        "2022/09/05 00:00,2,B,3,C,9.00,Euro,10.00,US Dollar,Wire,0",          # cross-currency
        "2022/09/06 00:00,3,C,4,D,1.00,US Dollar,1.00,US Dollar,ACH,0",
    ]
    p = tmp_path / "g.csv"
    p.write_text(",".join(IBM_HEADER) + "\n" + "\n".join(rows) + "\n")
    return load_transactions(p)


def test_direction_preserved(result):
    g = build_graph(result.accepted)
    assert g.number_of_edges("1:A", "2:B") == 3
    assert g.number_of_edges("2:B", "1:A") == 1
    assert g.has_edge("3:C", "4:D") and not g.has_edge("4:D", "3:C")


def test_multiplicity_preserved_one_edge_per_transaction(result):
    g = build_graph(result.accepted)
    assert g.number_of_edges() == len(result.accepted) == 6
    keys = set(g["1:A"]["2:B"].keys())
    assert keys == {"L2", "L3", "L4"}  # keyed by source line
    assert g["1:A"]["2:B"]["L4"]["payment_currency"] == "Euro"
    assert g["1:A"]["2:B"]["L4"]["label"] == 1


def test_aggregation_is_explicit_and_per_currency(result):
    agg = aggregate_pairs(build_graph(result.accepted))
    e = agg["1:A"]["2:B"]
    assert e["n_tx"] == 3
    assert e["paid_by_currency"] == {"US Dollar": Decimal("200.00"), "Euro": Decimal("50.00")}


def test_neighborhood_hops_direction_and_budget(result):
    g = build_graph(result.accepted)
    sub, info = neighborhood(g, "2:B", hops=1)
    assert set(sub.nodes) == {"1:A", "2:B", "3:C"}
    assert sub.number_of_edges() == 5  # parallel edges kept inside the view
    sub, _ = neighborhood(g, "2:B", hops=1, direction="out")
    assert set(sub.nodes) == {"1:A", "2:B", "3:C"}  # B->A and B->C
    sub, _ = neighborhood(g, "3:C", hops=1, direction="out")
    assert set(sub.nodes) == {"3:C", "4:D"}
    sub, info = neighborhood(g, "1:A", hops=3, max_nodes=2)
    assert sub.number_of_nodes() == 2 and info["truncated"] and "1:A" in sub
    with pytest.raises(KeyError):
        neighborhood(g, "9:Z")


def test_summary_never_sums_across_currencies(result):
    s = summarize(result)
    paid = s["amount_paid_by_payment_currency"]
    assert paid["US Dollar"]["total"] == "221.00"
    assert paid["Euro"]["total"] == "50.00"
    recv = s["amount_received_by_receiving_currency"]
    assert recv["Euro"]["total"] == "59.00"  # 50 + 9 received in euros
    assert s["cross_currency_transfers"] == 1
    assert s["n_accounts"] == 4 and s["n_transactions"] == 6
    assert s["label_distribution"]["counts"] == {"0": 5, "1": 1}
    top = s["top_accounts_by_transaction_count"][0]
    assert top["account"] == "2:B" and top["total_tx"] == 5
