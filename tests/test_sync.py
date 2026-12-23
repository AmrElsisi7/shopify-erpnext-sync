"""Sync behaviour: dry run, idempotency, and one bad record not stopping a run."""

from __future__ import annotations

import datetime as _dt
import os
import tempfile
import unittest

from shopify_erpnext_sync.state import State
from shopify_erpnext_sync.sync import sync_orders, sync_products, sync_stock
from tests.fakes import (
    ExplodingERP,
    FakeERP,
    fixture_orders,
    fixture_products,
    fixture_taxed_orders,
    fixture_variant_products,
)


class ProductSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.directory.name, "state.json")

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_dry_run_prints_payloads_and_never_calls_erpnext(self) -> None:
        printed = []
        summary = sync_products(
            fixture_products(),
            erp=ExplodingERP(),
            state=State.load(""),
            dry_run=True,
            out=lambda payload, target: printed.append((payload, target)),
        )
        self.assertEqual(summary.planned, 2)
        self.assertEqual(summary.created, 0)
        self.assertEqual(summary.updated, 0)
        self.assertEqual(len(printed), 2)
        self.assertEqual(printed[0][0]["item_code"], "TSHIRT-BLK-M")
        self.assertIn("POST /api/resource/Item", printed[0][1])

    def test_dry_run_leaves_the_state_file_untouched(self) -> None:
        state = State.load(self.state_path)
        sync_products(fixture_products(), erp=ExplodingERP(), state=state, dry_run=True,
                      out=lambda payload, target: None)
        self.assertFalse(os.path.exists(self.state_path))
        self.assertEqual(state.counts()["items"], 0)

    def test_first_run_creates_items(self) -> None:
        erp = FakeERP()
        state = State.load(self.state_path)
        summary = sync_products(fixture_products(), erp=erp, state=state)
        self.assertEqual(summary.created, 2)
        self.assertEqual(summary.updated, 0)
        self.assertEqual(summary.failed, 0)
        self.assertEqual(sorted(erp.items), ["TSHIRT-BLK-M", "stainless-steel-bottle-8002"])

    def test_second_run_updates_instead_of_creating(self) -> None:
        erp = FakeERP()
        state = State.load(self.state_path)
        sync_products(fixture_products(), erp=erp, state=state)
        second = sync_products(fixture_products(), erp=erp, state=State.load(self.state_path))
        self.assertEqual(second.created, 0)
        self.assertEqual(second.updated, 2)
        self.assertEqual(len(erp.items), 2)

    def test_state_file_remembers_the_mapping(self) -> None:
        erp = FakeERP()
        sync_products(fixture_products(), erp=erp, state=State.load(self.state_path))
        saved = State.load(self.state_path)
        self.assertEqual(saved.item_name("TSHIRT-BLK-M"), "TSHIRT-BLK-M")
        self.assertEqual(saved.data["items"]["TSHIRT-BLK-M"]["product_id"], 8001)

    def test_existing_erpnext_item_is_updated(self) -> None:
        erp = FakeERP(existing_items={"TSHIRT-BLK-M": "TSHIRT-BLK-M"})
        summary = sync_products(fixture_products()[:1], erp=erp, state=State.load(self.state_path))
        self.assertEqual(summary.updated, 1)
        self.assertEqual(summary.created, 0)
        self.assertEqual(erp.calls_of("update_item"), ["TSHIRT-BLK-M"])

    def test_product_without_any_key_is_skipped(self) -> None:
        summary = sync_products([{"title": "no id", "variants": []}], erp=FakeERP(), state=None)
        self.assertEqual(summary.skipped, 1)
        self.assertEqual(summary.created, 0)
        self.assertEqual(len(summary.warnings), 1)

    def test_one_failure_does_not_stop_the_run(self) -> None:
        erp = FakeERP(fail_on="create_item")
        summary = sync_products(fixture_products(), erp=erp, state=None)
        self.assertEqual(summary.failed, 2)
        self.assertEqual(summary.created, 0)
        self.assertEqual(len(summary.errors), 2)

    def test_summary_lines_read_well(self) -> None:
        erp = FakeERP()
        summary = sync_products(fixture_products(), erp=erp, state=None)
        self.assertEqual(summary.lines("products")[0], "products: 2 created, 0 updated")
        dry = sync_products(fixture_products(), erp=None, state=None, dry_run=True,
                            out=lambda payload, target: None)
        self.assertIn("dry run", dry.lines("products", dry_run=True)[0])


class OrderSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.directory.name, "state.json")
        self.today = _dt.date(2026, 12, 23)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_dry_run_prints_sales_order_and_never_calls_erpnext(self) -> None:
        printed = []
        summary = sync_orders(
            fixture_orders(),
            erp=ExplodingERP(),
            state=State.load(""),
            dry_run=True,
            out=lambda payload, target: printed.append((payload, target)),
            today=self.today,
        )
        self.assertEqual(summary.planned, 1)
        self.assertEqual(summary.skipped, 1)  # the gift-card order has no SKU
        document = printed[0][0]
        self.assertEqual(document["doctype"], "Sales Order")
        self.assertEqual(document["po_no"], "#1001")
        self.assertEqual(document["customer"], "Mona Hassan")
        self.assertEqual(len(document["items"]), 2)
        self.assertIn("Sales Order", printed[0][1])

    def test_order_without_usable_lines_is_skipped(self) -> None:
        summary = sync_orders(fixture_orders()[1:], erp=ExplodingERP(), state=None, dry_run=True,
                              out=lambda payload, target: None, today=self.today)
        self.assertEqual(summary.skipped, 1)
        self.assertEqual(summary.planned, 0)
        self.assertTrue(any("no SKU" in warning for warning in summary.warnings))

    def test_create_then_skip_on_rerun(self) -> None:
        erp = FakeERP()
        state = State.load(self.state_path)
        first = sync_orders(fixture_orders()[:1], erp=erp, state=state, today=self.today)
        self.assertEqual(first.created, 1)
        self.assertEqual(erp.orders, {"#1001": "SAL-ORD-2026-00001"})

        second = sync_orders(fixture_orders()[:1], erp=erp, state=State.load(self.state_path),
                             today=self.today)
        self.assertEqual(second.created, 0)
        self.assertEqual(second.updated, 0)
        self.assertEqual(second.skipped, 1)
        self.assertEqual(len(erp.orders), 1)

    def test_customer_is_created_before_the_order(self) -> None:
        erp = FakeERP()
        sync_orders(fixture_orders()[:1], erp=erp, state=None, today=self.today)
        names = [name for name, _ in erp.calls]
        self.assertIn("ensure_customer", names)
        self.assertLess(names.index("ensure_customer"), names.index("create_sales_order"))

    def test_existing_sales_order_is_updated(self) -> None:
        erp = FakeERP(existing_orders={"#1001": "SAL-ORD-2026-00007"})
        summary = sync_orders(fixture_orders()[:1], erp=erp, state=None, today=self.today)
        self.assertEqual(summary.updated, 1)
        self.assertEqual(erp.calls_of("update_sales_order"), ["SAL-ORD-2026-00007"])

    def test_failure_is_counted_and_reported(self) -> None:
        erp = FakeERP(fail_on="create_sales_order")
        summary = sync_orders(fixture_orders()[:1], erp=erp, state=None, today=self.today)
        self.assertEqual(summary.failed, 1)
        self.assertEqual(len(summary.errors), 1)

    def test_company_and_shipping_item_are_passed_through(self) -> None:
        printed = []
        sync_orders(
            fixture_orders()[:1],
            erp=None,
            state=None,
            dry_run=True,
            company="Nile Trading",
            shipping_item="SHIP-FEE",
            out=lambda payload, target: printed.append(payload),
            today=self.today,
        )
        document = printed[0]
        self.assertEqual(document["company"], "Nile Trading")
        self.assertEqual(len(document["items"]), 3)


class VariantSyncTests(unittest.TestCase):
    """The 0.2 default: a template item plus one item per variant."""

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.directory.name, "state.json")
        self.products = fixture_variant_products()

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_one_product_becomes_a_template_and_four_variants(self) -> None:
        erp = FakeERP()
        summary = sync_products(self.products, erp=erp, state=State.load(self.state_path))
        self.assertEqual(summary.created, 5)
        self.assertEqual(summary.failed, 0)
        self.assertEqual(
            sorted(erp.items),
            [
                "TEE-BLK-L",
                "TEE-BLK-M",
                "TEE-WHT-L",
                "classic-tee-8100",
                "classic-tee-8100-WHITE-M",
            ],
        )

    def test_item_attributes_are_created_first(self) -> None:
        erp = FakeERP()
        sync_products(self.products, erp=erp, state=State.load(self.state_path))
        self.assertEqual(erp.calls_of("ensure_item_attribute"), ["Color", "Size"])
        self.assertEqual(erp.attributes["Color"], ["Black", "White"])
        self.assertEqual(erp.attributes["Size"], ["M", "L"])
        names = [name for name, _ in erp.calls]
        self.assertLess(names.index("ensure_item_attribute"), names.index("create_item"))

    def test_attribute_creation_can_be_turned_off(self) -> None:
        erp = FakeERP()
        sync_products(self.products, erp=erp, state=None, create_attributes=False)
        self.assertEqual(erp.calls_of("ensure_item_attribute"), [])

    def test_the_second_run_updates_instead_of_creating(self) -> None:
        erp = FakeERP()
        sync_products(self.products, erp=erp, state=State.load(self.state_path))
        second = sync_products(self.products, erp=erp, state=State.load(self.state_path))
        self.assertEqual(second.created, 0)
        self.assertEqual(second.updated, 5)

    def test_the_state_file_remembers_variant_ids(self) -> None:
        sync_products(self.products, erp=FakeERP(), state=State.load(self.state_path))
        saved = State.load(self.state_path)
        self.assertEqual(saved.variant_item("91003"), "classic-tee-8100-WHITE-M")
        self.assertEqual(saved.variant_item_codes()["91001"], "TEE-BLK-M")

    def test_flat_mode_creates_a_single_item(self) -> None:
        erp = FakeERP()
        summary = sync_products(self.products, erp=erp, state=None, use_variants=False)
        self.assertEqual(summary.created, 1)
        self.assertEqual(list(erp.items), ["TEE-BLK-M"])
        self.assertEqual(erp.calls_of("ensure_item_attribute"), [])

    def test_dry_run_prints_the_template_and_every_variant(self) -> None:
        printed = []
        summary = sync_products(
            self.products,
            erp=ExplodingERP(),
            state=State.load(""),
            dry_run=True,
            out=lambda payload, target: printed.append((payload, target)),
        )
        self.assertEqual(summary.planned, 5)
        self.assertEqual(len(printed), 5)
        self.assertIn("template", printed[0][1])
        self.assertEqual(printed[0][0]["has_variants"], 1)

    def test_a_single_variant_product_is_unchanged(self) -> None:
        erp = FakeERP()
        summary = sync_products(fixture_products(), erp=erp, state=None)
        self.assertEqual(summary.created, 2)
        self.assertEqual(sorted(erp.items), ["TSHIRT-BLK-M", "stainless-steel-bottle-8002"])


class OrderTaxSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.directory.name, "state.json")
        self.today = _dt.date(2026, 12, 23)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_tax_rows_reach_the_written_document(self) -> None:
        erp = FakeERP()
        summary = sync_orders(
            fixture_taxed_orders(),
            erp=erp,
            state=None,
            today=self.today,
            tax_account="VAT - NC",
        )
        self.assertEqual(summary.created, 1)
        document = erp.sales_orders[0]
        self.assertEqual(len(document["taxes"]), 2)
        self.assertEqual(document["taxes"][0]["account_head"], "VAT - NC")

    def test_without_a_tax_account_the_document_has_no_tax_rows(self) -> None:
        erp = FakeERP()
        summary = sync_orders(fixture_taxed_orders(), erp=erp, state=None, today=self.today)
        self.assertNotIn("taxes", erp.sales_orders[0])
        self.assertEqual(len(summary.warnings), 1)

    def test_a_line_without_a_sku_is_matched_by_variant_id(self) -> None:
        order = {
            "name": "#2001",
            "email": "nour@example.com",
            "created_at": "2026-12-06T10:00:00+02:00",
            "currency": "EGP",
            "customer": {"first_name": "Nour", "last_name": "Ali"},
            "line_items": [
                {
                    "id": 1,
                    "title": "Classic Tee",
                    "name": "Classic Tee - White / M",
                    "sku": "",
                    "variant_id": 91003,
                    "quantity": 1,
                    "price": "209.00",
                }
            ],
        }
        state = State.load(self.state_path)
        state.set_variant(91003, "classic-tee-8100-WHITE-M")
        state.save()

        erp = FakeERP()
        summary = sync_orders(
            [order], erp=erp, state=State.load(self.state_path), today=self.today
        )
        self.assertEqual(summary.created, 1)
        self.assertEqual(
            erp.sales_orders[0]["items"][0]["item_code"], "classic-tee-8100-WHITE-M"
        )


class StockSyncWiringTests(unittest.TestCase):
    def test_the_stock_push_follows_the_variant_mapping(self) -> None:
        erp = FakeERP()
        summary = sync_stock(fixture_variant_products(), erp=erp, today=_dt.date(2026, 12, 23))
        self.assertEqual(summary.created, 3)
        self.assertEqual(erp.calls_of("get_bin_qty")[0], "TEE-BLK-M@Stores")


if __name__ == "__main__":
    unittest.main()
