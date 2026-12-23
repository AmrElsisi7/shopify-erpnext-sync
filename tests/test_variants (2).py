"""Variant mapping: one ERPNext Item template plus one Item per Shopify variant."""

from __future__ import annotations

import unittest

from shopify_erpnext_sync import mapping, variants
from tests.fakes import fixture_products, fixture_variant_products


class OptionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.product = fixture_variant_products()[0]

    def test_real_options_are_read(self) -> None:
        names = [option.name for option in variants.product_options(self.product)]
        self.assertEqual(names, ["Color", "Size"])

    def test_the_title_placeholder_is_ignored(self) -> None:
        product = {
            "id": 1,
            "title": "Mug",
            "options": [{"name": "Title", "values": ["Default Title"]}],
            "variants": [{"id": 2, "sku": "MUG"}],
        }
        self.assertEqual(variants.product_options(product), [])
        self.assertFalse(variants.has_real_options(product))

    def test_option_given_as_a_bare_string_is_skipped(self) -> None:
        product = {"id": 1, "options": ["Color"], "variants": [{"id": 2}]}
        self.assertEqual(variants.product_options(product), [])

    def test_attributes_come_from_option1_and_option2(self) -> None:
        variant = self.product["variants"][1]
        self.assertEqual(
            variants.variant_attributes(self.product, variant),
            [("Color", "Black"), ("Size", "L")],
        )

    def test_attributes_can_come_from_selected_options(self) -> None:
        product = {
            "id": 1,
            "options": [{"name": "Color", "values": ["Black", "White"]}],
            "variants": [
                {
                    "id": 2,
                    "sku": "X",
                    "selected_options": [{"name": "Color", "value": "White"}],
                }
            ],
        }
        self.assertEqual(
            variants.variant_attributes(product, product["variants"][0]),
            [("Color", "White")],
        )

    def test_missing_option_values_give_no_attributes(self) -> None:
        product = {"id": 1, "options": [{"name": "Color", "values": ["Black"]}]}
        self.assertEqual(variants.variant_attributes(product, {"id": 2}), [])


class VariantDetectionTests(unittest.TestCase):
    def test_a_product_with_options_and_two_variants_is_a_template(self) -> None:
        self.assertTrue(variants.is_variant_product(fixture_variant_products()[0]))

    def test_a_single_variant_product_stays_flat(self) -> None:
        self.assertFalse(variants.is_variant_product(fixture_products()[0]))

    def test_two_variants_without_options_stay_flat(self) -> None:
        product = {
            "id": 5,
            "title": "No options",
            "options": [{"name": "Title", "values": ["Default Title"]}],
            "variants": [{"id": 6, "sku": "A"}, {"id": 7, "sku": "B"}],
        }
        self.assertFalse(variants.is_variant_product(product))

    def test_a_product_without_variants_is_not_a_template(self) -> None:
        self.assertFalse(variants.is_variant_product({"id": 1, "options": []}))


class ItemCodeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.product = fixture_variant_products()[0]

    def test_template_code_is_slug_plus_product_id(self) -> None:
        self.assertEqual(variants.template_item_code(self.product), "classic-tee-8100")

    def test_template_code_without_an_id(self) -> None:
        self.assertEqual(variants.template_item_code({"title": "Plain Tee"}), "plain-tee")

    def test_variant_code_is_the_sku(self) -> None:
        variant = self.product["variants"][0]
        pairs = variants.variant_attributes(self.product, variant)
        self.assertEqual(
            variants.variant_item_code(self.product, variant, "classic-tee-8100", pairs),
            "TEE-BLK-M",
        )

    def test_variant_code_falls_back_to_the_attribute_values(self) -> None:
        variant = self.product["variants"][2]
        pairs = variants.variant_attributes(self.product, variant)
        self.assertEqual(
            variants.variant_item_code(self.product, variant, "classic-tee-8100", pairs),
            "classic-tee-8100-WHITE-M",
        )

    def test_variant_code_falls_back_to_the_variant_id(self) -> None:
        self.assertEqual(
            variants.variant_item_code({"id": 1}, {"id": 99}, "tmpl-1", []),
            "tmpl-1-99",
        )

    def test_variant_code_can_be_empty(self) -> None:
        self.assertEqual(variants.variant_item_code({"id": 1}, {}, "tmpl-1", []), "")

    def test_variant_item_name_joins_the_values(self) -> None:
        variant = self.product["variants"][0]
        pairs = variants.variant_attributes(self.product, variant)
        self.assertEqual(
            variants.variant_item_name(self.product, variant, pairs),
            "Classic Tee - Black / M",
        )

    def test_variant_item_name_is_cut_to_140_characters(self) -> None:
        product = {"id": 1, "title": "x" * 200}
        name = variants.variant_item_name(product, {}, [("Size", "M")])
        self.assertEqual(len(name), 140)


class TemplateDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.product = fixture_variant_products()[0]
        self.document = variants.template_document(self.product)

    def test_core_fields(self) -> None:
        self.assertEqual(self.document["doctype"], "Item")
        self.assertEqual(self.document["item_code"], "classic-tee-8100")
        self.assertEqual(self.document["item_name"], "Classic Tee")
        self.assertEqual(self.document["item_group"], "Products")
        self.assertEqual(self.document["stock_uom"], "Nos")
        self.assertEqual(self.document["is_stock_item"], 1)
        self.assertEqual(self.document["disabled"], 0)

    def test_template_flags(self) -> None:
        self.assertEqual(self.document["has_variants"], 1)
        self.assertEqual(self.document["variant_based_on"], "Item Attribute")

    def test_attributes_list_the_option_values(self) -> None:
        self.assertEqual(
            self.document["attributes"],
            [
                {"attribute": "Color", "attribute_values": "Black, White"},
                {"attribute": "Size", "attribute_values": "M, L"},
            ],
        )

    def test_description_and_brand_follow_the_flags(self) -> None:
        self.assertIn("Heavyweight", self.document["description"])
        self.assertNotIn("brand", self.document)
        with_brand = variants.template_document(self.product, set_brand=True)
        self.assertEqual(with_brand["brand"], "Cairo Threads")

    def test_product_type_can_set_the_item_group(self) -> None:
        document = variants.template_document(self.product, use_product_type=True)
        self.assertEqual(document["item_group"], "Apparel")

    def test_a_draft_product_gives_a_disabled_template(self) -> None:
        product = dict(self.product, status="draft")
        self.assertEqual(variants.template_document(product)["disabled"], 1)


class VariantDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.product = fixture_variant_products()[0]
        self.variant = self.product["variants"][0]
        self.pairs = variants.variant_attributes(self.product, self.variant)
        self.document = variants.variant_document(
            self.product, self.variant, "classic-tee-8100", self.pairs
        )

    def test_core_fields(self) -> None:
        self.assertEqual(self.document["doctype"], "Item")
        self.assertEqual(self.document["item_code"], "TEE-BLK-M")
        self.assertEqual(self.document["item_name"], "Classic Tee - Black / M")
        self.assertEqual(self.document["variant_of"], "classic-tee-8100")
        self.assertNotIn("has_variants", self.document)

    def test_attributes_are_single_values(self) -> None:
        self.assertEqual(
            self.document["attributes"],
            [
                {"attribute": "Color", "attribute_value": "Black"},
                {"attribute": "Size", "attribute_value": "M"},
            ],
        )

    def test_rate_barcode_and_weight(self) -> None:
        self.assertEqual(self.document["standard_rate"], 199.0)
        self.assertEqual(self.document["barcode"], "8900000000011")
        self.assertEqual(self.document["weight_per_unit"], 0.25)
        self.assertEqual(self.document["weight_uom"], "Kg")

    def test_empty_barcode_is_not_sent(self) -> None:
        variant = self.product["variants"][1]
        pairs = variants.variant_attributes(self.product, variant)
        document = variants.variant_document(
            self.product, variant, "classic-tee-8100", pairs
        )
        self.assertNotIn("barcode", document)


class AttributeSpecTests(unittest.TestCase):
    def test_values_are_the_union_of_what_the_variants_use(self) -> None:
        specs = variants.attribute_specs(fixture_variant_products()[0])
        self.assertEqual(specs[0], {"name": "Color", "values": ["Black", "White"]})
        self.assertEqual(specs[1], {"name": "Size", "values": ["M", "L"]})

    def test_a_value_only_one_variant_uses_is_included(self) -> None:
        product = {
            "id": 1,
            "title": "Hat",
            "options": [{"name": "Color", "values": ["Black", "Red"]}],
            "variants": [
                {"id": 2, "sku": "HAT-B", "option1": "Black"},
                {"id": 3, "sku": "HAT-R", "option1": "Red"},
            ],
        }
        self.assertEqual(
            variants.attribute_specs(product), [{"name": "Color", "values": ["Black", "Red"]}]
        )


class PlanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.product = fixture_variant_products()[0]

    def test_variant_mode_plans_a_template_and_every_variant(self) -> None:
        plan = variants.plan_product(self.product)
        self.assertEqual(plan.mode, "variant")
        self.assertIsNotNone(plan.template)
        self.assertEqual(
            plan.item_codes,
            ["TEE-BLK-M", "TEE-BLK-L", "classic-tee-8100-WHITE-M", "TEE-WHT-L"],
        )
        self.assertEqual(plan.variant_ids, [91001, 91002, 91003, 91004])
        self.assertEqual(plan.warnings, [])

    def test_documents_put_the_template_first(self) -> None:
        plan = variants.plan_product(self.product)
        self.assertEqual(plan.documents[0]["item_code"], "classic-tee-8100")
        self.assertEqual(len(plan.documents), 5)

    def test_attributes_are_part_of_the_plan(self) -> None:
        plan = variants.plan_product(self.product)
        self.assertEqual([spec["name"] for spec in plan.attributes], ["Color", "Size"])

    def test_flat_mode_keeps_the_old_behaviour(self) -> None:
        plan = variants.plan_product(self.product, use_variants=False)
        self.assertEqual(plan.mode, "flat")
        self.assertIsNone(plan.template)
        self.assertEqual(plan.item_codes, ["TEE-BLK-M"])

    def test_a_single_variant_product_is_flat_even_in_variant_mode(self) -> None:
        plan = variants.plan_product(fixture_products()[0])
        self.assertEqual(plan.mode, "flat")
        self.assertIsNone(plan.template)
        self.assertEqual(plan.item_codes, ["TSHIRT-BLK-M"])

    def test_many_variants_without_options_warn_and_stay_flat(self) -> None:
        product = {
            "id": 77,
            "title": "Mystery",
            "options": [{"name": "Title", "values": ["Default Title"]}],
            "variants": [{"id": 1, "sku": "A-1"}, {"id": 2, "sku": "A-2"}],
        }
        plan = variants.plan_product(product)
        self.assertEqual(plan.mode, "flat")
        self.assertEqual(plan.item_codes, ["A-1"])
        self.assertTrue(any("no usable options" in warning for warning in plan.warnings))

    def test_a_product_with_no_variants_and_no_sku_is_skipped(self) -> None:
        plan = variants.plan_product({"title": "nothing", "variants": []})
        self.assertEqual(plan.documents, [])
        self.assertEqual(len(plan.warnings), 1)
        self.assertIn("no SKU", plan.warnings[0])

    def test_a_variant_without_option_values_is_skipped(self) -> None:
        product = {
            "id": 9,
            "title": "Half filled",
            "options": [{"name": "Color", "values": ["Black", "White"]}],
            "variants": [
                {"id": 1, "sku": "H-1", "option1": "Black"},
                {"id": 2, "sku": "H-2"},
            ],
        }
        plan = variants.plan_product(product)
        self.assertEqual(plan.item_codes, ["H-1"])
        self.assertTrue(any("no option values" in warning for warning in plan.warnings))


class StockTargetTests(unittest.TestCase):
    def test_variant_mode_lists_every_variant(self) -> None:
        targets = variants.stock_targets(fixture_variant_products()[0])
        self.assertEqual(
            targets,
            [
                ("TEE-BLK-M", 12.0, 199.0),
                ("TEE-BLK-L", 4.0, 199.0),
                ("classic-tee-8100-WHITE-M", 0.0, 209.0),
                ("TEE-WHT-L", 7.0, 209.0),
            ],
        )

    def test_flat_mode_lists_the_single_item(self) -> None:
        self.assertEqual(
            variants.stock_targets(fixture_variant_products()[0], use_variants=False),
            [("TEE-BLK-M", 12.0, 199.0)],
        )

    def test_a_product_without_variants_has_no_targets(self) -> None:
        self.assertEqual(variants.stock_targets({"id": 1, "variants": []}), [])


class CompatibilityTests(unittest.TestCase):
    def test_the_flat_plan_is_the_v01_document(self) -> None:
        product = fixture_products()[0]
        plan = variants.plan_product(product, use_variants=False)
        self.assertEqual(plan.items[0], mapping.map_product_to_item(product))


if __name__ == "__main__":
    unittest.main()
