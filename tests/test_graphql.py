"""The GraphQL Admin API path: same records, same mapping, cursor pagination."""

from __future__ import annotations

import unittest

from shopify_erpnext_sync import graphql, mapping, shopify, variants
from shopify_erpnext_sync.graphql import ShopifyGraphQLClient
from shopify_erpnext_sync.http import HttpError
from tests.fakes import FakeGraphQLHttp, load_fixture


def products_page1():
    return load_fixture("shopify_graphql_products_page1.json")


def products_page2():
    return load_fixture("shopify_graphql_products_page2.json")


def products_only_page():
    """Page one with no next page, for the tests that do not paginate."""
    page = products_page1()
    page["data"]["products"]["pageInfo"] = {"hasNextPage": False, "endCursor": None}
    return page


def orders_page():
    return load_fixture("shopify_graphql_orders.json")


def client(http):
    return ShopifyGraphQLClient(shop="demo.myshopify.com", token="shpat_test", http=http)


class HelperTests(unittest.TestCase):
    def test_gid_becomes_an_int(self) -> None:
        self.assertEqual(graphql.gid_to_int("gid://shopify/Product/8001"), 8001)

    def test_a_plain_number_stays_a_number(self) -> None:
        self.assertEqual(graphql.gid_to_int(8001), 8001)
        self.assertEqual(graphql.gid_to_int("8001"), 8001)

    def test_nothing_becomes_none(self) -> None:
        self.assertIsNone(graphql.gid_to_int(None))
        self.assertIsNone(graphql.gid_to_int(""))

    def test_money_is_read_from_shop_money(self) -> None:
        self.assertEqual(graphql.money({"shopMoney": {"amount": "249.00"}}), "249.00")

    def test_money_falls_back_to_zero(self) -> None:
        self.assertEqual(graphql.money(None), "0.00")
        self.assertEqual(graphql.money({}), "0.00")


class ProductNormalisationTests(unittest.TestCase):
    def setUp(self) -> None:
        node = products_page1()["data"]["products"]["edges"][0]["node"]
        self.product = graphql.normalize_product(node)

    def test_the_rest_field_names_are_back(self) -> None:
        self.assertEqual(self.product["id"], 8100)
        self.assertEqual(self.product["title"], "Classic Tee")
        self.assertEqual(self.product["product_type"], "Apparel")
        self.assertEqual(self.product["vendor"], "Cairo Threads")
        self.assertEqual(self.product["body_html"], "<p>Heavyweight cotton tee.</p>")
        self.assertEqual(self.product["status"], "active")
        self.assertEqual(self.product["tags"], "tee, cotton")

    def test_options_are_rest_shaped(self) -> None:
        self.assertEqual(
            self.product["options"],
            [
                {"name": "Color", "values": ["Black", "White"]},
                {"name": "Size", "values": ["M", "L"]},
            ],
        )

    def test_variants_are_rest_shaped(self) -> None:
        variant = self.product["variants"][0]
        self.assertEqual(variant["id"], 91001)
        self.assertEqual(variant["sku"], "TEE-BLK-M")
        self.assertEqual(variant["price"], "199.00")
        self.assertEqual(variant["inventory_quantity"], 12)
        self.assertEqual(variant["weight_unit"], "kg")

    def test_weight_units_are_translated(self) -> None:
        grams = self.product["variants"][1]
        self.assertEqual(grams["weight_unit"], "g")
        self.assertEqual(mapping.weight_in_kg(grams["weight"], grams["weight_unit"]), 0.25)

    def test_selected_options_are_kept(self) -> None:
        self.assertEqual(
            self.product["variants"][0]["selected_options"],
            [{"name": "Color", "value": "Black"}, {"name": "Size", "value": "M"}],
        )

    def test_a_null_sku_becomes_an_empty_string(self) -> None:
        self.assertEqual(self.product["variants"][1]["sku"], "")


class OrderNormalisationTests(unittest.TestCase):
    def setUp(self) -> None:
        node = orders_page()["data"]["orders"]["edges"][0]["node"]
        self.order = graphql.normalize_order(node)

    def test_order_header(self) -> None:
        self.assertEqual(self.order["id"], 5101)
        self.assertEqual(self.order["name"], "#1010")
        self.assertEqual(self.order["email"], "sara@example.com")
        self.assertEqual(self.order["currency"], "EGP")
        self.assertEqual(self.order["financial_status"], "paid")
        self.assertEqual(self.order["total_price"], "807.00")

    def test_tax_lines_are_rest_shaped(self) -> None:
        self.assertEqual(
            self.order["tax_lines"],
            [
                {"title": "VAT", "rate": 0.14, "price": "50.00"},
                {"title": "Shipping tax", "rate": 0.2, "price": "10.00"},
            ],
        )

    def test_line_items_keep_the_variant_id(self) -> None:
        line = self.order["line_items"][0]
        self.assertEqual(line["sku"], "TEE-BLK-M")
        self.assertEqual(line["variant_id"], 91001)
        self.assertEqual(line["price"], "249.00")
        self.assertEqual(line["tax_lines"][0]["price"], "50.00")

    def test_shipping_lines_and_their_total(self) -> None:
        self.assertEqual(self.order["shipping_lines"][0]["price"], "50.00")
        self.assertEqual(
            self.order["total_shipping_price_set"]["shop_money"]["amount"], "50.00"
        )

    def test_customer(self) -> None:
        self.assertEqual(self.order["customer"]["first_name"], "Sara")
        self.assertEqual(self.order["customer"]["last_name"], "Adel")

    def test_a_guest_order_has_no_customer(self) -> None:
        node = orders_page()["data"]["orders"]["edges"][0]["node"]
        node = dict(node, customer=None)
        self.assertIsNone(graphql.normalize_order(node)["customer"])


class PaginationTests(unittest.TestCase):
    def test_products_are_read_across_pages(self) -> None:
        http = FakeGraphQLHttp([products_page1(), products_page2()])
        products = list(client(http).iter_products())
        self.assertEqual([product["id"] for product in products], [8100, 8200])
        self.assertEqual(len(http.calls), 2)

    def test_the_cursor_is_passed_back(self) -> None:
        http = FakeGraphQLHttp([products_page1(), products_page2()])
        list(client(http).iter_products())
        self.assertNotIn("after", http.variables(0))
        self.assertEqual(http.variables(1)["after"], "eyJsYXN0X2lkIjo4MTAwfQ")

    def test_limit_stops_before_the_second_page(self) -> None:
        http = FakeGraphQLHttp([products_page1()])
        products = list(client(http).iter_products(limit=1))
        self.assertEqual(len(products), 1)
        self.assertEqual(len(http.calls), 1)

    def test_the_last_page_ends_the_loop(self) -> None:
        http = FakeGraphQLHttp([products_page2()])
        self.assertEqual(len(list(client(http).iter_products())), 1)

    def test_an_empty_page_ends_the_loop(self) -> None:
        http = FakeGraphQLHttp([{"data": {"products": {"pageInfo": {"hasNextPage": True}, "edges": []}}}])
        self.assertEqual(list(client(http).iter_products()), [])

    def test_orders_are_read(self) -> None:
        http = FakeGraphQLHttp([orders_page()])
        orders = list(client(http).iter_orders())
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]["name"], "#1010")


class RequestTests(unittest.TestCase):
    def test_the_graphql_endpoint_is_used(self) -> None:
        http = FakeGraphQLHttp([products_only_page()])
        list(client(http).iter_products())
        self.assertEqual(
            http.calls[0]["url"], "https://demo.myshopify.com/admin/api/2024-10/graphql.json"
        )

    def test_the_access_token_is_sent(self) -> None:
        http = FakeGraphQLHttp([products_only_page()])
        list(client(http).iter_products())
        self.assertEqual(http.calls[0]["headers"]["X-Shopify-Access-Token"], "shpat_test")

    def test_the_query_asks_for_the_fields_the_mapping_needs(self) -> None:
        http = FakeGraphQLHttp([products_only_page()])
        list(client(http).iter_products())
        query = http.query(0)
        for field in ("options", "selectedOptions", "inventoryQuantity", "productType"):
            self.assertIn(field, query)

    def test_page_size_is_capped(self) -> None:
        http = FakeGraphQLHttp([products_only_page()])
        list(ShopifyGraphQLClient("demo", "t", http=http, page_size=9999).iter_products())
        self.assertEqual(http.variables(0)["first"], 250)

    def test_an_order_status_becomes_a_query_filter(self) -> None:
        http = FakeGraphQLHttp([orders_page()])
        list(client(http).iter_orders(status="open"))
        self.assertEqual(http.variables(0)["query"], "status:open")

    def test_any_status_sends_no_filter(self) -> None:
        http = FakeGraphQLHttp([orders_page()])
        list(client(http).iter_orders(status="any"))
        self.assertNotIn("query", http.variables(0))

    def test_an_unknown_status_is_refused(self) -> None:
        http = FakeGraphQLHttp([orders_page()])
        with self.assertRaises(ValueError):
            list(client(http).iter_orders(status="lost"))

    def test_graphql_errors_become_http_errors(self) -> None:
        http = FakeGraphQLHttp([{"errors": [{"message": "Field 'nope' doesn't exist"}]}])
        with self.assertRaises(HttpError) as raised:
            list(client(http).iter_products())
        self.assertIn("nope", str(raised.exception))


class ClientFactoryTests(unittest.TestCase):
    def test_rest_is_the_default(self) -> None:
        built = shopify.create_client("rest", shop="demo", token="t")
        self.assertIsInstance(built, shopify.ShopifyClient)

    def test_graphql_is_a_choice(self) -> None:
        built = shopify.create_client("graphql", shop="demo", token="t")
        self.assertIsInstance(built, ShopifyGraphQLClient)

    def test_an_unknown_api_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            shopify.create_client("soap", shop="demo", token="t")


class EndToEndTests(unittest.TestCase):
    def test_graphql_products_plan_a_template_and_variants(self) -> None:
        http = FakeGraphQLHttp([products_only_page()])
        product = list(client(http).iter_products())[0]
        plan = variants.plan_product(product)
        self.assertEqual(plan.mode, "variant")
        self.assertEqual(plan.item_codes, ["TEE-BLK-M", "classic-tee-8100-WHITE-M"])

    def test_graphql_orders_produce_a_sales_order_with_taxes(self) -> None:
        http = FakeGraphQLHttp([orders_page()])
        order = list(client(http).iter_orders())[0]
        document, warnings = mapping.map_order_to_sales_order(
            order,
            customer="Sara Adel",
            shipping_item="SHIPPING",
            tax_account="VAT - NC",
        )
        # The mug line has no SKU in this fixture, so it is skipped with a warning.
        self.assertEqual(len(warnings), 1)
        self.assertIn("no SKU", warnings[0])
        self.assertEqual(document["po_no"], "#1010")
        self.assertEqual(len(document["items"]), 2)
        self.assertEqual(document["items"][0]["item_code"], "TEE-BLK-M")
        self.assertEqual(len(document["taxes"]), 2)
        self.assertEqual(document["taxes"][0]["tax_amount"], 50.0)

    def test_a_line_without_a_sku_is_matched_by_variant_id(self) -> None:
        http = FakeGraphQLHttp([orders_page()])
        order = list(client(http).iter_orders())[0]
        document, _ = mapping.map_order_to_sales_order(
            order,
            customer="Sara Adel",
            item_code_by_variant_id={"92001": "MUG-01"},
        )
        self.assertEqual([item["item_code"] for item in document["items"]], ["TEE-BLK-M", "MUG-01"])


if __name__ == "__main__":
    unittest.main()
