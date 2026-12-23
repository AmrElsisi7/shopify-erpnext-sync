"""Test doubles: a fake ERPNext client, a fake Shopify API and a fake transport."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from shopify_erpnext_sync import mapping

FIXTURES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures"
)


def load_fixture(name: str) -> Any:
    with open(os.path.join(FIXTURES_DIR, name), "r", encoding="utf-8") as handle:
        return json.load(handle)


def fixture_products() -> List[Dict[str, Any]]:
    return load_fixture("shopify_products.json")["products"]


def fixture_orders() -> List[Dict[str, Any]]:
    return load_fixture("shopify_orders.json")["orders"]


def fixture_variant_products() -> List[Dict[str, Any]]:
    return load_fixture("shopify_products_variants.json")["products"]


def fixture_taxed_orders() -> List[Dict[str, Any]]:
    return load_fixture("shopify_orders_taxed.json")["orders"]


class FakeERP:
    """Records every call and behaves like the real client for the sync paths."""

    def __init__(
        self,
        existing_items: Optional[Dict[str, str]] = None,
        existing_orders: Optional[Dict[str, str]] = None,
        existing_customers: Optional[Dict[str, str]] = None,
        fail_on: Optional[str] = None,
        bins: Optional[Dict[Tuple[str, str], float]] = None,
        attributes: Optional[Dict[str, List[str]]] = None,
    ) -> None:
        self.items = dict(existing_items or {})
        self.orders = dict(existing_orders or {})
        self.customers = dict(existing_customers or {})
        self.calls: List[Tuple[str, Any]] = []
        self.fail_on = fail_on
        self._order_counter = len(self.orders)
        self.bins = dict(bins or {})
        self.attributes: Dict[str, List[str]] = {
            name: list(values) for name, values in (attributes or {}).items()
        }
        self.stock_entries: List[Tuple[str, Dict[str, Any]]] = []
        self.sales_orders: List[Dict[str, Any]] = []
        self.submitted: List[Tuple[str, str]] = []
        self._stock_counter = 0

    def _record(self, name: str, value: Any) -> None:
        self.calls.append((name, value))
        if self.fail_on == name:
            raise RuntimeError("simulated ERPNext failure in %s" % name)

    def calls_of(self, name: str) -> List[Any]:
        return [value for called, value in self.calls if called == name]

    # Items
    def find_item(self, item_code: str) -> Optional[str]:
        self._record("find_item", item_code)
        return self.items.get(item_code)

    def create_item(self, item: Dict[str, Any]) -> str:
        self._record("create_item", item["item_code"])
        self.items[item["item_code"]] = item["item_code"]
        return item["item_code"]

    def update_item(self, item: Dict[str, Any], name: str) -> str:
        self._record("update_item", name)
        return name

    # Item Attributes
    def ensure_item_attribute(self, attribute_name: str, values: List[str]) -> Dict[str, Any]:
        self._record("ensure_item_attribute", attribute_name)
        known = self.attributes.get(attribute_name)
        if known is None:
            self.attributes[attribute_name] = list(values)
            return {"name": attribute_name, "created": True, "added": list(values)}
        added = [value for value in values if value not in known]
        known.extend(added)
        return {"name": attribute_name, "created": False, "added": added}

    # Customers
    def find_customer(self, customer_name: str) -> Optional[str]:
        self._record("find_customer", customer_name)
        return self.customers.get(customer_name)

    def ensure_customer(self, order: Dict[str, Any]) -> str:
        name = mapping.customer_reference(order)
        self._record("ensure_customer", name)
        if name in self.customers:
            return self.customers[name]
        self.customers[name] = name
        return name

    # Sales Orders
    def find_sales_order(self, po_no: str) -> Optional[str]:
        self._record("find_sales_order", po_no)
        return self.orders.get(po_no)

    def create_sales_order(self, document: Dict[str, Any]) -> str:
        self._record("create_sales_order", document["po_no"])
        self.sales_orders.append(document)
        self._order_counter += 1
        name = "SAL-ORD-2026-%05d" % self._order_counter
        self.orders[document["po_no"]] = name
        return name

    def update_sales_order(self, document: Dict[str, Any], name: str) -> str:
        self._record("update_sales_order", name)
        self.sales_orders.append(document)
        return name

    # Stock
    def get_bin_qty(self, item_code: str, warehouse: str) -> float:
        self._record("get_bin_qty", "%s@%s" % (item_code, warehouse))
        return float(self.bins.get((item_code, warehouse), 0.0))

    def create_stock_entry(self, document: Dict[str, Any]) -> str:
        self._record("create_stock_entry", document["items"][0]["item_code"])
        self._stock_counter += 1
        name = "STE-%04d" % self._stock_counter
        self.stock_entries.append((name, document))
        return name

    def submit_doc(self, doctype: str, name: str) -> None:
        self._record("submit_doc", name)
        self.submitted.append((doctype, name))


class ExplodingERP:
    """Any use of ERPNext during a dry run is a bug, so fail loudly."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("ERPNext was called during a dry run: %s" % name)


class FakeHttp:
    """Serves recorded pages in order and records the URLs it was asked for."""

    def __init__(self, pages: List[Tuple[Any, Dict[str, str]]]) -> None:
        self.pages = pages
        self.urls: List[str] = []

    def get_json(self, url: str, headers: Optional[Dict[str, str]] = None) -> Tuple[Any, Dict[str, str]]:
        self.urls.append(url)
        index = len(self.urls) - 1
        if index >= len(self.pages):
            raise AssertionError("unexpected request for page %d: %s" % (index + 1, url))
        return self.pages[index]


class FakeGraphQLHttp:
    """Serves recorded GraphQL responses in order and records the request bodies."""

    def __init__(self, pages: List[Dict[str, Any]]) -> None:
        self.pages = list(pages)
        self.calls: List[Dict[str, Any]] = []

    def post_json(self, url: str, payload: Any, headers: Optional[Dict[str, str]] = None):
        self.calls.append({"url": url, "payload": payload, "headers": headers})
        index = len(self.calls) - 1
        if index >= len(self.pages):
            raise AssertionError("unexpected GraphQL request %d: %s" % (index + 1, url))
        return self.pages[index], {}

    def variables(self, index: int) -> Dict[str, Any]:
        return (self.calls[index]["payload"] or {}).get("variables") or {}

    def query(self, index: int) -> str:
        return str((self.calls[index]["payload"] or {}).get("query") or "")


class FakeShopify:
    """Stand-in for ShopifyClient in CLI tests."""

    def __init__(self, products: Optional[List[Dict[str, Any]]] = None,
                 orders: Optional[List[Dict[str, Any]]] = None) -> None:
        self.products = products or []
        self.orders = orders or []
        self.order_status: Optional[str] = None
        self.product_calls = 0

    def iter_products(self, limit: Optional[int] = None):
        self.product_calls += 1
        records = self.products[:limit] if limit else self.products
        return iter(list(records))

    def iter_orders(self, limit: Optional[int] = None, status: str = "any"):
        self.order_status = status
        records = self.orders[:limit] if limit else self.orders
        return iter(list(records))
