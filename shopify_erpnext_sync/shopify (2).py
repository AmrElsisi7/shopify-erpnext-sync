"""Shopify Admin REST API client: products and orders with cursor pagination."""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterator, Optional

from .http import JsonHttp, build_url

log = logging.getLogger(__name__)

PAGE_SIZE = 250

PRODUCT_FIELDS = (
    "id,title,handle,product_type,vendor,status,body_html,tags,updated_at,"
    "options,variants"
)
ORDER_FIELDS = (
    "id,name,order_number,email,created_at,currency,total_price,subtotal_price,"
    "total_discounts,total_tax,taxes_included,total_shipping_price_set,note,"
    "financial_status,customer,line_items,shipping_lines,tax_lines"
)

#: The two Shopify Admin API paths this tool can read.
APIS = ("rest", "graphql")


def parse_link_header(header: Optional[str]) -> Dict[str, str]:
    """Turn a ``Link`` header into ``{rel: url}``.

    ``<https://shop/api/...page_info=abc>; rel="next"`` -> ``{"next": "https://..."}``
    """
    links: Dict[str, str] = {}
    if not header:
        return links
    for part in str(header).split(","):
        part = part.strip()
        if not part.startswith("<") or ">" not in part:
            continue
        url, _, rest = part.partition(">")
        url = url[1:].strip()
        rel = ""
        for attribute in rest.split(";"):
            attribute = attribute.strip()
            if attribute.lower().startswith("rel="):
                rel = attribute[4:].strip().strip('"').lower()
        if rel:
            links[rel] = url
    return links


def next_page_url(header: Optional[str]) -> Optional[str]:
    return parse_link_header(header).get("next")


class ShopifyClient:
    """Read-only client for one shop."""

    def __init__(
        self,
        shop: str,
        token: str,
        api_version: str = "2024-10",
        http: Optional[JsonHttp] = None,
        timeout: int = 30,
    ) -> None:
        self.shop = shop
        self.token = token
        self.api_version = api_version
        self.http = http or JsonHttp(timeout=timeout)
        self.base_url = "https://%s/admin/api/%s" % (shop, api_version)

    def headers(self) -> Dict[str, str]:
        return {"X-Shopify-Access-Token": self.token}

    def _url(self, path: str, params: Optional[Dict[str, Any]] = None) -> str:
        return build_url(self.base_url, path, params)

    def get(self, path: str, params: Optional[Dict[str, Any]] = None):
        return self.http.get_json(self._url(path, params), headers=self.headers())

    # -- pagination -----------------------------------------------------
    def iter_resource(
        self,
        path: str,
        key: str,
        params: Optional[Dict[str, Any]] = None,
        limit: Optional[int] = None,
        page_size: int = PAGE_SIZE,
    ) -> Iterator[Dict[str, Any]]:
        """Yield records across pages, following the ``Link: rel="next"`` URL."""
        query = dict(params or {})
        query["limit"] = min(page_size, PAGE_SIZE)
        url = self._url(path, query)
        seen = 0
        pages = 0
        while url:
            payload, headers = self.http.get_json(url, headers=self.headers())
            pages += 1
            records = payload.get(key) or []
            log.info("shopify %s page %d: %d record(s)", key, pages, len(records))
            for record in records:
                yield record
                seen += 1
                if limit is not None and seen >= limit:
                    return
            if not records:
                return
            url = next_page_url(headers.get("link"))
            if url is None:
                return

    def iter_products(self, limit: Optional[int] = None) -> Iterator[Dict[str, Any]]:
        return self.iter_resource(
            "/products.json",
            "products",
            params={"fields": PRODUCT_FIELDS},
            limit=limit,
        )

    def iter_orders(self, limit: Optional[int] = None, status: str = "any") -> Iterator[Dict[str, Any]]:
        return self.iter_resource(
            "/orders.json",
            "orders",
            params={"status": status, "fields": ORDER_FIELDS},
            limit=limit,
        )


def create_client(
    api: str = "rest",
    shop: str = "",
    token: str = "",
    api_version: str = "2024-10",
    timeout: int = 30,
) -> Any:
    """Build the Shopify client for ``--api rest`` (default) or ``graphql``.

    Both clients yield the same record shape, so nothing downstream has to know
    which one is in use.
    """
    choice = str(api or "rest").strip().lower()
    if choice in ("rest", ""):
        return ShopifyClient(shop=shop, token=token, api_version=api_version, timeout=timeout)
    if choice == "graphql":
        from .graphql import ShopifyGraphQLClient

        return ShopifyGraphQLClient(shop=shop, token=token, api_version=api_version, timeout=timeout)
    raise ValueError("unknown Shopify API %r, expected one of: %s" % (api, ", ".join(APIS)))
