"""Explicit schema for IBM AML-Data transaction files (`*_Trans.csv`).

The real header (confirmed against the Kaggle Croissant metadata for
"IBM Transactions for Anti Money Laundering (AML)") is:

    Timestamp,From Bank,Account,To Bank,Account,Amount Received,
    Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering

Note that the column name ``Account`` appears TWICE. Tools that key columns by
name (e.g. ``pandas.read_csv`` -> ``Account``/``Account.1``, ``csv.DictReader``
-> the second silently overwrites the first) can mix up sender and receiver.
We therefore map columns by POSITION and verify the header text explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass

# Canonical field name -> (position in the source row, header text expected there)
IBM_COLUMNS: tuple[tuple[str, str], ...] = (
    ("timestamp", "Timestamp"),
    ("from_bank", "From Bank"),
    ("from_account", "Account"),
    ("to_bank", "To Bank"),
    ("to_account", "Account"),
    ("amount_received", "Amount Received"),
    ("receiving_currency", "Receiving Currency"),
    ("amount_paid", "Amount Paid"),
    ("payment_currency", "Payment Currency"),
    ("payment_format", "Payment Format"),
    ("is_laundering", "Is Laundering"),
)

IBM_HEADER: tuple[str, ...] = tuple(h for _, h in IBM_COLUMNS)
IBM_HEADER_UNLABELED: tuple[str, ...] = IBM_HEADER[:-1]

# Timestamp format used by the IBM files, e.g. "2022/09/01 00:20".
TIMESTAMP_FORMAT = "%Y/%m/%d %H:%M"

# Currency names that appear in the IBM AML files (documented in community
# analyses of the dataset; NOT ISO codes). Unknown values are accepted with a
# warning rather than rejected, because the list could not be verified against
# the full files in this delivery (download requires a Kaggle login).
KNOWN_IBM_CURRENCIES = frozenset(
    {
        "US Dollar", "Euro", "Yuan", "Yen", "UK Pound", "Rupee", "Ruble",
        "Swiss Franc", "Australian Dollar", "Canadian Dollar", "Mexican Peso",
        "Brazil Real", "Saudi Riyal", "Shekel", "Bitcoin",
    }
)

KNOWN_IBM_PAYMENT_FORMATS = frozenset(
    {"ACH", "Bitcoin", "Cash", "Cheque", "Credit Card", "Reinvestment", "Wire"}
)


@dataclass(frozen=True)
class SchemaMatch:
    labeled: bool
    n_columns: int


def match_header(header: list[str]) -> SchemaMatch:
    """Validate a header row against the IBM schema.

    Accepts the labeled (11 columns) and unlabeled (10 columns, no
    ``Is Laundering``) variants. Raises ``ValueError`` with a precise message
    otherwise, because silently guessing a mapping is how direction bugs happen.
    """
    cleaned = tuple(h.strip().lstrip("﻿") for h in header)
    if cleaned == IBM_HEADER:
        return SchemaMatch(labeled=True, n_columns=len(IBM_HEADER))
    if cleaned == IBM_HEADER_UNLABELED:
        return SchemaMatch(labeled=False, n_columns=len(IBM_HEADER_UNLABELED))
    raise ValueError(
        "Unrecognized header. Expected the IBM AML-Data transaction header:\n"
        f"  {','.join(IBM_HEADER)}\n"
        f"Got:\n  {','.join(cleaned)}"
    )
