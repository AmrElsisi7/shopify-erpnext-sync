"""Field mapping between the Shopify Admin API and ERPNext documents.

Everything here is a pure function: Shopify JSON in, ERPNext document body
out.  No network, no files, which is why the mapping can be tested offline
against recorded fixtures.  The tables below are the same tables documented in
README.md and docs/field-mapping.md.
"""

from __future__ import annotations

import datetime as _dt
import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import taxes

DEFAULT_UOM = "Nos"
DEFAULT_ITEM_GROUP = "Products"
DEFAULT_DELIVERY_DAYS = 7

#: (Shopify field, ERPNext field, note) - products -> Item
PRODUCT_FIELD_MAP: Tuple[Tuple[str, str, str], ...] = (
    ("title", "item_name", "Product title, cut to 140 characters"),
    ("variants[0].sku", "item_code", "Upsert key. Falls back to a slug of the title"),
    ("variants[0].price", "standard_rate", "Selling rate"),
    ("variants[0].barcode", "barcode", "Only when the variant has one"),
    ("product_type", "item_group", "Only with ERPNEXT_USE_PRODUCT_TYPE=1"),
    ("vendor", "brand", "Only with ERPNEXT_SET_BRAND=1 (Brand must exist in ERPNext)"),
    ("body_html", "description", "HTML kept as-is"),
    ("status", "disabled", "active -> 0, anything else -> 1"),
    ("variants[0].weight", "weight_per_unit", "Converted to Kg, only when > 0"),
    ("variants[0].weight_unit", "weight_uom", "Always Kg (see weight conversion)"),
    ("inventory_quantity", "-", "Only with --stock, as a Stock Entry (see shopify_erpnext_sync/stock.py)"),
    ("variants[]", "Item (variant) + template", "One Item per variant with variant_of, unless --flat-items"),
    ("options[]", "attributes[]", "Product options become Item Variant Attributes"),
)

#: (Shopify field, ERPNext field, note) - orders -> Sales Order
ORDER_FIELD_MAP: Tuple[Tuple[str, str, str], ...] = (
    ("name", "po_no", "Upsert key: the Shopify order name, e.g. #1001"),
    ("email / customer.name", "customer", "Customer, created on demand"),
    ("created_at", "transaction_date", "Order date"),
    ("created_at + 7 days", "delivery_date", "Default; change DEFAULT_DELIVERY_DAYS"),
    ("currency", "currency", "Order currency"),
    ("line_items[].sku", "items[].item_code", "Line matched to an Item by SKU"),
    ("line_items[].quantity", "items[].qty", "Quantity"),
    ("line_items[].price", "items[].rate", "Unit rate"),
    ("line_items[].quantity * price", "items[].amount", "Line amount"),
    ("line_items[].title", "items[].description", "Line description"),
    ("shipping_lines[].price", "items[] (shipping line)", "Only with ERPNEXT_SHIPPING_ITEM set"),
    ("line_items[].variant_id", "items[].item_code", "Fallback when the line has no SKU"),
    ("tax_lines[]", "taxes[]", "Sales Taxes and Charges rows; needs an Account Head"),
    ("total_price, total_discounts, note", "remarks", "Kept as text; not posted as accounting entries"),
)

#: Shopify weight unit -> factor to kilograms
WEIGHT_TO_KG = {"kg": 1.0, "g": 0.001, "lb": 0.45359237, "oz": 0.028349523125}

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


# -- small helpers ------------------------------------------------------
def slugify(text: str, fallback: str = "item") -> str:
    normalized = unicodedata.normalize("NFKD", str(text or ""))
    normalized = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = _SLUG_RE.sub("-", normalized).strip("-")
    return slug or fallback


def strip_html(value: str) -> str:
    text = _TAG_RE.sub(" ", str(value or ""))
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return _SPACE_RE.sub(" ", text).strip()


def to_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_date(value: Any) -> Optional[_dt.date]:
    """Parse a Shopify timestamp (``2026-12-01T09:12:44-05:00``) to a date."""
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        try:
            return _dt.date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
        except ValueError:
            return None
    return None


def weight_in_kg(value: Any, unit: Any) -> Optional[float]:
    weight = to_float(value)
    if weight is None or weight <= 0:
        return None
    factor = WEIGHT_TO_KG.get(str(unit or "kg").strip().lower())
    if factor is None:
        return None
    return round(weight * factor, 4)


# -- keys ---------------------------------------------------------------
def variant_sku(variant: Dict[str, Any]) -> str:
    return str((variant or {}).get("sku") or "").strip()


def product_sku(product: Dict[str, Any]) -> str:
    """The SKU used as the upsert key: first variant that has one.

    Falls back to ``<title-slug>-<product id>`` so a product without a SKU in
    Shopify can still be tracked instead of being dropped.
    """
    variants = product.get("variants") or []
    for variant in variants:
        sku = variant_sku(variant)
        if sku:
            return sku
    product_id = product.get("id")
    if product_id:
        return "%s-%s" % (slugify(product.get("title") or "item"), product_id)
    return ""


def order_key(order: Dict[str, Any]) -> str:
    """The upsert key for a Sales Order: the Shopify order name."""
    name = str(order.get("name") or "").strip()
    if name:
        return name
    order_id = order.get("id")
    return "#%s" % order_id if order_id else ""


def customer_email(order: Dict[str, Any]) -> str:
    email = str(order.get("email") or "").strip()
    if email:
        return email
    customer = order.get("customer")
    if isinstance(customer, dict):
        return str(customer.get("email") or "").strip()
    return ""


def customer_name(order: Dict[str, Any]) -> str:
    customer = order.get("customer")
    if isinstance(customer, dict):
        parts = [customer.get("first_name"), customer.get("last_name")]
        full = " ".join(str(p).strip() for p in parts if p).strip()
        if full:
            return full
        if customer.get("email"):
            return str(customer["email"]).strip()
    elif isinstance(customer, str) and customer.strip():
        return customer.strip()
    return customer_email(order)


def customer_reference(order: Dict[str, Any]) -> str:
    """What to use as the ERPNext Customer for this order."""
    return customer_name(order) or customer_email(order) or "Shopify customer"


# -- products -> Item ---------------------------------------------------
def map_product_to_item(
    product: Dict[str, Any],
    item_group: str = DEFAULT_ITEM_GROUP,
    uom: str = DEFAULT_UOM,
    set_brand: bool = False,
    use_product_type: bool = False,
) -> Dict[str, Any]:
    sku = product_sku(product)
    variants = product.get("variants") or []
    first = variants[0] if variants else {}

    group = item_group
    if use_product_type:
        group = str(product.get("product_type") or "").strip() or item_group

    item: Dict[str, Any] = {
        "doctype": "Item",
        "item_code": sku,
        "item_name": (str(product.get("title") or sku).strip() or sku)[:140],
        "item_group": group,
        "stock_uom": uom,
        "is_stock_item": 1,
        "disabled": 0 if str(product.get("status") or "active").lower() == "active" else 1,
    }

    rate = to_float(first.get("price"))
    if rate is not None:
        item["standard_rate"] = rate

    barcode = str(first.get("barcode") or "").strip()
    if barcode:
        item["barcode"] = barcode

    description = str(product.get("body_html") or "").strip()
    if description:
        item["description"] = description

    weight = weight_in_kg(first.get("weight"), first.get("weight_unit"))
    if weight is not None:
        item["weight_per_unit"] = weight
        item["weight_uom"] = "Kg"

    if set_brand:
        vendor = str(product.get("vendor") or "").strip()
        if vendor:
            item["brand"] = vendor

    return item


# -- orders -> Sales Order ----------------------------------------------
def order_line_items(
    order: Dict[str, Any],
    shipping_item: str = "",
    item_code_by_variant_id: Optional[Mapping[str, str]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Build ``items[]`` for a Sales Order. Returns ``(items, warnings)``.

    A line is matched to an Item by SKU.  When the line has no SKU, the variant
    id is looked up in ``item_code_by_variant_id`` (the state file knows it from
    the product sync), which is how a shop whose variants have no SKUs still
    gets order lines.
    """
    items: List[Dict[str, Any]] = []
    warnings: List[str] = []
    key = order_key(order)
    by_variant = item_code_by_variant_id or {}

    for line in order.get("line_items") or []:
        sku = str(line.get("sku") or "").strip()
        quantity = to_float(line.get("quantity")) or 0.0
        price = to_float(line.get("price")) or 0.0
        if not sku:
            variant_id = line.get("variant_id") or line.get("variantId")
            if variant_id not in (None, ""):
                sku = str(by_variant.get(str(variant_id)) or "").strip()
        if not sku:
            warnings.append("order %s: line %r has no SKU, skipped" % (key, line.get("title") or line.get("id")))
            continue
        if quantity <= 0:
            warnings.append("order %s: line %s has quantity 0, skipped" % (key, sku))
            continue
        items.append(
            {
                "item_code": sku,
                "item_name": str(line.get("title") or sku)[:140],
                "description": str(line.get("name") or line.get("title") or sku)[:140],
                "qty": quantity,
                "rate": price,
                "amount": round(quantity * price, 2),
            }
        )

    if shipping_item:
        for shipping in order.get("shipping_lines") or []:
            amount = to_float(shipping.get("price")) or 0.0
            if amount <= 0:
                continue
            title = str(shipping.get("title") or "Shipping")[:140]
            items.append(
                {
                    "item_code": shipping_item,
                    "item_name": "Shipping",
                    "description": title,
                    "qty": 1,
                    "rate": amount,
                    "amount": amount,
                }
            )

    return items, warnings


def order_remarks(order: Dict[str, Any]) -> str:
    parts = ["Shopify order %s" % (order_key(order) or "?")]
    total = to_float(order.get("total_price"))
    if total is not None:
        parts.append("total %s %s" % (order.get("currency") or "", total))
    discounts = to_float(order.get("total_discounts"))
    if discounts:
        parts.append("discounts %s" % discounts)
    shipping = to_float(order.get("total_shipping_price_set", {}).get("shop_money", {}).get("amount")) \
        if isinstance(order.get("total_shipping_price_set"), dict) else None
    if shipping:
        parts.append("shipping %s" % shipping)
    note = str(order.get("note") or "").strip()
    if note:
        parts.append("note: %s" % note)
    return "; ".join(parts)[:1000]


def items_net_total(items: Sequence[Dict[str, Any]]) -> float:
    """The sum of the posted line amounts: the base ERPNext taxes are added to."""
    return round(sum(to_float(item.get("amount")) or 0.0 for item in items), 2)


def map_order_to_sales_order(
    order: Dict[str, Any],
    customer: str,
    company: str = "",
    shipping_item: str = "",
    delivery_days: int = DEFAULT_DELIVERY_DAYS,
    today: Optional[_dt.date] = None,
    item_code_by_variant_id: Optional[Mapping[str, str]] = None,
    tax_account: str = "",
    tax_accounts: Optional[Mapping[str, str]] = None,
) -> Tuple[Dict[str, Any], List[str]]:
    """Build a Sales Order body. Returns ``(document, warnings)``."""
    items, warnings = order_line_items(
        order,
        shipping_item=shipping_item,
        item_code_by_variant_id=item_code_by_variant_id,
    )
    order_date = to_date(order.get("created_at")) or (today or _dt.date.today())
    delivery_date = order_date + _dt.timedelta(days=max(0, int(delivery_days)))

    document: Dict[str, Any] = {
        "doctype": "Sales Order",
        "customer": customer,
        "po_no": order_key(order),
        "transaction_date": order_date.isoformat(),
        "delivery_date": delivery_date.isoformat(),
        "items": items,
    }
    if company:
        document["company"] = company
    currency = str(order.get("currency") or "").strip()
    if currency:
        document["currency"] = currency

    tax_rows, tax_warnings = taxes.map_tax_lines(
        order,
        tax_account=tax_account,
        tax_accounts=tax_accounts,
        net_total=items_net_total(items),
    )
    warnings.extend(tax_warnings)
    if tax_rows:
        document["taxes"] = tax_rows

    remarks = order_remarks(order)
    tax_text = taxes.summary(order)
    if tax_text:
        remarks = ("%s; tax %s" % (remarks, tax_text))[:1000] if remarks else "tax %s" % tax_text
    no_tax = taxes.remark_for(order, tax_account=tax_account, tax_accounts=tax_accounts)
    if no_tax:
        remarks = ("%s; %s" % (remarks, no_tax))[:1000] if remarks else no_tax
    if remarks:
        document["remarks"] = remarks

    if not items:
        warnings.append("order %s: no usable line items" % (order_key(order) or "?"))
    return document, warnings
