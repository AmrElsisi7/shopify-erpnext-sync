"""Optional stock push: Shopify ``inventory_quantity`` -> ERPNext Stock Entries.

ERPNext does not keep a stock number that can simply be overwritten: stock is a
ledger of Stock Entries, and the ``Bin`` table is its running result.  So the
push works on the difference:

    delta = Shopify quantity - ERPNext Bin quantity

and posts a **Material Receipt** for a positive delta (``t_warehouse``) or a
**Material Issue** for a negative one (``s_warehouse``).  Nothing is posted when
the two agree.

The push is off unless ``--stock`` is passed, and even then the Stock Entries are
created as drafts unless ``--stock-submit`` is passed too, so a wrong warehouse
or a stale Shopify quantity cannot move stock on its own.  A draft moves nothing
until somebody submits it in ERPNext.

Receipts need a valuation rate, so the Shopify price of the variant is used as
``basic_rate``.  Issues do not need one.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass
from typing import Any, Dict, Optional

DEFAULT_WAREHOUSE = "Stores"
RECEIPT = "Material Receipt"
ISSUE = "Material Issue"

#: Below this, two floats are the same stock number.
EPSILON = 0.0001


@dataclass
class StockMove:
    """One item's difference between Shopify and ERPNext."""

    item_code: str
    shopify_qty: float
    erpnext_qty: float
    rate: Optional[float] = None

    @property
    def delta(self) -> float:
        return round(self.shopify_qty - self.erpnext_qty, 4)

    @property
    def direction(self) -> str:
        if self.delta > EPSILON:
            return RECEIPT
        if self.delta < -EPSILON:
            return ISSUE
        return ""

    @property
    def in_sync(self) -> bool:
        return self.direction == ""

    @property
    def quantity(self) -> float:
        return abs(self.delta)


def stock_delta(shopify_qty: Any, erpnext_qty: Any) -> float:
    """Shopify minus ERPNext, or 0.0 when either side is not a number."""
    try:
        return round(float(shopify_qty) - float(erpnext_qty), 4)
    except (TypeError, ValueError):
        return 0.0


def stock_entry_document(
    move: StockMove,
    warehouse: str = DEFAULT_WAREHOUSE,
    company: str = "",
    posting_date: Optional[_dt.date] = None,
    reference: str = "",
) -> Dict[str, Any]:
    """The Stock Entry that closes the gap for one item."""
    direction = move.direction
    if not direction:
        raise ValueError("item %s is already in sync" % move.item_code)
    if not warehouse:
        raise ValueError("a warehouse is required to post stock")

    line: Dict[str, Any] = {
        "item_code": move.item_code,
        "qty": move.quantity,
    }
    if direction == RECEIPT:
        line["t_warehouse"] = warehouse
        if move.rate is not None:
            line["basic_rate"] = move.rate
    else:
        line["s_warehouse"] = warehouse

    remarks = "Shopify inventory %s -> ERPNext %s (%s %s)%s" % (
        move.shopify_qty,
        move.erpnext_qty,
        direction,
        move.quantity,
        "; %s" % reference if reference else "",
    )
    document: Dict[str, Any] = {
        "doctype": "Stock Entry",
        "stock_entry_type": direction,
        "purpose": direction,
        "items": [line],
        "remarks": remarks[:1000],
    }
    if company:
        document["company"] = company
    date = posting_date or _dt.date.today()
    document["posting_date"] = date.isoformat()
    return document


def describe(move: StockMove) -> str:
    """One log line per item."""
    if move.in_sync:
        return "%s: %s in both systems, nothing to post" % (move.item_code, move.shopify_qty)
    return "%s: %s %s (Shopify %s, ERPNext %s)" % (
        move.item_code,
        move.direction,
        move.quantity,
        move.shopify_qty,
        move.erpnext_qty,
    )
