"""The mapping is pure, so these tests are the contract with ERPNext."""

from __future__ import annotations

import datetime as _dt
import unittest

from shopify_erpnext_sync import mapping
from tests.fakes import fixture_orders, fixture_products


class SkuTests(unittest.TestCase):
    def setUp(self) -> None:
        self.products = fixture_products()
        self.tshirt, self.bottle = self.products

    def test_first_variant_sku_wins(self) -> None:
        self.assertEqual(mapping.product_sku(self.tshirt), "TSHIRT-BLK-M")

    def test_second_variant_used_when_first_has_none(self) -> None:
        product = {
            "id": 1,
            "title": "Two Variants",
            "variants": [{"sku": ""}, {"sku": "SECOND-01"}],
        }
        self.assertEqual(mapping.product_sku(product), "SECOND-01")

    def test_fallback_sku_is_slug_plus_product_id(self) -> None:
        self.assertEqual(mapping.product_sku(self.bottle), "stainless-steel-bottle-8002")

    def test_no_sku_and_no_id_gives_empty_key(self) -> None:
        self.assertEqual(mapping.product_sku({"title": "x", "variants": [{"sku": ""}]}), "")

    def test_order_key_uses_shopify_name(self) -> None:
        orders = fixture_orders()
        self.assertEqual(mapping.order_key(orders[0]), "#1001")

    def test_order_key_falls_back_to_id(self) -> None:
        self.assertEqual(mapping.order_key({"id": 77}), "#77")


class ProductMappingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tshirt, self.bottle = fixture_products()

    def test_item_core_fields(self) -> None:
        item = mapping.map_product_to_item(self.tshirt)
        self.assertEqual(item["doctype"], "Item")
        self.assertEqual(item["item_code"], "TSHIRT-BLK-M")
        self.assertEqual(item["item_name"], "Organic Cotton T-Shirt")
        self.assertEqual(item["item_group"], "Products")
        self.assertEqual(item["stock_uom"], "Nos")
        self.assertEqual(item["is_stock_item"], 1)
        self.assertEqual(item["disabled"], 0)

    def test_price_barcode_and_description(self) -> None:
        item = mapping.map_product_to_item(self.tshirt)
        self.assertEqual(item["standard_rate"], 249.0)
        self.assertEqual(item["barcode"], "8901234567890")
        self.assertIn("<p>Soft 180gsm cotton tee.</p>", item["description"])

    def test_weight_is_converted_to_kilograms(self) -> None:
        self.assertEqual(mapping.map_product_to_item(self.tshirt)["weight_per_unit"], 0.2)
        self.assertEqual(mapping.map_product_to_item(self.tshirt)["weight_uom"], "Kg")

    def test_ounces_are_converted(self) -> None:
        item = mapping.map_product_to_item(self.bottle)
        self.assertAlmostEqual(item["weight_per_unit"], 0.6804, places=4)

    def test_draft_product_is_disabled(self) -> None:
        self.assertEqual(mapping.map_product_to_item(self.bottle)["disabled"], 1)

    def test_brand_only_when_asked(self) -> None:
        self.assertNotIn("brand", mapping.map_product_to_item(self.tshirt))
        self.assertEqual(
            mapping.map_product_to_item(self.tshirt, set_brand=True)["brand"],
            "Cairo Threads",
        )

    def test_product_type_only_when_asked(self) -> None:
        self.assertEqual(mapping.map_product_to_item(self.tshirt)["item_group"], "Products")
        self.assertEqual(
            mapping.map_product_to_item(self.tshirt, use_product_type=True)["item_group"],
            "Apparel",
        )

    def test_empty_product_type_falls_back_to_configured_group(self) -> None:
        item = mapping.map_product_to_item(
            self.bottle, item_group="Shop Items", use_product_type=True
        )
        self.assertEqual(item["item_group"], "Shop Items")

    def test_item_name_is_cut_to_140_characters(self) -> None:
        product = {"id": 5, "title": "x" * 200, "variants": [{"sku": "LONG-1"}]}
        self.assertEqual(len(mapping.map_product_to_item(product)["item_name"]), 140)

    def test_barcode_omitted_when_empty(self) -> None:
        self.assertNotIn("barcode", mapping.map_product_to_item(self.bottle))

    def test_zero_weight_is_not_sent(self) -> None:
        product = {"id": 6, "title": "No weight", "variants": [{"sku": "NW-1", "weight": 0}]}
        self.assertNotIn("weight_per_unit", mapping.map_product_to_item(product))


class OrderMappingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.first, self.second = fixture_orders()

    def test_customer_reference(self) -> None:
        self.assertEqual(mapping.customer_name(self.first), "Mona Hassan")
        self.assertEqual(mapping.customer_email(self.first), "mona@example.com")
        self.assertEqual(mapping.customer_reference(self.first), "Mona Hassan")

    def test_customer_falls_back_to_email(self) -> None:
        self.assertEqual(mapping.customer_reference(self.second), "karim@example.com")

    def test_line_items_are_mapped(self) -> None:
        items, warnings = mapping.order_line_items(self.first)
        self.assertEqual(warnings, [])
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["item_code"], "TSHIRT-BLK-M")
        self.assertEqual(items[0]["qty"], 2)
        self.assertEqual(items[0]["rate"], 249.0)
        self.assertEqual(items[0]["amount"], 498.0)
        self.assertEqual(items[1]["amount"], 199.0)

    def test_line_without_sku_is_skipped_with_a_warning(self) -> None:
        items, warnings = mapping.order_line_items(self.second)
        self.assertEqual(items, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("no SKU", warnings[0])

    def test_shipping_line_only_with_a_shipping_item(self) -> None:
        without, _ = mapping.order_line_items(self.first)
        self.assertEqual(len(without), 2)
        with_shipping, _ = mapping.order_line_items(self.first, shipping_item="SHIPPING")
        self.assertEqual(len(with_shipping), 3)
        self.assertEqual(with_shipping[2]["item_code"], "SHIPPING")
        self.assertEqual(with_shipping[2]["rate"], 50.0)

    def test_sales_order_document(self) -> None:
        document, warnings = mapping.map_order_to_sales_order(
            self.first, customer="Mona Hassan", company="Test Co"
        )
        self.assertEqual(warnings, [])
        self.assertEqual(document["doctype"], "Sales Order")
        self.assertEqual(document["po_no"], "#1001")
        self.assertEqual(document["customer"], "Mona Hassan")
        self.assertEqual(document["company"], "Test Co")
        self.assertEqual(document["transaction_date"], "2026-12-01")
        self.assertEqual(document["delivery_date"], "2026-12-08")
        self.assertEqual(document["currency"], "EGP")
        self.assertEqual(len(document["items"]), 2)
        self.assertIn("#1001", document["remarks"])
        self.assertIn("747.0", document["remarks"])
        self.assertIn("Please call before delivery", document["remarks"])

    def test_delivery_days_is_configurable(self) -> None:
        document, _ = mapping.map_order_to_sales_order(self.first, customer="Mona", delivery_days=2)
        self.assertEqual(document["delivery_date"], "2026-12-03")

    def test_missing_created_at_uses_today(self) -> None:
        document, _ = mapping.map_order_to_sales_order(
            {"name": "#9", "line_items": [{"sku": "A", "quantity": 1, "price": 5}]},
            customer="Someone",
            today=_dt.date(2026, 12, 23),
        )
        self.assertEqual(document["transaction_date"], "2026-12-23")

    def test_order_without_usable_lines_warns(self) -> None:
        document, warnings = mapping.map_order_to_sales_order(self.second, customer="Karim")
        self.assertEqual(document["items"], [])
        self.assertTrue(any("no usable line items" in w for w in warnings))

    def test_no_company_key_when_blank(self) -> None:
        document, _ = mapping.map_order_to_sales_order(self.first, customer="Mona")
        self.assertNotIn("company", document)


class HelperTests(unittest.TestCase):
    def test_slugify(self) -> None:
        self.assertEqual(mapping.slugify("Stainless Steel Bottle!"), "stainless-steel-bottle")
        self.assertEqual(mapping.slugify("   "), "item")

    def test_strip_html(self) -> None:
        self.assertEqual(mapping.strip_html("<p>Hello <b>there</b></p>"), "Hello there")

    def test_to_date(self) -> None:
        self.assertEqual(mapping.to_date("2026-12-01T09:12:44-05:00"), _dt.date(2026, 12, 1))
        self.assertIsNone(mapping.to_date(""))
        self.assertIsNone(mapping.to_date("not a date"))

    def test_to_float(self) -> None:
        self.assertEqual(mapping.to_float("249.00"), 249.0)
        self.assertIsNone(mapping.to_float(""))
        self.assertIsNone(mapping.to_float(None))

    def test_weight_in_kg(self) -> None:
        self.assertAlmostEqual(mapping.weight_in_kg(2, "lb"), 0.9072, places=4)
        self.assertIsNone(mapping.weight_in_kg(0, "kg"))
        self.assertIsNone(mapping.weight_in_kg(5, "stone"))

    def test_field_maps_are_documented(self) -> None:
        product_targets = {target for _, target, _ in mapping.PRODUCT_FIELD_MAP}
        order_targets = {target for _, target, _ in mapping.ORDER_FIELD_MAP}
        for expected in ("item_code", "item_name", "standard_rate", "item_group", "disabled"):
            self.assertIn(expected, product_targets)
        for expected in ("po_no", "customer", "transaction_date", "items[].item_code"):
            self.assertIn(expected, order_targets)


if __name__ == "__main__":
    unittest.main()
