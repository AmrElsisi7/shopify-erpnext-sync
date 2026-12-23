"""Configuration from environment variables and a JSON file."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from shopify_erpnext_sync.config import Config, ConfigError, normalize_shop_domain

ENV = {
    "SHOPIFY_SHOP": "demo",
    "SHOPIFY_TOKEN": "shpat_secret",
    "ERPNEXT_URL": "https://erp.example.com",
    "ERPNEXT_TOKEN": "erp-secret",
}


class DomainTests(unittest.TestCase):
    def test_bare_name_gets_myshopify_domain(self) -> None:
        self.assertEqual(normalize_shop_domain("demo"), "demo.myshopify.com")

    def test_full_url_is_reduced_to_the_host(self) -> None:
        self.assertEqual(
            normalize_shop_domain("https://demo.myshopify.com/admin"),
            "demo.myshopify.com",
        )

    def test_empty_stays_empty(self) -> None:
        self.assertEqual(normalize_shop_domain(""), "")


class ConfigTests(unittest.TestCase):
    def test_values_come_from_the_environment(self) -> None:
        config = Config.from_sources(environ=ENV)
        self.assertEqual(config.shopify_shop, "demo.myshopify.com")
        self.assertEqual(config.shopify_token, "shpat_secret")
        self.assertEqual(config.erpnext_url, "https://erp.example.com")
        self.assertEqual(config.sources["shopify_shop"], "env:SHOPIFY_SHOP")

    def test_defaults(self) -> None:
        config = Config.from_sources(environ=ENV)
        self.assertEqual(config.shopify_api_version, "2024-10")
        self.assertEqual(config.erpnext_item_group, "Products")
        self.assertEqual(config.state_file, "sync-state.json")
        self.assertFalse(config.dry_run)
        self.assertFalse(config.erpnext_set_brand)

    def test_config_file_overrides_the_environment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"shopify_shop": "other", "ERPNEXT_ITEM_GROUP": "Shop"}, handle)
            config = Config.from_sources(path, environ=ENV)
        self.assertEqual(config.shopify_shop, "other.myshopify.com")
        self.assertEqual(config.erpnext_item_group, "Shop")
        self.assertEqual(config.sources["erpnext_item_group"], "file:%s" % path)

    def test_boolean_and_integer_fields_are_parsed(self) -> None:
        config = Config.from_sources(
            environ={
                "SHOPIFY_SHOP": "demo",
                "SHOPIFY_TOKEN": "t",
                "ERPNEXT_SET_BRAND": "yes",
                "SYNC_DRY_RUN": "true",
                "SYNC_TIMEOUT": "12",
            }
        )
        self.assertTrue(config.erpnext_set_brand)
        self.assertTrue(config.dry_run)
        self.assertEqual(config.request_timeout, 12)

    def test_bad_timeout_falls_back_to_the_default(self) -> None:
        config = Config.from_sources(environ={"SYNC_TIMEOUT": "soon"})
        self.assertEqual(config.request_timeout, 30)

    def test_missing_values_are_listed_by_environment_variable(self) -> None:
        config = Config.from_sources(environ={})
        missing = config.missing(need_erpnext=True)
        self.assertIn("SHOPIFY_SHOP", missing.values())
        self.assertIn("SHOPIFY_TOKEN", missing.values())
        self.assertIn("ERPNEXT_URL", missing.values())
        with self.assertRaises(ConfigError) as raised:
            config.validate()
        self.assertIn("SHOPIFY_SHOP", str(raised.exception))

    def test_dry_run_does_not_need_erpnext(self) -> None:
        config = Config.from_sources(environ={"SHOPIFY_SHOP": "demo", "SHOPIFY_TOKEN": "t"})
        config.validate(need_erpnext=False)

    def test_api_key_and_secret_are_an_alternative_to_a_token(self) -> None:
        config = Config.from_sources(
            environ={
                "SHOPIFY_SHOP": "demo",
                "SHOPIFY_TOKEN": "t",
                "ERPNEXT_URL": "https://erp.example.com",
                "ERPNEXT_API_KEY": "key",
                "ERPNEXT_API_SECRET": "secret",
            }
        )
        config.validate(need_erpnext=True)
        self.assertEqual(config.missing(need_erpnext=True), {})

    def test_half_an_api_key_pair_is_not_enough(self) -> None:
        config = Config.from_sources(
            environ={
                "SHOPIFY_SHOP": "demo",
                "SHOPIFY_TOKEN": "t",
                "ERPNEXT_URL": "https://erp.example.com",
                "ERPNEXT_API_KEY": "key",
            }
        )
        self.assertIn("erpnext_token", config.missing(need_erpnext=True))

    def test_redacted_hides_secrets(self) -> None:
        config = Config.from_sources(environ=ENV)
        redacted = config.redacted()
        self.assertEqual(redacted["shopify_token"], "***")
        self.assertEqual(redacted["erpnext_token"], "***")
        self.assertNotIn("shpat_secret", json.dumps(redacted))

    def test_missing_config_file_raises(self) -> None:
        with self.assertRaises(ConfigError):
            Config.from_sources("/nonexistent/config.json", environ=ENV)

    def test_invalid_config_file_raises(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{oops")
            with self.assertRaises(ConfigError):
                Config.from_sources(path, environ=ENV)

    def test_unknown_keys_in_the_file_are_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"something_else": 1, "shopify_shop": "demo"}, handle)
            config = Config.from_sources(path, environ=ENV)
        self.assertEqual(config.shopify_shop, "demo.myshopify.com")


if __name__ == "__main__":
    unittest.main()
