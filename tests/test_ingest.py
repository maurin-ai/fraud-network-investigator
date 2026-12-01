"""Mapping of accounts/transactions and handling of invalid records."""

from decimal import Decimal
from pathlib import Path

import pytest

from fni.ingest import account_key, load_transactions, sha256_of
from fni.schema import IBM_HEADER

HEADER = ",".join(IBM_HEADER)


def write(tmp_path: Path, *rows: str, header: str = HEADER) -> Path:
    p = tmp_path / "t.csv"
    p.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return p


def test_positional_mapping_keeps_sender_and_receiver_apart(tmp_path):
    # The header repeats "Account": sender must come from column 3, receiver from column 5.
    p = write(tmp_path, "2022/09/01 00:20,010,8000EBD30,020,8000F4580,"
                        "3697.34,US Dollar,3697.34,US Dollar,Reinvestment,0")
    tx = load_transactions(p).accepted[0]
    assert (tx.from_bank, tx.from_account) == ("010", "8000EBD30")
    assert (tx.to_bank, tx.to_account) == ("020", "8000F4580")
    assert tx.source == "010:8000EBD30" and tx.target == "020:8000F4580"


def test_bank_code_leading_zeros_preserved_and_part_of_identity(tmp_path):
    p = write(tmp_path,
              "2022/09/01 00:20,010,ABC,011,ABC,1.00,Euro,1.00,Euro,ACH,0")
    tx = load_transactions(p).accepted[0]
    assert tx.source == "010:ABC"
    assert tx.target == "011:ABC"
    assert tx.source != tx.target  # same account id at different banks = different accounts
    assert account_key("010", "ABC") == "010:ABC"


def test_amount_and_currency_kept_separately_and_exact(tmp_path):
    p = write(tmp_path,
              "2022/09/01 00:20,1,A,2,B,0.10,Euro,0.30,US Dollar,Wire,1")
    tx = load_transactions(p).accepted[0]
    assert tx.amount_received == Decimal("0.10") and tx.receiving_currency == "Euro"
    assert tx.amount_paid == Decimal("0.30") and tx.payment_currency == "US Dollar"
    assert tx.label == 1
    assert tx.timestamp.isoformat() == "2022-09-01T00:20:00"


@pytest.mark.parametrize("row,reason", [
    ("2022-09-01 00:20,1,A,2,B,1,Euro,1,Euro,ACH,0", "invalid_timestamp"),
    ("2022/13/01 00:20,1,A,2,B,1,Euro,1,Euro,ACH,0", "invalid_timestamp"),
    ("2022/09/01 00:20,1,A,2,B,1,Euro,-1,Euro,ACH,0", "negative_amount_paid"),
    ("2022/09/01 00:20,1,A,2,B,abc,Euro,1,Euro,ACH,0", "invalid_amount_received"),
    ("2022/09/01 00:20,1,A,2,B,NaN,Euro,1,Euro,ACH,0", "invalid_amount_received"),
    ("2022/09/01 00:20,1,A,2,B,inf,Euro,1,Euro,ACH,0", "invalid_amount_received"),
    ("2022/09/01 00:20,1,,2,B,1,Euro,1,Euro,ACH,0", "missing_from_account"),
    ("2022/09/01 00:20,1,A,,B,1,Euro,1,Euro,ACH,0", "missing_to_bank"),
    ("2022/09/01 00:20,1,A,2,B,1,,1,Euro,ACH,0", "missing_receiving_currency"),
    ("2022/09/01 00:20,1,A,2,B,1,Euro,1,Euro,ACH,yes", "invalid_label"),
    ("2022/09/01 00:20,1,A,2,B,1,Euro,1,Euro,ACH,2", "invalid_label"),
    ("2022/09/01 00:20,1,A,2,B,1,Euro", "wrong_column_count:7"),
])
def test_invalid_rows_rejected_with_reason(tmp_path, row, reason):
    good = "2022/09/01 00:20,1,A,2,B,1,Euro,1,Euro,ACH,0"
    p = write(tmp_path, good, row)
    r = load_transactions(p)
    assert len(r.accepted) == 1
    assert len(r.rejected) == 1
    rej = r.rejected[0]
    assert reason in rej.reasons
    assert rej.line_no == 3  # header=1, good row=2
    assert r.report()["rows_read"] == 2


def test_unknown_header_is_refused(tmp_path):
    p = write(tmp_path, "x", header="Timestamp,From,To,Amount")
    with pytest.raises(ValueError, match="Unrecognized header"):
        load_transactions(p)


def test_unlabeled_variant_accepted_with_none_label(tmp_path):
    p = write(tmp_path, "2022/09/01 00:20,1,A,2,B,1,Euro,1,Euro,ACH",
              header=",".join(IBM_HEADER[:-1]))
    r = load_transactions(p)
    assert r.labeled is False and r.accepted[0].label is None


def test_warnings_do_not_reject(tmp_path):
    p = write(tmp_path,
              "2022/09/01 00:20,1,A,1,A,5,US Dollar,5,US Dollar,Reinvestment,0",   # self transfer
              "2022/09/01 00:21,1,A,2,B,0,Martian Credit,0,Martian Credit,Telepathy,0")
    r = load_transactions(p)
    assert len(r.accepted) == 2 and not r.rejected
    w = r.report()["warnings"]
    assert w["self_transfer"] == 1
    assert w["zero_amount"] == 1
    assert w["unknown_currency:Martian Credit"] == 2
    assert w["unknown_payment_format:Telepathy"] == 1


def test_duplicates_kept_and_counted(tmp_path):
    row = "2022/09/01 00:20,1,A,2,B,10,Euro,10,Euro,ACH,0"
    r = load_transactions(write(tmp_path, row, row))
    assert len(r.accepted) == 2
    assert r.duplicate_rows == 1
    assert [t.tx_id for t in r.accepted] == ["L2", "L3"]


def test_source_file_is_not_modified(tmp_path):
    p = write(tmp_path, "2022/09/01 00:20,1,A,2,B,10,Euro,10,Euro,ACH,0", "bad,row")
    before = sha256_of(p), p.stat().st_mtime_ns
    r = load_transactions(p)
    assert (sha256_of(p), p.stat().st_mtime_ns) == before
    assert r.source_sha256 == before[0]


def test_limit_stops_early(tmp_path):
    row = "2022/09/01 00:20,1,A,2,B,10,Euro,10,Euro,ACH,0"
    r = load_transactions(write(tmp_path, row, row, row), limit=2)
    assert r.rows_read == 2 and r.truncated_at_limit
