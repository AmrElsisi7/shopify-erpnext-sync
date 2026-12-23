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


class FakeERP:
    """Records every call and behaves like the real client for the sync paths."""

    def __init__(
        self,
        existing_items: Optional[Dict[str, str]] = None,
        existing_orders: Optional[Dict[str, str]] = None,
        existing_customers: Optional[Dict[str, str]] = None,
        fail_on: Optional[str] = None,
    ) -> None:
        self.items = dict(existing_items or {})
        self.orders = dict(existing_orders or {})
        self.customers = dict(existing_customers or {})
        self.calls: List[Tuple[str, Any]] = []
        self.fail_on = fail_on
        self._order_counter = len(self.orders)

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
        self._order_counter += 1
        name = "SAL-ORD-2026-%05d" % self._order_counter
        self.orders[document["po_no"]] = name
        return name

    def update_sales_order(self, document: Dict[str, Any], name: str) -> str:
        self._record("update_sales_order", name)
        return name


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


class FakeShopify:
    """Stand-in for ShopifyClient in CLI tests."""

    def __init__(self, products: Optional[List[Dict[str, Any]]] = None,
                 orders: Optional[List[Dict[str, Any]]] = None) -> None:
        self.products = products or []
        self.orders = orders or []
        self.order_status: Optional[str] = None

    def iter_products(self, limit: Optional[int] = None):
        records = self.products[:limit] if limit else self.products
        return iter(list(records))

    def iter_orders(self, limit: Optional[int] = None, status: str = "any"):
        self.order_status = status
        records = self.orders[:limit] if limit else self.orders
        return iter(list(records))
