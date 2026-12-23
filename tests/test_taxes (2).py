"""Tax mapping: Shopify tax lines -> ERPNext Sales Taxes and Charges rows."""

from __future__ import annotations

import unittest

from shopify_erpnext_sync import mapping, taxes
from tests.fakes import fixture_orders, fixture_taxed_orders

ACCOUNT = "VAT - NC"


def order(**overrides):
    base = fixture_taxed_orders()[0]
    base.update(overrides)
    return base


class EnabledTests(unittest.TestCase):
    def test_no_account_means_tax_mapping_is_off(self) -> None:
        self.assertFalse(taxes.taxes_enabled())
        self.assertFalse(taxes.taxes_enabled("", {}))

    def test_one_default_account_is_enough(self) -> None:
        self.assertTrue(taxes.taxes_enabled(ACCOUNT))

    def test_a_title_map_is_enough(self) -> None:
        self.assertTrue(taxes.taxes_enabled("", {"VAT": ACCOUNT}))


class AccountLookupTests(unittest.TestCase):
    def test_the_title_map_wins(self) -> None:
        self.assertEqual(
            taxes.account_for("VAT", ACCOUNT, {"vat": "VAT 14% - NC"}), "VAT 14% - NC"
        )

    def test_the_default_account_is_the_fallback(self) -> None:
        self.assertEqual(taxes.account_for("Shipping tax", ACCOUNT, {"VAT": "X"}), ACCOUNT)

    def test_no_account_at_all(self) -> None:
        self.assertIsNone(taxes.account_for("VAT", "", {}))


class RowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rows, self.warnings = taxes.map_tax_lines(
            order(), tax_account=ACCOUNT, net_total=697.0
        )

    def test_one_row_per_tax_line(self) -> None:
        self.assertEqual(len(self.rows), 2)
        self.assertEqual(self.warnings, [])

    def test_row_shape(self) -> None:
        row = self.rows[0]
        self.assertEqual(row["charge_type"], "Actual")
        self.assertEqual(row["account_head"], ACCOUNT)
        self.assertEqual(row["category"], "Total")
        self.assertEqual(row["add_deduct_tax"], "Add")
        self.assertEqual(row["tax_amount"], 50.0)
        self.assertEqual(row["rate"], 14.0)

    def test_description_carries_the_title_and_the_rate(self) -> None:
        self.assertEqual(self.rows[0]["description"], "VAT (14%)")
        self.assertEqual(self.rows[1]["description"], "Shipping tax (20%)")

    def test_totals_are_cumulative(self) -> None:
        self.assertEqual(self.rows[0]["total"], 747.0)
        self.assertEqual(self.rows[1]["total"], 757.0)

    def test_per_title_accounts_are_used(self) -> None:
        rows, _ = taxes.map_tax_lines(
            order(),
            tax_account=ACCOUNT,
            tax_accounts={"Shipping tax": "Shipping Tax - NC"},
            net_total=697.0,
        )
        self.assertEqual(rows[0]["account_head"], ACCOUNT)
        self.assertEqual(rows[1]["account_head"], "Shipping Tax - NC")

    def test_a_title_without_an_account_is_skipped_with_a_warning(self) -> None:
        rows, warnings = taxes.map_tax_lines(
            order(), tax_account="", tax_accounts={"VAT": ACCOUNT}, net_total=697.0
        )
        self.assertEqual(len(rows), 1)
        self.assertTrue(any("Shipping tax" in warning for warning in warnings))

    def test_a_zero_tax_line_is_ignored(self) -> None:
        rows, warnings = taxes.map_tax_lines(
            order(tax_lines=[{"title": "VAT", "rate": 0.0, "price": "0.00"}]),
            tax_account=ACCOUNT,
            net_total=697.0,
        )
        self.assertEqual(rows, [])
        self.assertEqual(warnings, [])

    def test_a_rate_that_is_not_a_number_is_omitted(self) -> None:
        rows, _ = taxes.map_tax_lines(
            order(tax_lines=[{"title": "VAT", "price": "50.00"}]),
            tax_account=ACCOUNT,
            net_total=697.0,
        )
        self.assertNotIn("rate", rows[0])
        self.assertEqual(rows[0]["description"], "VAT")


class DefaultBehaviourTests(unittest.TestCase):
    def test_tax_lines_without_an_account_are_skipped_with_a_warning(self) -> None:
        rows, warnings = taxes.map_tax_lines(order(), net_total=697.0)
        self.assertEqual(rows, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("no ERPNext tax account", warnings[0])

    def test_no_tax_reported_means_no_rows(self) -> None:
        rows, warnings = taxes.map_tax_lines(
            fixture_orders()[0], tax_account=ACCOUNT, net_total=697.0
        )
        self.assertEqual(rows, [])
        self.assertEqual(warnings, [])

    def test_no_tax_reported_is_written_into_the_remarks(self) -> None:
        self.assertEqual(
            taxes.remark_for(fixture_orders()[0], tax_account=ACCOUNT),
            taxes.NO_TAX_REMARK,
        )

    def test_no_remark_when_tax_mapping_is_off(self) -> None:
        self.assertEqual(taxes.remark_for(fixture_orders()[0]), "")

    def test_included_taxes_are_not_posted_as_rows(self) -> None:
        rows, warnings = taxes.map_tax_lines(
            order(taxes_included=True), tax_account=ACCOUNT, net_total=697.0
        )
        self.assertEqual(rows, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("included in prices", warnings[0])

    def test_included_taxes_get_no_no_tax_remark(self) -> None:
        self.assertEqual(
            taxes.remark_for(order(taxes_included=True), tax_account=ACCOUNT), ""
        )


class HelpersTests(unittest.TestCase):
    def test_tax_amount_reads_the_rest_shape(self) -> None:
        self.assertEqual(taxes.tax_amount({"price": "10.50"}), 10.5)

    def test_tax_amount_reads_the_graphql_shape(self) -> None:
        self.assertEqual(
            taxes.tax_amount({"priceSet": {"shopMoney": {"amount": "10.50"}}}), 10.5
        )

    def test_tax_amount_gives_none_when_missing(self) -> None:
        self.assertIsNone(taxes.tax_amount({}))

    def test_tax_percent_converts_a_fraction(self) -> None:
        self.assertEqual(taxes.tax_percent({"rate": 0.075}), 7.5)

    def test_tax_percent_gives_none_for_garbage(self) -> None:
        self.assertIsNone(taxes.tax_percent({"rate": "vat"}))

    def test_taxes_included_reads_a_string(self) -> None:
        self.assertTrue(taxes.taxes_included({"taxes_included": "true"}))
        self.assertFalse(taxes.taxes_included({}))

    def test_summary_reads_like_a_log_line(self) -> None:
        self.assertEqual(taxes.summary(order()), "VAT 50.0, Shipping tax 10.0")


class SalesOrderIntegrationTests(unittest.TestCase):
    def test_tax_rows_land_on_the_sales_order(self) -> None:
        document, warnings = mapping.map_order_to_sales_order(
            order(),
            customer="Sara Adel",
            tax_account=ACCOUNT,
            today=None,
        )
        self.assertEqual(warnings, [])
        self.assertEqual(len(document["taxes"]), 2)
        self.assertEqual(document["taxes"][0]["account_head"], ACCOUNT)
        self.assertIn("tax VAT 50.0", document["remarks"])

    def test_no_tax_rows_without_an_account(self) -> None:
        document, warnings = mapping.map_order_to_sales_order(order(), customer="Sara Adel")
        self.assertNotIn("taxes", document)
        self.assertEqual(len(warnings), 1)

    def test_the_no_tax_remark_lands_on_the_document(self) -> None:
        document, _ = mapping.map_order_to_sales_order(
            fixture_orders()[0], customer="Mona Hassan", tax_account=ACCOUNT
        )
        self.assertIn(taxes.NO_TAX_REMARK, document["remarks"])
        self.assertNotIn("taxes", document)

    def test_tax_rows_sit_on_top_of_the_posted_lines(self) -> None:
        document, _ = mapping.map_order_to_sales_order(
            order(), customer="Sara Adel", shipping_item="SHIPPING", tax_account=ACCOUNT
        )
        self.assertEqual(mapping.items_net_total(document["items"]), 747.0)
        self.assertEqual(document["taxes"][0]["total"], 797.0)
        self.assertEqual(document["taxes"][1]["total"], 807.0)


if __name__ == "__main__":
    unittest.main()
