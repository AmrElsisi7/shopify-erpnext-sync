"""Shopify variants -> ERPNext Item Variants.

ERPNext has two ways to hold a product with options:

* one flat Item, which is what version 0.1 did (first variant wins), and
* an Item **template** with ``has_variants = 1`` plus one Item per variant that
  points back at it with ``variant_of`` and carries the option values in its
  ``attributes`` child table.

This module turns a Shopify product into the second shape, and it stays pure:
Shopify JSON in, ERPNext documents out, so the whole thing is testable offline.

The rules, in one place:

* A product is mapped as a template when it has at least two variants **and** at
  least one real option (Shopify calls the single-option placeholder ``Title``
  and its value ``Default Title``; those are ignored).
* Everything else keeps the flat behaviour of 0.1, so a shop with one-variant
  products sees exactly the same Items as before.
* ``--flat-items`` forces the old behaviour for every product.
* The template item code is ``<title-slug>-<product id>``; a variant item code
  is its SKU, or ``<template>-<VALUE>-<VALUE>`` when the variant has none.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import mapping

#: Option names Shopify uses for "this product has no real options".
PLACEHOLDER_OPTION_NAMES = frozenset({"title", "default title", "default"})

MAX_ITEM_NAME = 140


@dataclass(frozen=True)
class Option:
    """One Shopify product option, for example ``Color: Black, White``."""

    name: str
    values: Tuple[str, ...] = ()


@dataclass
class ProductPlan:
    """Everything one Shopify product turns into."""

    product_id: Any = None
    mode: str = "flat"  # "flat" or "variant"
    template: Optional[Dict[str, Any]] = None
    items: List[Dict[str, Any]] = field(default_factory=list)
    #: Shopify variant id for each entry in ``items``, aligned by position.
    variant_ids: List[Any] = field(default_factory=list)
    attributes: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def item_codes(self) -> List[str]:
        return [str(item.get("item_code") or "") for item in self.items]

    @property
    def documents(self) -> List[Dict[str, Any]]:
        """Template first, then variants: the order ERPNext needs."""
        documents: List[Dict[str, Any]] = []
        if self.template is not None:
            documents.append(self.template)
        documents.extend(self.items)
        return documents


# -- options and attributes ---------------------------------------------
def product_options(product: Dict[str, Any]) -> List[Option]:
    """Read ``product["options"]`` in the shapes REST and GraphQL produce."""
    options: List[Option] = []
    for raw in product.get("options") or []:
        if isinstance(raw, str):
            name, values = raw, ()
        elif isinstance(raw, dict):
            name = raw.get("name")
            values = raw.get("values") or ()
        else:
            continue
        name = str(name or "").strip()
        if not name or name.lower() in PLACEHOLDER_OPTION_NAMES:
            continue
        clean: List[str] = []
        for value in values:
            text = str(value or "").strip()
            if text and text not in clean:
                clean.append(text)
        if clean:
            options.append(Option(name=name, values=tuple(clean)))
    return options


def variant_attributes(
    product: Dict[str, Any],
    variant: Dict[str, Any],
) -> List[Tuple[str, str]]:
    """The ``(attribute, value)`` pairs of one variant, in option order.

    Handles the GraphQL shape (``selected_options``) and the REST shape
    (``option1``/``option2``/``option3``, positional against the product
    options). Empty values are dropped.
    """
    options = product_options(product)
    by_name: Dict[str, str] = {}

    selected = variant.get("selected_options") or variant.get("selectedOptions") or []
    if isinstance(selected, list):
        for entry in selected:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            value = str(entry.get("value") or "").strip()
            if name and value:
                by_name[name.lower()] = value

    if not by_name:
        for index, option in enumerate(options, start=1):
            value = str(variant.get("option%d" % index) or "").strip()
            if value:
                by_name[option.name.lower()] = value

    pairs: List[Tuple[str, str]] = []
    for option in options:
        value = by_name.get(option.name.lower(), "")
        if value:
            pairs.append((option.name, value))
    return pairs


def has_real_options(product: Dict[str, Any]) -> bool:
    return bool(product_options(product))


def is_variant_product(product: Dict[str, Any]) -> bool:
    """True when the product deserves a template and one item per variant."""
    variants = product.get("variants") or []
    if len(variants) < 2:
        return False
    if not has_real_options(product):
        return False
    return any(variant_attributes(product, variant) for variant in variants)


# -- item codes and names ------------------------------------------------
def template_item_code(product: Dict[str, Any]) -> str:
    """``<title-slug>-<product id>``, the item code of the template Item."""
    slug = mapping.slugify(product.get("title") or product.get("handle") or "product")
    product_id = product.get("id")
    if product_id:
        return "%s-%s" % (slug, product_id)
    return slug


def _attribute_code(pairs: Sequence[Tuple[str, str]]) -> str:
    parts = [mapping.slugify(value, fallback="v").upper() for _, value in pairs]
    return "-".join(parts)


def variant_item_code(
    product: Dict[str, Any],
    variant: Dict[str, Any],
    template_code: str,
    pairs: Sequence[Tuple[str, str]],
) -> str:
    """The variant's SKU when it has one, otherwise a code built from its values."""
    sku = mapping.variant_sku(variant)
    if sku:
        return sku
    code = _attribute_code(pairs)
    if code:
        return "%s-%s" % (template_code, code)
    variant_id = variant.get("id")
    if variant_id:
        return "%s-%s" % (template_code, variant_id)
    return ""


def variant_item_name(
    product: Dict[str, Any],
    variant: Dict[str, Any],
    pairs: Sequence[Tuple[str, str]],
) -> str:
    title = str(product.get("title") or "").strip()
    values = [value for _, value in pairs]
    if values:
        name = "%s - %s" % (title, " / ".join(values)) if title else " / ".join(values)
    else:
        name = title or str(variant.get("title") or "").strip()
    return name[:MAX_ITEM_NAME] or "item"


def _item_group(product: Dict[str, Any], item_group: str, use_product_type: bool) -> str:
    if use_product_type:
        return str(product.get("product_type") or "").strip() or item_group
    return item_group


def _common_fields(
    product: Dict[str, Any],
    item_group: str,
    uom: str,
    use_product_type: bool,
) -> Dict[str, Any]:
    return {
        "item_group": _item_group(product, item_group, use_product_type),
        "stock_uom": uom,
        "is_stock_item": 1,
        "disabled": 0 if str(product.get("status") or "active").lower() == "active" else 1,
    }


# -- documents -----------------------------------------------------------
def template_document(
    product: Dict[str, Any],
    item_group: str = mapping.DEFAULT_ITEM_GROUP,
    uom: str = mapping.DEFAULT_UOM,
    set_brand: bool = False,
    use_product_type: bool = False,
) -> Dict[str, Any]:
    """The ERPNext Item that holds the options, not the stock."""
    code = template_item_code(product)
    document: Dict[str, Any] = {
        "doctype": "Item",
        "item_code": code,
        "item_name": (str(product.get("title") or code).strip() or code)[:MAX_ITEM_NAME],
        "has_variants": 1,
        "variant_based_on": "Item Attribute",
        "attributes": [
            {
                "attribute": option.name,
                "attribute_values": ", ".join(option.values),
            }
            for option in product_options(product)
        ],
    }
    document.update(_common_fields(product, item_group, uom, use_product_type))

    description = str(product.get("body_html") or "").strip()
    if description:
        document["description"] = description
    if set_brand:
        vendor = str(product.get("vendor") or "").strip()
        if vendor:
            document["brand"] = vendor
    return document


def variant_document(
    product: Dict[str, Any],
    variant: Dict[str, Any],
    template_code: str,
    pairs: Sequence[Tuple[str, str]],
    item_group: str = mapping.DEFAULT_ITEM_GROUP,
    uom: str = mapping.DEFAULT_UOM,
    use_product_type: bool = False,
) -> Dict[str, Any]:
    """One Item per Shopify variant, tied to the template with ``variant_of``."""
    code = variant_item_code(product, variant, template_code, pairs)
    document: Dict[str, Any] = {
        "doctype": "Item",
        "item_code": code,
        "item_name": variant_item_name(product, variant, pairs),
        "variant_of": template_code,
        "attributes": [
            {"attribute": name, "attribute_value": value} for name, value in pairs
        ],
    }
    document.update(_common_fields(product, item_group, uom, use_product_type))

    rate = mapping.to_float(variant.get("price"))
    if rate is not None:
        document["standard_rate"] = rate

    barcode = str(variant.get("barcode") or "").strip()
    if barcode:
        document["barcode"] = barcode

    description = str(product.get("body_html") or "").strip()
    if description:
        document["description"] = description

    weight = mapping.weight_in_kg(variant.get("weight"), variant.get("weight_unit"))
    if weight is not None:
        document["weight_per_unit"] = weight
        document["weight_uom"] = "Kg"
    return document


def attribute_specs(product: Dict[str, Any]) -> List[Dict[str, Any]]:
    """``[{"name": "Color", "values": [...]}, ...]`` for the Item Attributes.

    The values are the union of what the variants actually use, in option order,
    which is what the ERPNext Item Attribute record has to contain.
    """
    specs: List[Dict[str, Any]] = []
    for option in product_options(product):
        values: List[str] = []
        for variant in product.get("variants") or []:
            for name, value in variant_attributes(product, variant):
                if name == option.name and value not in values:
                    values.append(value)
        for value in option.values:
            if value not in values:
                values.append(value)
        if values:
            specs.append({"name": option.name, "values": values})
    return specs


# -- the planner ---------------------------------------------------------
def plan_product(
    product: Dict[str, Any],
    item_group: str = mapping.DEFAULT_ITEM_GROUP,
    uom: str = mapping.DEFAULT_UOM,
    set_brand: bool = False,
    use_product_type: bool = False,
    use_variants: bool = True,
) -> ProductPlan:
    """Turn one Shopify product into the ERPNext documents it should produce."""
    product_id = product.get("id")
    plan = ProductPlan(product_id=product_id)

    if not use_variants:
        return _flat_plan(product, plan, item_group, uom, set_brand, use_product_type)

    variants = product.get("variants") or []
    if not variants:
        return _flat_plan(product, plan, item_group, uom, set_brand, use_product_type)

    if not is_variant_product(product):
        if len(variants) >= 2 and not has_real_options(product):
            plan.warnings.append(
                "product %s has %d variants but no usable options, "
                "mapping the first variant only (add options in Shopify to get "
                "one ERPNext item per variant)" % (product_id, len(variants))
            )
        return _flat_plan(product, plan, item_group, uom, set_brand, use_product_type)

    plan.mode = "variant"
    code = template_item_code(product)
    plan.template = template_document(
        product,
        item_group=item_group,
        uom=uom,
        set_brand=set_brand,
        use_product_type=use_product_type,
    )
    plan.attributes = attribute_specs(product)

    for variant in variants:
        pairs = variant_attributes(product, variant)
        if not pairs:
            plan.warnings.append(
                "product %s: variant %s has no option values, skipped"
                % (product_id, variant.get("id"))
            )
            continue
        document = variant_document(
            product,
            variant,
            code,
            pairs,
            item_group=item_group,
            uom=uom,
            use_product_type=use_product_type,
        )
        if not document["item_code"]:
            plan.warnings.append(
                "product %s: variant %s has no SKU and no usable values, skipped"
                % (product_id, variant.get("id"))
            )
            continue
        plan.items.append(document)
        plan.variant_ids.append(variant.get("id"))

    if not plan.items:
        plan.warnings.append(
            "product %s: no variant could be mapped, the template is left empty" % product_id
        )
    return plan


def _flat_plan(
    product: Dict[str, Any],
    plan: ProductPlan,
    item_group: str,
    uom: str,
    set_brand: bool,
    use_product_type: bool,
) -> ProductPlan:
    plan.mode = "flat"
    sku = mapping.product_sku(product)
    if not sku:
        plan.warnings.append(
            "product %s has no SKU and no id, skipped" % product.get("id")
        )
        return plan
    plan.items = [
        mapping.map_product_to_item(
            product,
            item_group=item_group,
            uom=uom,
            set_brand=set_brand,
            use_product_type=use_product_type,
        )
    ]
    variants = product.get("variants") or []
    plan.variant_ids = [variants[0].get("id") if variants else None]
    return plan


# -- stock ---------------------------------------------------------------
def stock_targets(
    product: Dict[str, Any],
    use_variants: bool = True,
) -> List[Tuple[str, Optional[float], Optional[float]]]:
    """``[(item_code, inventory_quantity, price), ...]`` for the stock push.

    In variant mode that is every variant; in flat mode it is the single item
    0.1 would have created, using its first variant's quantity.
    """
    variants = product.get("variants") or []
    if not variants:
        return []

    if use_variants and is_variant_product(product):
        code = template_item_code(product)
        targets: List[Tuple[str, Optional[float], Optional[float]]] = []
        for variant in variants:
            pairs = variant_attributes(product, variant)
            item_code = variant_item_code(product, variant, code, pairs)
            if item_code:
                targets.append(
                    (
                        item_code,
                        mapping.to_float(variant.get("inventory_quantity")),
                        mapping.to_float(variant.get("price")),
                    )
                )
        return targets

    sku = mapping.product_sku(product)
    if not sku:
        return []
    first = variants[0]
    return [(sku, mapping.to_float(first.get("inventory_quantity")), mapping.to_float(first.get("price")))]
