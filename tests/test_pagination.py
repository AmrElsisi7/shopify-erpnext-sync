"""Shopify cursor pagination, tested against recorded pages."""

from __future__ import annotations

import unittest

from shopify_erpnext_sync.shopify import ShopifyClient, next_page_url, parse_link_header
from tests.fakes import FakeHttp, load_fixture

NEXT_URL = (
    "https://demo.myshopify.com/admin/api/2024-10/products.json"
    "?limit=1&page_info=eyJsYXN0X2lkIjo4MDAxfQ"
)


class LinkHeaderTests(unittest.TestCase):
    def test_next_link_is_extracted(self) -> None:
        header = '<%s>; rel="next"' % NEXT_URL
        self.assertEqual(parse_link_header(header), {"next": NEXT_URL})
        self.assertEqual(next_page_url(header), NEXT_URL)

    def test_previous_and_next(self) -> None:
        previous = "https://demo.myshopify.com/admin/api/2024-10/products.json?page_info=prev"
        header = '<%s>; rel="previous", <%s>; rel="next"' % (previous, NEXT_URL)
        links = parse_link_header(header)
        self.assertEqual(links["previous"], previous)
        self.assertEqual(links["next"], NEXT_URL)

    def test_missing_header(self) -> None:
        self.assertEqual(parse_link_header(None), {})
        self.assertEqual(parse_link_header(""), {})
        self.assertIsNone(next_page_url(None))

    def test_garbage_is_ignored(self) -> None:
        self.assertEqual(parse_link_header("not a link header"), {})


class PaginationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.page1 = load_fixture("shopify_products_page1.json")
        self.page2 = load_fixture("shopify_products_page2.json")

    def client(self, http: FakeHttp) -> ShopifyClient:
        return ShopifyClient(shop="demo.myshopify.com", token="shpat_test", http=http)

    def test_records_from_both_pages_are_returned(self) -> None:
        http = FakeHttp([
            (self.page1, {"link": '<%s>; rel="next"' % NEXT_URL}),
            (self.page2, {}),
        ])
        products = list(self.client(http).iter_products())
        self.assertEqual([product["id"] for product in products], [8001, 8002])
        self.assertEqual(len(http.urls), 2)
        self.assertEqual(http.urls[1], NEXT_URL)

    def test_stops_when_there_is_no_next_link(self) -> None:
        http = FakeHttp([(self.page1, {})])
        products = list(self.client(http).iter_products())
        self.assertEqual(len(products), 1)
        self.assertEqual(len(http.urls), 1)

    def test_limit_stops_early_without_a_second_request(self) -> None:
        http = FakeHttp([
            (self.page1, {"link": '<%s>; rel="next"' % NEXT_URL}),
            (self.page2, {}),
        ])
        products = list(self.client(http).iter_products(limit=1))
        self.assertEqual(len(products), 1)
        self.assertEqual(len(http.urls), 1)

    def test_empty_page_ends_the_loop(self) -> None:
        http = FakeHttp([({"products": []}, {"link": '<%s>; rel="next"' % NEXT_URL})])
        self.assertEqual(list(self.client(http).iter_products()), [])

    def test_first_request_carries_limit_and_fields(self) -> None:
        http = FakeHttp([(self.page1, {})])
        list(self.client(http).iter_products())
        self.assertIn("limit=250", http.urls[0])
        self.assertIn("fields=", http.urls[0])
        self.assertIn("/admin/api/2024-10/products.json", http.urls[0])

    def test_orders_request_uses_status_any(self) -> None:
        http = FakeHttp([({"orders": []}, {})])
        list(self.client(http).iter_orders())
        self.assertIn("status=any", http.urls[0])
        self.assertIn("orders.json", http.urls[0])

    def test_access_token_header_is_sent(self) -> None:
        seen = {}

        class HeaderCapturingHttp(FakeHttp):
            def get_json(self, url, headers=None):
                seen.update(headers or {})
                return super().get_json(url, headers)

        http = HeaderCapturingHttp([(self.page1, {})])
        list(self.client(http).iter_products())
        self.assertEqual(seen.get("X-Shopify-Access-Token"), "shpat_test")


if __name__ == "__main__":
    unittest.main()
