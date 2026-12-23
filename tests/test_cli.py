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
from tests.fakes import FakeERP, FakeShopify, fixture_orders, fixture_products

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


if __name__ == "__main__":
    unittest.main()
