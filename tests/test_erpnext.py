"""ERPNext client and HTTP helpers, tested against recorded responses."""

from __future__ import annotations

import json
import unittest

from shopify_erpnext_sync.erpnext import ERPNextClient
from shopify_erpnext_sync.http import build_url, retry_delay, should_retry
from tests.fakes import load_fixture


class RecordingHttp:
    """Stands in for JsonHttp: returns queued payloads and records the calls."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def _next(self, method, url, payload, headers):
        self.calls.append({"method": method, "url": url, "payload": payload, "headers": headers})
        if not self.responses:
            raise AssertionError("unexpected %s %s" % (method, url))
        return self.responses.pop(0)

    def get_json(self, url, headers=None):
        return self._next("GET", url, None, headers)

    def post_json(self, url, payload, headers=None):
        return self._next("POST", url, payload, headers)

    def put_json(self, url, payload, headers=None):
        return self._next("PUT", url, payload, headers)


class HttpHelperTests(unittest.TestCase):
    def test_retryable_statuses(self) -> None:
        for status in (429, 500, 502, 503, 504):
            self.assertTrue(should_retry(status))
        for status in (200, 400, 401, 404, 422):
            self.assertFalse(should_retry(status))

    def test_backoff_doubles(self) -> None:
        self.assertEqual(retry_delay(1, 2.0), 2.0)
        self.assertEqual(retry_delay(2, 2.0), 4.0)
        self.assertEqual(retry_delay(3, 2.0), 8.0)

    def test_retry_after_header_wins(self) -> None:
        self.assertEqual(retry_delay(1, 2.0, "7"), 7.0)
        self.assertEqual(retry_delay(1, 2.0, "not a number"), 2.0)

    def test_build_url_encodes_params(self) -> None:
        url = build_url("https://erp.example.com", "/api/resource/Item", {"filters": '[["a","=","b"]]'})
        self.assertTrue(url.startswith("https://erp.example.com/api/resource/Item?"))
        self.assertIn("filters=", url)
        self.assertNotIn(" ", url)

    def test_build_url_skips_empty_params(self) -> None:
        self.assertEqual(
            build_url("https://erp.example.com", "/api/resource/Item", {"a": None}),
            "https://erp.example.com/api/resource/Item",
        )


class ERPNextClientTests(unittest.TestCase):
    def client(self, http):
        return ERPNextClient(url="https://erp.example.com", token="abc123", http=http)

    def test_token_authorization_header(self) -> None:
        http = RecordingHttp([(load_fixture("erpnext_item_list.json"), {})])
        self.client(http).find_item("TSHIRT-BLK-M")
        self.assertEqual(http.calls[0]["headers"]["Authorization"], "token abc123")

    def test_key_and_secret_authorization_header(self) -> None:
        http = RecordingHttp([(load_fixture("erpnext_item_list.json"), {})])
        client = ERPNextClient(url="https://erp.example.com", api_key="key", api_secret="secret", http=http)
        client.find_item("TSHIRT-BLK-M")
        self.assertEqual(http.calls[0]["headers"]["Authorization"], "token key:secret")

    def test_client_needs_some_credential(self) -> None:
        with self.assertRaises(ValueError):
            ERPNextClient(url="https://erp.example.com")

    def test_find_item_builds_a_filtered_list_query(self) -> None:
        http = RecordingHttp([(load_fixture("erpnext_item_list.json"), {})])
        name = self.client(http).find_item("TSHIRT-BLK-M")
        self.assertEqual(name, "TSHIRT-BLK-M")
        url = http.calls[0]["url"]
        self.assertIn("/api/resource/Item", url)
        self.assertIn("limit_page_length=1", url)
        self.assertIn("item_code", url)

    def test_find_item_returns_none_when_empty(self) -> None:
        http = RecordingHttp([({"data": []}, {})])
        self.assertIsNone(self.client(http).find_item("NOPE"))

    def test_create_item_posts_the_document(self) -> None:
        http = RecordingHttp([(load_fixture("erpnext_item_created.json"), {})])
        name = self.client(http).create_item({"doctype": "Item", "item_code": "TSHIRT-BLK-M"})
        self.assertEqual(name, "TSHIRT-BLK-M")
        self.assertEqual(http.calls[0]["method"], "POST")
        self.assertEqual(http.calls[0]["payload"]["data"]["item_code"], "TSHIRT-BLK-M")

    def test_update_item_puts_without_the_doctype_key(self) -> None:
        http = RecordingHttp([({"data": {"name": "TSHIRT-BLK-M"}}, {})])
        self.client(http).update_item(
            {"doctype": "Item", "item_code": "TSHIRT-BLK-M", "item_name": "Tee"}, "TSHIRT-BLK-M"
        )
        self.assertEqual(http.calls[0]["method"], "PUT")
        self.assertNotIn("doctype", http.calls[0]["payload"]["data"])
        self.assertIn("/Item/TSHIRT-BLK-M", http.calls[0]["url"])

    def test_ensure_customer_reuses_an_existing_customer(self) -> None:
        http = RecordingHttp([({"data": [{"name": "Mona Hassan"}]}, {})])
        name = self.client(http).ensure_customer(
            {"name": "#1001", "customer": {"first_name": "Mona", "last_name": "Hassan"}}
        )
        self.assertEqual(name, "Mona Hassan")
        self.assertEqual(len(http.calls), 1)

    def test_ensure_customer_creates_a_missing_one(self) -> None:
        http = RecordingHttp([
            ({"data": []}, {}),
            ({"data": {"name": "Mona Hassan"}}, {}),
        ])
        name = self.client(http).ensure_customer(
            {"name": "#1001", "email": "mona@example.com",
             "customer": {"first_name": "Mona", "last_name": "Hassan"}}
        )
        self.assertEqual(name, "Mona Hassan")
        created = http.calls[1]["payload"]["data"]
        self.assertEqual(created["doctype"], "Customer")
        self.assertEqual(created["email_id"], "mona@example.com")

    def test_find_sales_order_filters_on_po_no(self) -> None:
        http = RecordingHttp([({"data": [{"name": "SAL-ORD-2026-00001"}]}, {})])
        name = self.client(http).find_sales_order("#1001")
        self.assertEqual(name, "SAL-ORD-2026-00001")
        self.assertIn("po_no", http.calls[0]["url"])

    def test_create_sales_order_returns_the_new_name(self) -> None:
        http = RecordingHttp([({"data": {"name": "SAL-ORD-2026-00001"}}, {})])
        name = self.client(http).create_sales_order({"doctype": "Sales Order", "po_no": "#1001"})
        self.assertEqual(name, "SAL-ORD-2026-00001")
        self.assertEqual(http.calls[0]["payload"]["data"]["po_no"], "#1001")


class ItemAttributeTests(unittest.TestCase):
    def client(self, http):
        return ERPNextClient(url="https://erp.example.com", token="abc123", http=http)

    def test_a_missing_attribute_is_created_with_its_values(self) -> None:
        http = RecordingHttp([
            ({"data": []}, {}),
            ({"data": {"name": "Color"}}, {}),
        ])
        result = self.client(http).ensure_item_attribute("Color", ["Black", "White"])
        self.assertEqual(result, {"name": "Color", "created": True, "added": ["Black", "White"]})
        created = http.calls[1]["payload"]["data"]
        self.assertEqual(created["doctype"], "Item Attribute")
        self.assertEqual(
            [row["attribute_value"] for row in created["item_attribute_values"]],
            ["Black", "White"],
        )
        self.assertEqual(created["item_attribute_values"][0]["abbr"], "BLA")

    def test_an_existing_attribute_gets_the_missing_values(self) -> None:
        http = RecordingHttp([
            ({"data": [{"name": "Color"}]}, {}),
            (load_fixture("erpnext_item_attribute_doc.json"), {}),
            ({"data": {"name": "Color"}}, {}),
        ])
        result = self.client(http).ensure_item_attribute("Color", ["Black", "Red"])
        self.assertEqual(result, {"name": "Color", "created": False, "added": ["Red"]})
        self.assertEqual(http.calls[2]["method"], "PUT")
        rows = http.calls[2]["payload"]["data"]["item_attribute_values"]
        self.assertEqual([row["attribute_value"] for row in rows], ["Black", "White", "Red"])

    def test_an_attribute_that_already_has_every_value_is_left_alone(self) -> None:
        http = RecordingHttp([
            ({"data": [{"name": "Color"}]}, {}),
            (load_fixture("erpnext_item_attribute_doc.json"), {}),
        ])
        result = self.client(http).ensure_item_attribute("Color", ["Black", "White"])
        self.assertEqual(result["added"], [])
        self.assertEqual(len(http.calls), 2)

    def test_blank_values_are_dropped(self) -> None:
        http = RecordingHttp([
            ({"data": []}, {}),
            ({"data": {"name": "Size"}}, {}),
        ])
        result = self.client(http).ensure_item_attribute("Size", ["", "  ", "M"])
        self.assertEqual(result["added"], ["M"])


class StockTests(unittest.TestCase):
    def client(self, http):
        return ERPNextClient(url="https://erp.example.com", token="abc123", http=http)

    def test_bin_quantity_is_read_for_one_item_and_warehouse(self) -> None:
        http = RecordingHttp([(load_fixture("erpnext_bin_list.json"), {})])
        qty = self.client(http).get_bin_qty("TEE-BLK-M", "Stores")
        self.assertEqual(qty, 5.0)
        url = http.calls[0]["url"]
        self.assertIn("/api/resource/Bin", url)
        self.assertIn("actual_qty", url)
        self.assertIn("warehouse", url)

    def test_a_missing_bin_row_is_zero(self) -> None:
        http = RecordingHttp([({"data": []}, {})])
        self.assertEqual(self.client(http).get_bin_qty("NOPE", "Stores"), 0.0)

    def test_a_stock_entry_is_posted_as_a_document(self) -> None:
        http = RecordingHttp([(load_fixture("erpnext_stock_entry_created.json"), {})])
        name = self.client(http).create_stock_entry(
            {"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "items": []}
        )
        self.assertEqual(name, "STE-0001")
        self.assertEqual(http.calls[0]["method"], "POST")
        self.assertIn("/api/resource/Stock%20Entry", http.calls[0]["url"])

    def test_submit_calls_the_frappe_method(self) -> None:
        http = RecordingHttp([({"message": {}}, {})])
        self.client(http).submit_doc("Stock Entry", "STE-0001")
        self.assertEqual(http.calls[0]["method"], "POST")
        self.assertIn("/api/method/frappe.client.submit", http.calls[0]["url"])
        self.assertIn("STE-0001", http.calls[0]["payload"]["doc"])

    def test_get_doc_reads_one_document(self) -> None:
        http = RecordingHttp([(load_fixture("erpnext_item_attribute_doc.json"), {})])
        document = self.client(http).get_doc("Item Attribute", "Color")
        self.assertEqual(document["name"], "Color")
        self.assertIn("/api/resource/Item%20Attribute/Color", http.calls[0]["url"])


if __name__ == "__main__":
    unittest.main()
