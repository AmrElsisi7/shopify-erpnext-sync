"""ERPNext REST client: Items, Customers and Sales Orders."""

from __future__ import annotations

import json
import logging
import urllib.parse
from typing import Any, Dict, List, Optional

from . import mapping
from .http import HttpError, JsonHttp, build_url

log = logging.getLogger(__name__)


def quote_path(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")


class ERPNextClient:
    """Thin wrapper over ``/api/resource`` with the lookups the sync needs."""

    def __init__(
        self,
        url: str,
        token: str = "",
        api_key: str = "",
        api_secret: str = "",
        customer_group: str = "All Customer Groups",
        territory: str = "All Territories",
        http: Optional[JsonHttp] = None,
        timeout: int = 30,
    ) -> None:
        if not (token or (api_key and api_secret)):
            raise ValueError("ERPNext needs a token, or an API key and secret")
        self.url = url.rstrip("/")
        self.token = token
        self.api_key = api_key
        self.api_secret = api_secret
        self.customer_group = customer_group
        self.territory = territory
        self.http = http or JsonHttp(timeout=timeout)

    # -- plumbing -------------------------------------------------------
    def headers(self) -> Dict[str, str]:
        if self.token:
            credential = self.token
        else:
            credential = "%s:%s" % (self.api_key, self.api_secret)
        return {
            "Authorization": "token %s" % credential,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _url(self, path: str, params: Optional[Dict[str, Any]] = None) -> str:
        return build_url(self.url, path, params)

    def get_list(
        self,
        doctype: str,
        filters: Optional[List[List[Any]]] = None,
        fields: Optional[List[str]] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"limit_page_length": str(limit)}
        if filters:
            params["filters"] = json.dumps(filters)
        if fields:
            params["fields"] = json.dumps(fields)
        payload, _ = self.http.get_json(
            self._url("/api/resource/%s" % quote_path(doctype), params), self.headers()
        )
        return payload.get("data") or []

    def create_doc(self, doctype: str, document: Dict[str, Any]) -> Dict[str, Any]:
        payload, _ = self.http.post_json(
            self._url("/api/resource/%s" % quote_path(doctype)),
            {"data": document},
            self.headers(),
        )
        return payload.get("data") or {}

    def update_doc(self, doctype: str, name: str, document: Dict[str, Any]) -> Dict[str, Any]:
        payload, _ = self.http.put_json(
            self._url("/api/resource/%s/%s" % (quote_path(doctype), quote_path(name))),
            {"data": document},
            self.headers(),
        )
        return payload.get("data") or {}

    # -- Items ----------------------------------------------------------
    def find_item(self, item_code: str) -> Optional[str]:
        rows = self.get_list(
            "Item",
            filters=[["Item", "item_code", "=", item_code]],
            fields=["name"],
            limit=1,
        )
        return rows[0].get("name") if rows else None

    def create_item(self, item: Dict[str, Any]) -> str:
        created = self.create_doc("Item", item)
        return str(created.get("name") or item.get("item_code") or "")

    def update_item(self, item: Dict[str, Any], name: str) -> str:
        body = {k: v for k, v in item.items() if k != "doctype"}
        updated = self.update_doc("Item", name, body)
        return str(updated.get("name") or name)

    # -- Customers ------------------------------------------------------
    def find_customer(self, customer_name: str) -> Optional[str]:
        rows = self.get_list(
            "Customer",
            filters=[["Customer", "customer_name", "=", customer_name]],
            fields=["name"],
            limit=1,
        )
        return rows[0].get("name") if rows else None

    def ensure_customer(self, order: Dict[str, Any]) -> str:
        """Return an existing Customer name, creating the customer when missing."""
        name = mapping.customer_reference(order)
        existing = self.find_customer(name)
        if existing:
            return existing
        email = mapping.customer_email(order)
        document: Dict[str, Any] = {
            "doctype": "Customer",
            "customer_name": name,
            "customer_type": "Individual",
            "customer_group": self.customer_group,
            "territory": self.territory,
        }
        if email:
            document["email_id"] = email
        try:
            created = self.create_doc("Customer", document)
            return str(created.get("name") or name)
        except HttpError as exc:
            if exc.status in (409, 417, 422):
                existing = self.find_customer(name)
                if existing:
                    return existing
            raise

    # -- Sales Orders ---------------------------------------------------
    def find_sales_order(self, po_no: str) -> Optional[str]:
        rows = self.get_list(
            "Sales Order",
            filters=[["Sales Order", "po_no", "=", po_no]],
            fields=["name"],
            limit=1,
        )
        return rows[0].get("name") if rows else None

    def create_sales_order(self, document: Dict[str, Any]) -> str:
        created = self.create_doc("Sales Order", document)
        return str(created.get("name") or "")

    def update_sales_order(self, document: Dict[str, Any], name: str) -> str:
        body = {k: v for k, v in document.items() if k != "doctype"}
        updated = self.update_doc("Sales Order", name, body)
        return str(updated.get("name") or name)
