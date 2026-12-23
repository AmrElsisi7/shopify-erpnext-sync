"""The state file is what keeps a rerun from duplicating records."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from shopify_erpnext_sync.state import State, StateError


class StateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.directory.name, "state.json")

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_missing_file_starts_empty(self) -> None:
        state = State.load(self.path)
        self.assertEqual(state.counts(), {"items": 0, "sales_orders": 0, "variants": 0})
        self.assertIsNone(state.item_name("NOPE"))

    def test_roundtrip(self) -> None:
        state = State.load(self.path)
        state.set_item("SKU-1", "SKU-1", product_id=8001)
        state.set_order("#1001", "SAL-ORD-2026-00001", order_id=5001)
        self.assertTrue(state.save())
        self.assertTrue(os.path.exists(self.path))

        again = State.load(self.path)
        self.assertEqual(again.item_name("SKU-1"), "SKU-1")
        self.assertEqual(again.order_name("#1001"), "SAL-ORD-2026-00001")
        self.assertEqual(again.data["items"]["SKU-1"]["product_id"], 8001)

    def test_save_is_skipped_when_nothing_changed(self) -> None:
        state = State.load(self.path)
        self.assertFalse(state.save())
        self.assertFalse(os.path.exists(self.path))

    def test_no_temporary_file_is_left_behind(self) -> None:
        state = State.load(self.path)
        state.set_item("SKU-1", "SKU-1")
        state.save()
        self.assertEqual(sorted(os.listdir(self.directory.name)), ["state.json"])

    def test_written_file_is_valid_json(self) -> None:
        state = State.load(self.path)
        state.set_item("SKU-1", "SKU-1")
        state.save()
        with open(self.path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["version"], 1)
        self.assertIn("items", data)
        self.assertIn("sales_orders", data)

    def test_corrupt_file_raises_a_clear_error(self) -> None:
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        with self.assertRaises(StateError) as raised:
            State.load(self.path)
        self.assertIn("not valid JSON", str(raised.exception))

    def test_unknown_version_is_refused(self) -> None:
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"version": 99, "items": {}, "sales_orders": {}}, handle)
        with self.assertRaises(StateError):
            State.load(self.path)

    def test_empty_path_disables_persistence(self) -> None:
        state = State.load("")
        state.set_item("SKU-1", "SKU-1")
        self.assertFalse(state.save())

    def test_variant_ids_are_remembered(self) -> None:
        state = State.load(self.path)
        state.set_variant(91001, "TEE-BLK-M", product_id=8100)
        state.save()
        again = State.load(self.path)
        self.assertEqual(again.variant_item("91001"), "TEE-BLK-M")
        self.assertEqual(again.variant_item_codes(), {"91001": "TEE-BLK-M"})
        self.assertEqual(again.data["variants"]["91001"]["product_id"], 8100)

    def test_an_unknown_variant_has_no_item(self) -> None:
        self.assertIsNone(State.load(self.path).variant_item("nope"))
        self.assertEqual(State.load(self.path).variant_item_codes(), {})

    def test_a_state_file_from_v01_still_loads(self) -> None:
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "items": {"SKU-1": {"erpnext_name": "SKU-1"}}, "sales_orders": {}}, handle)
        state = State.load(self.path)
        self.assertEqual(state.item_name("SKU-1"), "SKU-1")
        self.assertEqual(state.variant_item_codes(), {})

    def test_missing_parent_directory_is_created(self) -> None:
        nested = os.path.join(self.directory.name, "a", "b", "state.json")
        state = State.load(nested)
        state.set_item("SKU-1", "SKU-1")
        self.assertTrue(state.save())
        self.assertTrue(os.path.exists(nested))


if __name__ == "__main__":
    unittest.main()
