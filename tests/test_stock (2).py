"""The optional stock push: Shopify inventory_quantity -> ERPNext Stock Entries."""

from __future__ import annotations

import datetime as _dt
import unittest

from shopify_erpnext_sync import stock
from shopify_erpnext_sync.sync import sync_stock
from tests.fakes import FakeERP, fixture_products, fixture_variant_products

TODAY = _dt.date(2026, 12, 23)


def move(item_code="TEE-BLK-M", shopify_qty=12.0, erpnext_qty=5.0, rate=199.0):
    return stock.StockMove(
        item_code=item_code,
        shopify_qty=shopify_qty,
        erpnext_qty=erpnext_qty,
        rate=rate,
    )


class DeltaTests(unittest.TestCase):
    def test_delta_is_shopify_minus_erpnext(self) -> None:
        self.assertEqual(stock.stock_delta(12, 5), 7.0)
        self.assertEqual(stock.stock_delta(2, 9), -7.0)

    def test_garbage_counts_as_no_difference(self) -> None:
        self.assertEqual(stock.stock_delta(None, 5), 0.0)
        self.assertEqual(stock.stock_delta("many", 5), 0.0)


class MoveTests(unittest.TestCase):
    def test_more_in_shopify_means_a_receipt(self) -> None:
        item = move()
        self.assertEqual(item.direction, stock.RECEIPT)
        self.assertEqual(item.quantity, 7.0)
        self.assertFalse(item.in_sync)

    def test_less_in_shopify_means_an_issue(self) -> None:
        item = move(shopify_qty=2.0, erpnext_qty=5.0)
        self.assertEqual(item.direction, stock.ISSUE)
        self.assertEqual(item.quantity, 3.0)

    def test_equal_quantities_are_in_sync(self) -> None:
        item = move(shopify_qty=5.0, erpnext_qty=5.0)
        self.assertTrue(item.in_sync)
        self.assertEqual(item.direction, "")

    def test_describe_reads_like_a_log_line(self) -> None:
        self.assertIn("Material Receipt", stock.describe(move()))
        self.assertIn("in both systems", stock.describe(move(shopify_qty=5.0, erpnext_qty=5.0)))


class DocumentTests(unittest.TestCase):
    def test_receipt_document(self) -> None:
        document = stock.stock_entry_document(
            move(), warehouse="Stores", company="Nile Trading", posting_date=TODAY
        )
        self.assertEqual(document["doctype"], "Stock Entry")
        self.assertEqual(document["stock_entry_type"], "Material Receipt")
        self.assertEqual(document["purpose"], "Material Receipt")
        self.assertEqual(document["company"], "Nile Trading")
        self.assertEqual(document["posting_date"], "2026-12-23")
        line = document["items"][0]
        self.assertEqual(line["item_code"], "TEE-BLK-M")
        self.assertEqual(line["qty"], 7.0)
        self.assertEqual(line["t_warehouse"], "Stores")
        self.assertEqual(line["basic_rate"], 199.0)
        self.assertNotIn("s_warehouse", line)

    def test_issue_document(self) -> None:
        document = stock.stock_entry_document(
            move(shopify_qty=2.0, erpnext_qty=5.0), warehouse="Stores", posting_date=TODAY
        )
        self.assertEqual(document["stock_entry_type"], "Material Issue")
        line = document["items"][0]
        self.assertEqual(line["s_warehouse"], "Stores")
        self.assertEqual(line["qty"], 3.0)
        self.assertNotIn("basic_rate", line)
        self.assertNotIn("t_warehouse", line)

    def test_a_receipt_without_a_price_has_no_rate(self) -> None:
        document = stock.stock_entry_document(move(rate=None), posting_date=TODAY)
        self.assertNotIn("basic_rate", document["items"][0])

    def test_remarks_explain_the_difference(self) -> None:
        document = stock.stock_entry_document(move(), posting_date=TODAY)
        self.assertIn("Shopify inventory 12.0 -> ERPNext 5.0", document["remarks"])

    def test_no_document_when_nothing_changed(self) -> None:
        with self.assertRaises(ValueError):
            stock.stock_entry_document(move(shopify_qty=5.0, erpnext_qty=5.0))

    def test_a_warehouse_is_required(self) -> None:
        with self.assertRaises(ValueError):
            stock.stock_entry_document(move(), warehouse="")

    def test_company_is_optional(self) -> None:
        self.assertNotIn("company", stock.stock_entry_document(move(), posting_date=TODAY))


class SyncStockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.products = fixture_variant_products()

    def test_an_item_that_agrees_is_skipped(self) -> None:
        erp = FakeERP(bins={("TEE-BLK-M", "Stores"): 12.0})
        summary = sync_stock(self.products[:1], erp=erp, today=TODAY)
        # TEE-BLK-M (12) and the white M (0, nothing in ERPNext) already agree.
        self.assertEqual(summary.created, 2)
        self.assertEqual(summary.skipped, 2)
        self.assertEqual(erp.calls_of("create_stock_entry"), ["TEE-BLK-L", "TEE-WHT-L"])

    def test_a_receipt_uses_the_difference(self) -> None:
        erp = FakeERP(bins={("TEE-BLK-M", "Stores"): 5.0})
        sync_stock(self.products[:1], erp=erp, today=TODAY)
        name, document = erp.stock_entries[0]
        self.assertEqual(name, "STE-0001")
        self.assertEqual(document["items"][0]["qty"], 7.0)
        self.assertEqual(document["stock_entry_type"], "Material Receipt")

    def test_an_issue_uses_the_difference(self) -> None:
        erp = FakeERP(bins={("TEE-BLK-M", "Stores"): 20.0})
        sync_stock(self.products[:1], erp=erp, today=TODAY)
        _, document = erp.stock_entries[0]
        self.assertEqual(document["stock_entry_type"], "Material Issue")
        self.assertEqual(document["items"][0]["qty"], 8.0)

    def test_entries_are_drafts_unless_submit_is_asked_for(self) -> None:
        erp = FakeERP()
        summary = sync_stock(self.products[:1], erp=erp, today=TODAY)
        self.assertEqual(summary.submitted, 0)
        self.assertEqual(erp.submitted, [])

    def test_submit_is_opt_in(self) -> None:
        erp = FakeERP()
        summary = sync_stock(self.products[:1], erp=erp, submit=True, today=TODAY)
        self.assertEqual(summary.submitted, 3)
        self.assertEqual(erp.submitted[0], ("Stock Entry", "STE-0001"))

    def test_the_warehouse_is_passed_through(self) -> None:
        erp = FakeERP()
        sync_stock(self.products[:1], erp=erp, warehouse="Finished Goods", today=TODAY)
        self.assertEqual(erp.calls_of("get_bin_qty")[0], "TEE-BLK-M@Finished Goods")
        _, document = erp.stock_entries[0]
        self.assertEqual(document["items"][0]["t_warehouse"], "Finished Goods")

    def test_flat_mode_only_pushes_the_first_variant(self) -> None:
        erp = FakeERP()
        summary = sync_stock(self.products[:1], erp=erp, use_variants=False, today=TODAY)
        self.assertEqual(summary.created, 1)
        self.assertEqual(erp.calls_of("create_stock_entry"), ["TEE-BLK-M"])

    def test_dry_run_prints_and_never_touches_erpnext(self) -> None:
        printed = []
        summary = sync_stock(
            self.products[:1],
            erp=None,
            dry_run=True,
            out=lambda payload, target: printed.append((payload, target)),
            today=TODAY,
        )
        self.assertEqual(summary.planned, 3)
        self.assertEqual(summary.created, 0)
        self.assertIn("Stock Entry", printed[0][1])
        self.assertIn("assumed 0", printed[0][0]["remarks"])

    def test_a_product_without_a_quantity_warns(self) -> None:
        product = {
            "id": 1,
            "title": "No stock info",
            "variants": [{"id": 2, "sku": "NO-STOCK"}],
        }
        summary = sync_stock([product], erp=FakeERP(), today=TODAY)
        self.assertEqual(summary.skipped, 1)
        self.assertTrue(any("inventory_quantity" in warning for warning in summary.warnings))

    def test_one_failure_does_not_stop_the_run(self) -> None:
        erp = FakeERP(fail_on="create_stock_entry")
        summary = sync_stock(self.products[:1], erp=erp, today=TODAY)
        self.assertEqual(summary.failed, 1)
        self.assertEqual(len(summary.errors), 1)

    def test_a_single_variant_product_is_pushed_from_its_first_variant(self) -> None:
        erp = FakeERP()
        summary = sync_stock(fixture_products(), erp=erp, today=TODAY)
        # T-shirt has 12, the bottle 0 (and 0 in ERPNext, so it is in sync).
        self.assertEqual(summary.created, 1)
        self.assertEqual(erp.calls_of("create_stock_entry"), ["TSHIRT-BLK-M"])

    def test_summary_line_mentions_submissions(self) -> None:
        summary = sync_stock(self.products[:1], erp=FakeERP(), submit=True, today=TODAY)
        self.assertIn("3 submitted", " ".join(summary.lines("stock")))


if __name__ == "__main__":
    unittest.main()
