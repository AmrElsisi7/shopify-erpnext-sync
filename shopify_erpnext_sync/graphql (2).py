"""Shopify Admin **GraphQL** client: the same records as the REST client.

Shopify keeps the REST Admin API for compatibility but all new fields land in
GraphQL, so ``--api graphql`` reads products and orders through
``/admin/api/<version>/graphql.json`` and turns every node back into the REST
shape the mapping already understands.  That way there is exactly one mapping,
one set of fixtures for the documents, and the two API paths cannot drift.

What the translation covers:

* ids: ``gid://shopify/Product/8001`` becomes ``8001``, so the state file and the
  upsert keys stay the same across both APIs;
* money: ``{shopMoney: {amount: "249.00"}}`` becomes the string ``"249.00"``;
* options: ``selectedOptions`` on a variant become ``selected_options``, which is
  what the variant mapping reads;
* taxes: ``taxLines {title rate priceSet}`` becomes ``tax_lines {title rate price}``;
* weights: ``weight`` + ``weightUnit`` (GRAMS, KILOGRAMS, OUNCES, POUNDS) become
  ``weight`` + ``weight_unit`` (g, kg, oz, lb).

Paging is cursor based on ``pageInfo.hasNextPage`` / ``endCursor``, which is the
GraphQL equivalent of the REST ``Link: rel="next"`` header.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterator, List, Optional

from .http import HttpError, JsonHttp

log = logging.getLogger(__name__)

PAGE_SIZE = 50

PRODUCTS_QUERY = """
query Products($first: Int!, $after: String) {
  products(first: $first, after: $after) {
    pageInfo { hasNextPage endCursor }
    edges {
      node {
        id
        title
        handle
        productType
        vendor
        status
        descriptionHtml
        tags
        updatedAt
        options { name values }
        variants(first: 100) {
          edges {
            node {
              id
              sku
              title
              price
              barcode
              inventoryQuantity
              weight
              weightUnit
              selectedOptions { name value }
            }
          }
        }
      }
    }
  }
}
"""

ORDERS_QUERY = """
query Orders($first: Int!, $after: String, $query: String) {
  orders(first: $first, after: $after, query: $query) {
    pageInfo { hasNextPage endCursor }
    edges {
      node {
        id
        name
        orderNumber
        email
        createdAt
        currencyCode
        note
        taxesIncluded
        displayFinancialStatus
        totalPriceSet { shopMoney { amount currencyCode } }
        subtotalPriceSet { shopMoney { amount } }
        totalDiscountsSet { shopMoney { amount } }
        totalTaxSet { shopMoney { amount } }
        customer { id firstName lastName email }
        taxLines { title rate priceSet { shopMoney { amount } } }
        lineItems(first: 100) {
          edges {
            node {
              id
              title
              name
              sku
              quantity
              variant { id }
              originalUnitPriceSet { shopMoney { amount } }
              taxLines { title rate priceSet { shopMoney { amount } } }
            }
          }
        }
        shippingLines(first: 10) {
          edges {
            node {
              title
              originalPriceSet { shopMoney { amount } }
            }
          }
        }
      }
    }
  }
}
"""

#: ``--status`` values the REST client accepts, translated to a GraphQL filter.
STATUS_FILTERS = {
    "any": None,
    "open": "status:open",
    "closed": "status:closed",
    "cancelled": "status:cancelled",
    "canceled": "status:cancelled",
}

#: Shopify's GraphQL weight units -> the REST unit the mapping converts from.
WEIGHT_UNITS = {
    "GRAMS": "g",
    "KILOGRAMS": "kg",
    "OUNCES": "oz",
    "POUNDS": "lb",
}


def gid_to_int(value: Any) -> Any:
    """``gid://shopify/Product/8001`` -> ``8001``; anything else unchanged."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.startswith("gid://"):
        return int(text.rsplit("/", 1)[-1]) if text.rsplit("/", 1)[-1].isdigit() else text
    return int(text) if text.isdigit() else text


def money(amount_set: Optional[Dict[str, Any]]) -> str:
    """``{shopMoney: {amount: "249.00"}}`` -> ``"249.00"`` (or ``"0.00"``)."""
    if not isinstance(amount_set, dict):
        return "0.00"
    shop_money = amount_set.get("shopMoney") or amount_set.get("shop_money") or {}
    amount = shop_money.get("amount")
    return str(amount) if amount not in (None, "") else "0.00"


def _edges(connection: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(connection, dict):
        return []
    return [edge.get("node") or {} for edge in connection.get("edges") or []]


def _page_info(connection: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(connection, dict):
        return {}
    return connection.get("pageInfo") or {}


def _tax_lines(raw: Any) -> List[Dict[str, Any]]:
    lines: List[Dict[str, Any]] = []
    for line in raw or []:
        if not isinstance(line, dict):
            continue
        lines.append(
            {
                "title": line.get("title") or "",
                "rate": line.get("rate"),
                "price": money(line.get("priceSet")),
            }
        )
    return lines


def normalize_variant(node: Dict[str, Any]) -> Dict[str, Any]:
    unit = str(node.get("weightUnit") or "").upper()
    variant: Dict[str, Any] = {
        "id": gid_to_int(node.get("id")),
        "sku": node.get("sku") or "",
        "title": node.get("title") or "",
        "price": str(node.get("price") or "0.00"),
        "barcode": node.get("barcode") or "",
        "weight": node.get("weight"),
        "weight_unit": WEIGHT_UNITS.get(unit, unit.lower() or "kg"),
        "inventory_quantity": node.get("inventoryQuantity"),
        "selected_options": [
            {"name": option.get("name") or "", "value": option.get("value") or ""}
            for option in node.get("selectedOptions") or []
            if isinstance(option, dict)
        ],
    }
    return variant


def normalize_product(node: Dict[str, Any]) -> Dict[str, Any]:
    """A GraphQL product node in the REST shape the mapping already reads."""
    tags = node.get("tags") or []
    if isinstance(tags, list):
        tags = ", ".join(str(tag) for tag in tags)
    return {
        "id": gid_to_int(node.get("id")),
        "title": node.get("title") or "",
        "handle": node.get("handle") or "",
        "product_type": node.get("productType") or "",
        "vendor": node.get("vendor") or "",
        "status": str(node.get("status") or "active").lower(),
        "body_html": node.get("descriptionHtml") or "",
        "tags": tags,
        "updated_at": node.get("updatedAt") or "",
        "options": [
            {
                "name": option.get("name") or "",
                "values": list(option.get("values") or []),
            }
            for option in node.get("options") or []
            if isinstance(option, dict)
        ],
        "variants": [normalize_variant(edge) for edge in _edges(node.get("variants"))],
    }


def normalize_line_item(node: Dict[str, Any]) -> Dict[str, Any]:
    variant = node.get("variant") or {}
    return {
        "id": gid_to_int(node.get("id")),
        "variant_id": gid_to_int(variant.get("id")),
        "title": node.get("title") or "",
        "name": node.get("name") or "",
        "sku": node.get("sku") or "",
        "quantity": node.get("quantity"),
        "price": money(node.get("originalUnitPriceSet")),
        "tax_lines": _tax_lines(node.get("taxLines")),
    }


def normalize_order(node: Dict[str, Any]) -> Dict[str, Any]:
    """A GraphQL order node in the REST shape the mapping already reads."""
    customer = node.get("customer") or {}
    shipping_lines = [
        {
            "title": edge.get("title") or "Shipping",
            "price": money(edge.get("originalPriceSet")),
        }
        for edge in _edges(node.get("shippingLines"))
    ]
    shipping_total = round(sum(float(line["price"]) for line in shipping_lines), 2)

    order: Dict[str, Any] = {
        "id": gid_to_int(node.get("id")),
        "name": node.get("name") or "",
        "order_number": node.get("orderNumber"),
        "email": node.get("email") or customer.get("email") or "",
        "created_at": node.get("createdAt") or "",
        "currency": node.get("currencyCode") or "",
        "note": node.get("note") or "",
        "taxes_included": bool(node.get("taxesIncluded")),
        "financial_status": str(node.get("displayFinancialStatus") or "").lower(),
        "total_price": money(node.get("totalPriceSet")),
        "subtotal_price": money(node.get("subtotalPriceSet")),
        "total_discounts": money(node.get("totalDiscountsSet")),
        "total_tax": money(node.get("totalTaxSet")),
        "total_shipping_price_set": {
            "shop_money": {
                "amount": "%.2f" % shipping_total,
                "currency_code": node.get("currencyCode") or "",
            }
        },
        "tax_lines": _tax_lines(node.get("taxLines")),
        "line_items": [normalize_line_item(edge) for edge in _edges(node.get("lineItems"))],
        "shipping_lines": shipping_lines,
    }
    if customer:
        order["customer"] = {
            "id": gid_to_int(customer.get("id")),
            "first_name": customer.get("firstName") or "",
            "last_name": customer.get("lastName") or "",
            "email": customer.get("email") or "",
        }
    else:
        order["customer"] = None
    return order


class ShopifyGraphQLClient:
    """Read-only GraphQL client for one shop, with the REST client's interface."""

    def __init__(
        self,
        shop: str,
        token: str,
        api_version: str = "2024-10",
        http: Optional[JsonHttp] = None,
        timeout: int = 30,
        page_size: int = PAGE_SIZE,
    ) -> None:
        self.shop = shop
        self.token = token
        self.api_version = api_version
        self.http = http or JsonHttp(timeout=timeout)
        self.page_size = max(1, min(int(page_size or PAGE_SIZE), 250))
        self.base_url = "https://%s/admin/api/%s/graphql.json" % (shop, api_version)

    def headers(self) -> Dict[str, str]:
        return {"X-Shopify-Access-Token": self.token}

    # -- transport ------------------------------------------------------
    def query(self, document: str, variables: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload, _ = self.http.post_json(
            self.base_url,
            {"query": document, "variables": variables or {}},
            headers=self.headers(),
        )
        if not isinstance(payload, dict):
            raise HttpError("unexpected GraphQL response from %s" % self.base_url, url=self.base_url)
        errors = payload.get("errors")
        if errors:
            first = errors[0] if isinstance(errors, list) and errors else {}
            message = first.get("message") if isinstance(first, dict) else str(first)
            raise HttpError(
                "Shopify GraphQL error: %s" % (message or "unknown error"),
                url=self.base_url,
            )
        return payload.get("data") or {}

    # -- pagination -----------------------------------------------------
    def _iter_connection(
        self,
        document: str,
        connection_key: str,
        variables: Dict[str, Any],
        limit: Optional[int] = None,
        normalize: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        after: Optional[str] = None
        seen = 0
        pages = 0
        while True:
            page_variables = dict(variables)
            page_variables["first"] = self.page_size
            if after:
                page_variables["after"] = after
            data = self.query(document, page_variables)
            pages += 1
            connection = data.get(connection_key) or {}
            nodes = _edges(connection)
            log.info("shopify graphql %s page %d: %d record(s)", connection_key, pages, len(nodes))
            for node in nodes:
                yield normalize(node) if normalize else node
                seen += 1
                if limit is not None and seen >= limit:
                    return
            info = _page_info(connection)
            if not nodes or not info.get("hasNextPage"):
                return
            after = info.get("endCursor")
            if not after:
                return

    def iter_products(self, limit: Optional[int] = None) -> Iterator[Dict[str, Any]]:
        return self._iter_connection(
            PRODUCTS_QUERY, "products", {}, limit=limit, normalize=normalize_product
        )

    def iter_orders(self, limit: Optional[int] = None, status: str = "any") -> Iterator[Dict[str, Any]]:
        query_filter = STATUS_FILTERS.get(str(status or "any").strip().lower(), None)
        if query_filter is None and str(status or "any").strip().lower() not in STATUS_FILTERS:
            raise ValueError(
                "unknown order status %r, expected one of: %s"
                % (status, ", ".join(sorted(STATUS_FILTERS)))
            )
        variables: Dict[str, Any] = {}
        if query_filter:
            variables["query"] = query_filter
        return self._iter_connection(
            ORDERS_QUERY, "orders", variables, limit=limit, normalize=normalize_order
        )
