"""Shopify tax lines -> ERPNext Sales Taxes and Charges rows.

Shopify reports tax per order in ``tax_lines``: a title (``VAT``), a rate as a
fraction (``0.14``) and an amount for the whole order.  ERPNext keeps tax in the
``taxes`` child table of the Sales Order, where every row needs an **Account
Head** that exists in the Chart of Accounts.

That account is the one thing this module cannot invent, so it comes from
configuration: ``ERPNEXT_TAX_ACCOUNT`` (one account for every tax title) and,
in the config file, ``erpnext_tax_accounts`` (a JSON object of
``{"VAT": "VAT - NC", "Shipping tax": "..."}``) for shops that report several
taxes.  A title with no account is skipped with a warning rather than posted to
a guessed account, because ERPNext rejects an unknown Account Head and a
wrong-but-existing one silently misstates the books.

Documented defaults, both tested:

* **No tax account configured** - tax lines are not mapped at all, and an order
  that carries tax gets a warning saying so.  The Sales Order then behaves
  exactly as in 0.1: whatever default tax the site applies, if any.
* **No tax reported by Shopify** (empty ``tax_lines``, or only zero amounts) -
  no tax rows are written, and the remarks record ``no tax reported by
  Shopify`` so the omission is visible on the document instead of silent.
* **Tax included in prices** (``taxes_included: true``) - no tax rows are
  written, because the item rates already contain the tax and an ``Actual`` row
  would count it twice.  A warning says so.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

#: How an ERPNext row is charged.  ``Actual`` takes the amount as given.
CHARGE_TYPE = "Actual"
#: Which side of the running total the row lands on.
CATEGORY = "Total"
ADD_DEDUCT = "Add"

#: Written into the remarks when Shopify reports no tax at all.
NO_TAX_REMARK = "no tax reported by Shopify"
#: Warning when tax lines exist but no ERPNext account is configured.
NO_ACCOUNT_WARNING = (
    "order %s has tax lines but no ERPNext tax account is configured, "
    "taxes skipped (set ERPNEXT_TAX_ACCOUNT or --tax-account)"
)
#: Warning when Shopify already included the tax in the prices.
INCLUDED_TAX_WARNING = (
    "order %s reports taxes included in prices, no tax rows written "
    "(the item rates already contain the tax)"
)
#: Warning when one tax title has no account of its own.
UNMAPPED_TAX_WARNING = "order %s: no ERPNext account for tax %r, row skipped"


def taxes_enabled(tax_account: str = "", tax_accounts: Optional[Mapping[str, str]] = None) -> bool:
    """Tax mapping only runs when somebody said where the money should go."""
    return bool(str(tax_account or "").strip() or (tax_accounts or {}))


def taxes_included(order: Dict[str, Any]) -> bool:
    value = order.get("taxes_included")
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def tax_lines(order: Dict[str, Any]) -> List[Dict[str, Any]]:
    lines = order.get("tax_lines") or order.get("taxLines") or []
    return [line for line in lines if isinstance(line, dict)]


def tax_amount(line: Dict[str, Any]) -> Optional[float]:
    """The amount of one tax line, in either the REST or the GraphQL shape."""
    for key in ("price", "amount"):
        value = line.get(key)
        if value not in (None, ""):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
    price_set = line.get("price_set") or line.get("priceSet") or {}
    money = price_set.get("shop_money") or price_set.get("shopMoney") or {}
    amount = money.get("amount")
    if amount in (None, ""):
        return None
    try:
        return float(amount)
    except (TypeError, ValueError):
        return None


def tax_percent(line: Dict[str, Any]) -> Optional[float]:
    """Shopify gives the rate as a fraction; ERPNext wants a percentage."""
    try:
        rate = float(line.get("rate"))
    except (TypeError, ValueError):
        return None
    return round(rate * 100.0, 4)


def account_for(
    title: str,
    tax_account: str = "",
    tax_accounts: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    """The Account Head for one tax title: an exact title match wins."""
    mapping_by_title = {str(k).strip().lower(): str(v).strip() for k, v in (tax_accounts or {}).items()}
    found = mapping_by_title.get(str(title or "").strip().lower())
    if found:
        return found
    default = str(tax_account or "").strip()
    return default or None


def map_tax_lines(
    order: Dict[str, Any],
    tax_account: str = "",
    tax_accounts: Optional[Mapping[str, str]] = None,
    net_total: float = 0.0,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Build the ``taxes`` rows for a Sales Order. Returns ``(rows, warnings)``."""
    rows: List[Dict[str, Any]] = []
    warnings: List[str] = []
    key = str(order.get("name") or order.get("id") or "?")
    lines = tax_lines(order)

    if not taxes_enabled(tax_account, tax_accounts):
        if any((tax_amount(line) or 0) > 0 for line in lines):
            warnings.append(NO_ACCOUNT_WARNING % key)
        return rows, warnings

    if taxes_included(order):
        if lines:
            warnings.append(INCLUDED_TAX_WARNING % key)
        return rows, warnings

    running = float(net_total or 0.0)
    for line in lines:
        amount = tax_amount(line)
        if amount is None or amount <= 0:
            continue
        title = str(line.get("title") or line.get("name") or "Tax").strip()
        account = account_for(title, tax_account=tax_account, tax_accounts=tax_accounts)
        if not account:
            warnings.append(UNMAPPED_TAX_WARNING % (key, title))
            continue
        percent = tax_percent(line)
        running += amount
        row: Dict[str, Any] = {
            "charge_type": CHARGE_TYPE,
            "account_head": account,
            "description": "%s (%s%%)" % (title, _trim(percent)) if percent is not None else title,
            "tax_amount": round(amount, 2),
            "total": round(running, 2),
            "category": CATEGORY,
            "add_deduct_tax": ADD_DEDUCT,
        }
        if percent is not None:
            row["rate"] = percent
        rows.append(row)

    return rows, warnings


def _trim(value: Optional[float]) -> str:
    if value is None:
        return "0"
    text = ("%.4f" % value).rstrip("0").rstrip(".")
    return text or "0"


def remark_for(order: Dict[str, Any], tax_account: str = "", tax_accounts: Optional[Mapping[str, str]] = None) -> str:
    """The remark to add when tax mapping is on but Shopify reported no tax."""
    if not taxes_enabled(tax_account, tax_accounts):
        return ""
    if taxes_included(order):
        return ""
    if any((tax_amount(line) or 0) > 0 for line in tax_lines(order)):
        return ""
    return NO_TAX_REMARK


def summary(order: Dict[str, Any]) -> str:
    """``"VAT 10.50"``-style text for logs and remarks; empty when there is no tax."""
    parts: List[str] = []
    for line in tax_lines(order):
        amount = tax_amount(line)
        if amount is None or amount <= 0:
            continue
        parts.append("%s %s" % (str(line.get("title") or "Tax").strip(), amount))
    return ", ".join(parts)
