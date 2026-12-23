"""Command line behaviour: argument parsing, dry run, exit codes."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from shopify_erpnext_sync import cli
from shopify_erpnext_sync.config import Config
from shopify_erpnext_sync.graphql import ShopifyGraphQLClient
from tests.fakes import (
    FakeERP,
    FakeShopify,
    fixture_orders,
    fixture_products,
    fixture_taxed_orders,
    fixture_variant_products,
)

ENV = {"SHOPIFY_SHOP": "demo", "SHOPIFY_TOKEN": "shpat_secret"}


def _never_called(*args, **kwargs):
    raise AssertionError("ERPNext client must not be built during a dry run")


class ParserTests(unittest.TestCase):
    def test_dry_run_before_or_after_the_subcommand(self) -> None:
        parser = cli.build_parser()
        before = parser.parse_args(["--dry-run", "products"])
        after = parser.parse_args(["products", "--dry-run"])
        self.assertTrue(before.dry_run)
        self.assertTrue(after.dry_run)

    def test_common_options_survive_the_subcommand(self) -> None:
        parser = cli.build_parser()
        args = parser.parse_args(["--state", "s.json", "products", "--limit", "3"])
        self.assertEqual(args.state, "s.json")
        self.assertEqual(args.limit, 3)
        self.assertEqual(args.command, "products")

    def test_orders_defaults(self) -> None:
        parser = cli.build_parser()
        args = parser.parse_args(["orders"])
        self.assertEqual(args.status, "any")
        self.assertEqual(args.delivery_days, 7)

    def test_no_subcommand_returns_usage_error(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([])
        self.assertEqual(code, cli.EXIT_USAGE)
        self.assertIn("usage:", out.getvalue())


class DryRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.directory.name, "state.json")

    def tearDown(self) -> None:
        self.directory.cleanup()

    def run_cli(self, argv, shopify):
        out = io.StringIO()
        with mock.patch.dict(os.environ, ENV, clear=True):
            with mock.patch.object(cli, "make_shopify_client", lambda config: shopify):
                with mock.patch.object(cli, "make_erp_client", _never_called):
                    with contextlib.redirect_stdout(out):
                        code = cli.main(argv)
        return code, out.getvalue()

    def test_products_dry_run_prints_items_and_exits_zero(self) -> None:
        code, text = self.run_cli(
            ["products", "--dry-run", "--state", self.state_path],
            FakeShopify(products=fixture_products()),
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn('"item_code": "TSHIRT-BLK-M"', text)
        self.assertIn('"item_code": "stainless-steel-bottle-8002"', text)
        self.assertFalse(os.path.exists(self.state_path))

    def test_orders_dry_run_prints_a_sales_order(self) -> None:
        code, text = self.run_cli(
            ["orders", "--dry-run", "--state", self.state_path],
            FakeShopify(orders=fixture_orders()),
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn('"doctype": "Sales Order"', text)
        self.assertIn('"po_no": "#1001"', text)
        self.assertIn('"customer": "Mona Hassan"', text)

    def test_limit_is_honoured(self) -> None:
        _, text = self.run_cli(
            ["products", "--dry-run", "--limit", "1", "--state", self.state_path],
            FakeShopify(products=fixture_products()),
        )
        self.assertIn("TSHIRT-BLK-M", text)
        self.assertNotIn("stainless-steel-bottle-8002", text)


class RealRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.directory.name, "state.json")
        self.env = dict(ENV)
        self.env["ERPNEXT_URL"] = "https://erp.example.com"
        self.env["ERPNEXT_TOKEN"] = "erp-secret"

    def tearDown(self) -> None:
        self.directory.cleanup()

    def run_cli(self, argv, shopify, erp):
        with mock.patch.dict(os.environ, self.env, clear=True):
            with mock.patch.object(cli, "make_shopify_client", lambda config: shopify):
                with mock.patch.object(cli, "make_erp_client", lambda config: erp):
                    return cli.main(argv)

    def test_products_are_written_and_state_is_saved(self) -> None:
        erp = FakeERP()
        code = self.run_cli(
            ["products", "--state", self.state_path],
            FakeShopify(products=fixture_products()),
            erp,
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(len(erp.items), 2)
        with open(self.state_path, "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertIn("TSHIRT-BLK-M", saved["items"])

    def test_missing_configuration_exits_two(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            code = cli.main(["products", "--state", self.state_path])
        self.assertEqual(code, cli.EXIT_USAGE)

    def test_partial_failure_exits_one(self) -> None:
        code = self.run_cli(
            ["products", "--state", self.state_path],
            FakeShopify(products=fixture_products()),
            FakeERP(fail_on="create_item"),
        )
        self.assertEqual(code, cli.EXIT_PARTIAL)

    def test_order_status_is_passed_to_shopify(self) -> None:
        shopify = FakeShopify(orders=[])
        self.run_cli(["orders", "--status", "closed", "--state", self.state_path], shopify, FakeERP())
        self.assertEqual(shopify.order_status, "closed")


class ConfigOutputTests(unittest.TestCase):
    def test_print_config_hides_secrets(self) -> None:
        out = io.StringIO()
        with mock.patch.dict(os.environ, ENV, clear=True):
            with contextlib.redirect_stdout(out):
                code = cli.main(["--print-config", "products"])
        self.assertEqual(code, cli.EXIT_OK)
        text = out.getvalue()
        self.assertIn('"shopify_token": "***"', text)
        self.assertNotIn("shpat_secret", text)

    def test_config_file_is_used_when_the_environment_is_empty(self) -> None:
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"shopify_shop": "demo", "shopify_token": "from-file"}, handle)
            with mock.patch.dict(os.environ, {}, clear=True):
                with contextlib.redirect_stdout(out):
                    code = cli.main(["--config", path, "--print-config", "products"])
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("demo.myshopify.com", out.getvalue())
        self.assertNotIn("from-file", out.getvalue())


class NewOptionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.directory.name, "state.json")
        self.env = dict(ENV)
        self.env["ERPNEXT_URL"] = "https://erp.example.com"
        self.env["ERPNEXT_TOKEN"] = "erp-secret"

    def tearDown(self) -> None:
        self.directory.cleanup()

    def run_cli(self, argv, shopify, erp=None):
        erp = erp or FakeERP()
        with mock.patch.dict(os.environ, self.env, clear=True):
            with mock.patch.object(cli, "make_shopify_client", lambda config: shopify):
                with mock.patch.object(cli, "make_erp_client", lambda config: erp):
                    return cli.main(argv)

    def print_config(self, argv):
        out = io.StringIO()
        with mock.patch.dict(os.environ, ENV, clear=True):
            with contextlib.redirect_stdout(out):
                code = cli.main(["--print-config"] + argv)
        return code, json.loads(out.getvalue())["config"]

    def test_the_api_defaults_to_rest_and_can_be_graphql(self) -> None:
        _, rest = self.print_config(["products"])
        self.assertEqual(rest["shopify_api"], "rest")
        _, graphql = self.print_config(["--api", "graphql", "products"])
        self.assertEqual(graphql["shopify_api"], "graphql")

    def test_the_api_option_also_works_after_the_subcommand(self) -> None:
        _, config = self.print_config(["products", "--api", "graphql"])
        self.assertEqual(config["shopify_api"], "graphql")

    def test_flat_items_is_a_switch(self) -> None:
        _, config = self.print_config(["products", "--flat-items"])
        self.assertTrue(config["erpnext_flat_items"])

    def test_the_warehouse_comes_from_the_environment(self) -> None:
        with mock.patch.dict(
            os.environ, dict(ENV, ERPNEXT_STOCK_WAREHOUSE="Finished Goods"), clear=True
        ):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(["--print-config", "products"])
        self.assertEqual(
            json.loads(out.getvalue())["config"]["erpnext_stock_warehouse"], "Finished Goods"
        )

    def test_products_sync_variants_by_default(self) -> None:
        erp = FakeERP()
        code = self.run_cli(
            ["products", "--state", self.state_path],
            FakeShopify(products=fixture_variant_products()),
            erp,
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("classic-tee-8100", erp.items)
        self.assertEqual(len(erp.items), 5)

    def test_flat_items_restores_the_old_mapping(self) -> None:
        erp = FakeERP()
        code = self.run_cli(
            ["products", "--flat-items", "--state", self.state_path],
            FakeShopify(products=fixture_variant_products()),
            erp,
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(list(erp.items), ["TEE-BLK-M"])

    def test_stock_is_off_unless_asked_for(self) -> None:
        erp = FakeERP()
        self.run_cli(
            ["products", "--state", self.state_path],
            FakeShopify(products=fixture_variant_products()),
            erp,
        )
        self.assertEqual(erp.stock_entries, [])
        self.assertEqual(erp.calls_of("get_bin_qty"), [])

    def test_stock_posts_entries_when_asked(self) -> None:
        erp = FakeERP()
        code = self.run_cli(
            ["products", "--stock", "--state", self.state_path],
            FakeShopify(products=fixture_variant_products()),
            erp,
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(len(erp.stock_entries), 3)
        self.assertEqual(erp.submitted, [])

    def test_stock_submit_submits_the_entries(self) -> None:
        erp = FakeERP()
        code = self.run_cli(
            ["products", "--stock", "--stock-submit", "--state", self.state_path],
            FakeShopify(products=fixture_variant_products()),
            erp,
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(len(erp.submitted), 3)

    def test_stock_submit_without_stock_is_a_usage_error(self) -> None:
        code = self.run_cli(
            ["products", "--stock-submit", "--state", self.state_path],
            FakeShopify(products=[]),
        )
        self.assertEqual(code, cli.EXIT_USAGE)

    def test_the_warehouse_option_reaches_the_stock_entry(self) -> None:
        erp = FakeERP()
        self.run_cli(
            ["products", "--stock", "--warehouse", "Shop Floor", "--state", self.state_path],
            FakeShopify(products=fixture_variant_products()),
            erp,
        )
        self.assertEqual(erp.calls_of("get_bin_qty")[0], "TEE-BLK-M@Shop Floor")

    def test_tax_account_reaches_the_sales_order(self) -> None:
        erp = FakeERP()
        code = self.run_cli(
            ["orders", "--tax-account", "VAT - NC", "--state", self.state_path],
            FakeShopify(orders=fixture_taxed_orders()),
            erp,
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(len(erp.sales_orders[0]["taxes"]), 2)

    def test_no_tax_rows_without_the_option(self) -> None:
        erp = FakeERP()
        self.run_cli(
            ["orders", "--state", self.state_path],
            FakeShopify(orders=fixture_taxed_orders()),
            erp,
        )
        self.assertNotIn("taxes", erp.sales_orders[0])

    def test_the_graphql_client_is_built_from_the_config(self) -> None:
        config = Config(shopify_shop="demo.myshopify.com", shopify_token="t", shopify_api="graphql")
        self.assertIsInstance(cli.make_shopify_client(config), ShopifyGraphQLClient)

    def test_a_failed_stock_entry_is_a_partial_failure(self) -> None:
        code = self.run_cli(
            ["products", "--stock", "--state", self.state_path],
            FakeShopify(products=fixture_variant_products()),
            FakeERP(fail_on="create_stock_entry"),
        )
        self.assertEqual(code, cli.EXIT_PARTIAL)


if __name__ == "__main__":
    unittest.main()
