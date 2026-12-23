"""Repository housekeeping: version, changelog, CI, templates, docs and demo.

These are cheap checks, but they catch the things that quietly rot: a version
bumped in one place only, a workflow that stops naming the Python versions the
README promises, a config example that drifts from the code.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import unittest

import shopify_erpnext_sync
from shopify_erpnext_sync.config import Config
from examples import offline_demo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts: str) -> str:
    with open(os.path.join(ROOT, *parts), "r", encoding="utf-8") as handle:
        return handle.read()


class VersionTests(unittest.TestCase):
    def test_the_package_version_is_0_2_0(self) -> None:
        self.assertEqual(shopify_erpnext_sync.__version__, "0.2.0")

    def test_the_changelog_has_that_version_with_a_real_date(self) -> None:
        changelog = read("CHANGELOG.md")
        match = re.search(r"^## \[0\.2\.0\] - (\d{4}-\d{2}-\d{2})$", changelog, re.MULTILINE)
        self.assertIsNotNone(match, "CHANGELOG.md has no '## [0.2.0] - YYYY-MM-DD' heading")
        self.assertNotIn("Unreleased", match.group(0))

    def test_the_changelog_keeps_the_old_version(self) -> None:
        self.assertIn("## [0.1.0]", read("CHANGELOG.md"))


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = read(".github", "workflows", "tests.yml")

    def test_the_workflow_runs_the_unit_tests(self) -> None:
        self.assertIn("python3 -m unittest", self.workflow)

    def test_the_python_versions_are_the_ones_the_readme_promises(self) -> None:
        for version in ('"3.9"', '"3.11"', '"3.12"'):
            self.assertIn(version, self.workflow)

    def test_it_runs_on_push_and_pull_request(self) -> None:
        self.assertIn("push:", self.workflow)
        self.assertIn("pull_request:", self.workflow)

    def test_it_checks_out_and_sets_up_python(self) -> None:
        self.assertIn("actions/checkout@", self.workflow)
        self.assertIn("actions/setup-python@", self.workflow)

    def test_it_runs_the_offline_demo(self) -> None:
        self.assertIn("examples/offline_demo.py", self.workflow)


class TemplateTests(unittest.TestCase):
    def test_there_is_an_issue_template(self) -> None:
        template = read(".github", "ISSUE_TEMPLATE", "bug_report.md")
        self.assertIn("name: Bug report", template)
        self.assertIn("labels: bug", template)

    def test_the_issue_template_asks_for_a_redacted_payload(self) -> None:
        template = read(".github", "ISSUE_TEMPLATE", "bug_report.md").lower()
        self.assertIn("placeholder", template)
        self.assertIn("token", template)

    def test_there_is_a_pull_request_template(self) -> None:
        template = read(".github", "pull_request_template.md")
        self.assertIn("python3 -m unittest", template)
        self.assertIn("CHANGELOG.md", template)


class SecurityFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.security = read("SECURITY.md")

    def test_it_says_where_to_report(self) -> None:
        self.assertIn("Report a vulnerability", self.security)

    def test_it_gives_a_plain_address_line(self) -> None:
        self.assertIn(
            "https://github.com/AmrElsisi7/shopify-erpnext-sync/security", self.security
        )

    def test_it_gives_a_plain_email_address(self) -> None:
        self.assertIn("123840873+AmrElsisi7@users.noreply.github.com", self.security)

    def test_it_says_what_to_keep_out_of_a_report(self) -> None:
        self.assertIn("token", self.security.lower())
        self.assertIn("redacted", self.security.lower())


class ReadmeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.readme = read("README.md")

    def test_the_badges_are_there(self) -> None:
        self.assertIn("actions/workflows/tests.yml/badge.svg", self.readme)
        self.assertIn("license-MIT", self.readme)
        self.assertIn("python-3.9", self.readme)

    def test_the_roadmap_section_is_there(self) -> None:
        self.assertIn("## Roadmap", self.readme)

    def test_the_readme_names_the_new_flags(self) -> None:
        for flag in ("--flat-items", "--stock", "--stock-submit", "--api graphql", "--tax-account"):
            self.assertIn(flag, self.readme)

    def test_the_readme_links_the_licence_and_the_field_mapping(self) -> None:
        self.assertIn("LICENSE", self.readme)
        self.assertIn("docs/field-mapping.md", self.readme)


class ConfigExampleTests(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "config.example.json"), "r", encoding="utf-8") as handle:
            self.example = json.load(handle)

    def test_every_key_is_a_real_setting(self) -> None:
        known = set(Config().as_dict())
        unknown = set(self.example) - known
        self.assertEqual(unknown, set(), "config.example.json has keys Config does not know")

    def test_the_new_settings_are_shown(self) -> None:
        for key in (
            "shopify_api",
            "erpnext_flat_items",
            "erpnext_stock_warehouse",
            "erpnext_tax_account",
            "erpnext_tax_accounts",
        ):
            self.assertIn(key, self.example)

    def test_the_example_loads_as_configuration(self) -> None:
        path = os.path.join(ROOT, "config.example.json")
        config = Config.from_sources(path, environ={})
        self.assertEqual(config.shopify_shop, "your-store.myshopify.com")
        self.assertEqual(config.shopify_api, "rest")


class DemoTests(unittest.TestCase):
    def run_demo(self, argv) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return offline_demo.main(argv)

    def test_products(self) -> None:
        self.assertEqual(self.run_demo(["products"]), 0)

    def test_variants(self) -> None:
        self.assertEqual(self.run_demo(["variants"]), 0)

    def test_orders(self) -> None:
        self.assertEqual(self.run_demo(["orders", "--shipping-item", "SHIPPING"]), 0)

    def test_taxes(self) -> None:
        self.assertEqual(self.run_demo(["taxes"]), 0)

    def test_the_demo_prints_a_template_for_variants(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            offline_demo.main(["variants"])
        self.assertIn('"has_variants": 1', out.getvalue())
        self.assertIn('"variant_of": "classic-tee-8100"', out.getvalue())


if __name__ == "__main__":
    unittest.main()
