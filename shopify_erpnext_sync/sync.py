"""Orchestration: read Shopify records, map them, write them to ERPNext.

The functions here take plain iterables of Shopify JSON, so tests can feed
recorded fixtures and a fake ERPNext client instead of talking to the network.

Three pieces of work live here:

* ``sync_products`` - products as Items: an Item template plus variant Items
  (the 0.2 default) or one flat Item per product (``--flat-items``);
* ``sync_orders`` - orders as Sales Orders, with tax rows when a tax account is
  configured;
* ``sync_stock`` - the optional stock push, which only runs behind ``--stock``.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import mapping, stock, variants
from .state import State

log = logging.getLogger(__name__)

#: Save the state file every N records so an interrupted run keeps its progress.
SAVE_EVERY = 25

Emit = Callable[[Dict[str, Any], str], None]


@dataclass
class SyncSummary:
    """What one run did."""

    planned: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    submitted: int = 0
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    @property
    def written(self) -> int:
        return self.created + self.updated

    def lines(self, label: str, dry_run: bool = False) -> List[str]:
        if dry_run:
            first = "%s: %d record(s) planned (dry run, nothing sent)" % (label, self.planned)
        else:
            first = "%s: %d created, %d updated" % (label, self.created, self.updated)
        lines = [first]
        if self.submitted:
            lines.append("%s: %d submitted" % (label, self.submitted))
        if self.skipped:
            lines.append("%s: %d skipped" % (label, self.skipped))
        if self.failed:
            lines.append("%s: %d failed" % (label, self.failed))
        if self.warnings:
            lines.append("%s: %d warning(s)" % (label, len(self.warnings)))
        return lines


def emit_payload(payload: Dict[str, Any], target: str, stream=None) -> None:
    """Default dry-run printer: the exact JSON body plus where it would go."""
    if stream is None:
        print(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False))
    else:
        stream.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _write_out(out: Optional[Emit], payload: Dict[str, Any], target: str) -> None:
    log.info("dry run: would %s", target)
    if out is None:
        emit_payload(payload, target)
    else:
        out(payload, target)


def _maybe_save(state: Optional[State], counter: int) -> None:
    if state is None:
        return
    if counter and counter % SAVE_EVERY == 0:
        state.save()


def _upsert_item(erp: Any, document: Dict[str, Any], state: Optional[State]) -> Tuple[str, str]:
    """Create or update one Item. Returns ``(erpnext name, "created"|"updated")``."""
    code = str(document.get("item_code") or "")
    name = (state.item_name(code) if state is not None else None) or erp.find_item(code)
    if name:
        erp.update_item(document, name)
        return name, "updated"
    return erp.create_item(document), "created"


def sync_products(
    products: Iterable[Dict[str, Any]],
    erp: Any = None,
    state: Optional[State] = None,
    dry_run: bool = False,
    item_group: str = mapping.DEFAULT_ITEM_GROUP,
    uom: str = mapping.DEFAULT_UOM,
    set_brand: bool = False,
    use_product_type: bool = False,
    out: Optional[Emit] = None,
    use_variants: bool = True,
    create_attributes: bool = True,
) -> SyncSummary:
    """Upsert every Shopify product as ERPNext Items.

    With ``use_variants`` (the 0.2 default) a product with real options becomes
    an Item template plus one Item per variant.  A product with a single variant
    keeps producing a single flat Item, exactly as in 0.1.
    """
    summary = SyncSummary()
    counter = 0

    for product in products:
        counter += 1
        try:
            plan = variants.plan_product(
                product,
                item_group=item_group,
                uom=uom,
                set_brand=set_brand,
                use_product_type=use_product_type,
                use_variants=use_variants,
            )
            for warning in plan.warnings:
                summary.warnings.append(warning)
                log.warning(warning)

            if not plan.documents:
                summary.skipped += 1
                continue

            if dry_run:
                if plan.template is not None:
                    _write_out(
                        out,
                        plan.template,
                        "POST /api/resource/Item (item_code=%s, template)"
                        % plan.template["item_code"],
                    )
                    summary.planned += 1
                for item in plan.items:
                    _write_out(
                        out,
                        item,
                        "POST /api/resource/Item (item_code=%s)" % item["item_code"],
                    )
                    summary.planned += 1
                continue

            for attribute in plan.attributes:
                if create_attributes:
                    result = erp.ensure_item_attribute(attribute["name"], attribute["values"])
                    if result.get("created"):
                        log.info("created Item Attribute %s", result.get("name"))
                    elif result.get("added"):
                        log.info(
                            "Item Attribute %s: added %s",
                            result.get("name"),
                            ", ".join(result["added"]),
                        )

            if plan.template is not None:
                _, outcome = _upsert_item(erp, plan.template, state=None)
                setattr(summary, outcome, getattr(summary, outcome) + 1)
                log.info("template item %s %s", plan.template["item_code"], outcome)

            for index, item in enumerate(plan.items):
                name, outcome = _upsert_item(erp, item, state)
                setattr(summary, outcome, getattr(summary, outcome) + 1)
                if state is not None:
                    variant_id = (
                        plan.variant_ids[index] if index < len(plan.variant_ids) else None
                    )
                    state.set_item(
                        item["item_code"],
                        name,
                        product_id=product.get("id"),
                        variant_id=variant_id,
                    )
                    if variant_id not in (None, ""):
                        state.set_variant(variant_id, item["item_code"])
            _maybe_save(state, counter)
        except Exception as exc:  # one bad product must not stop the run
            summary.failed += 1
            message = "product %s: %s" % (product.get("id"), exc)
            summary.errors.append(message)
            log.error(message)

    if state is not None:
        state.save()
    return summary


def sync_orders(
    orders: Iterable[Dict[str, Any]],
    erp: Any = None,
    state: Optional[State] = None,
    dry_run: bool = False,
    company: str = "",
    shipping_item: str = "",
    delivery_days: int = mapping.DEFAULT_DELIVERY_DAYS,
    out: Optional[Emit] = None,
    today: Optional[_dt.date] = None,
    tax_account: str = "",
    tax_accounts: Optional[Dict[str, str]] = None,
) -> SyncSummary:
    """Upsert every Shopify order as an ERPNext Sales Order, keyed on order name."""
    summary = SyncSummary()
    counter = 0
    variant_codes = state.variant_item_codes() if state is not None else {}

    for order in orders:
        counter += 1
        key = mapping.order_key(order)
        try:
            if not key:
                summary.skipped += 1
                message = "order without a name or id skipped"
                summary.warnings.append(message)
                log.warning(message)
                continue

            known = state.order_name(key) if state is not None else None
            if known and not dry_run:
                summary.skipped += 1
                log.info("order %s already synced as %s, skipped", key, known)
                continue

            if dry_run:
                document, warnings = mapping.map_order_to_sales_order(
                    order,
                    customer=mapping.customer_reference(order),
                    company=company,
                    shipping_item=shipping_item,
                    delivery_days=delivery_days,
                    today=today,
                    item_code_by_variant_id=variant_codes,
                    tax_account=tax_account,
                    tax_accounts=tax_accounts,
                )
                summary.warnings.extend(warnings)
                for warning in warnings:
                    log.warning(warning)
                if not document.get("items"):
                    summary.skipped += 1
                    continue
                _write_out(out, document, "POST /api/resource/Sales Order (po_no=%s)" % key)
                summary.planned += 1
                continue

            customer = erp.ensure_customer(order)
            document, warnings = mapping.map_order_to_sales_order(
                order,
                customer=customer,
                company=company,
                shipping_item=shipping_item,
                delivery_days=delivery_days,
                today=today,
                item_code_by_variant_id=variant_codes,
                tax_account=tax_account,
                tax_accounts=tax_accounts,
            )
            summary.warnings.extend(warnings)
            for warning in warnings:
                log.warning(warning)
            if not document.get("items"):
                summary.skipped += 1
                log.warning("order %s has no usable lines, skipped", key)
                continue

            name = known or erp.find_sales_order(key)
            if name:
                erp.update_sales_order(document, name)
                summary.updated += 1
            else:
                name = erp.create_sales_order(document)
                summary.created += 1
            if state is not None:
                state.set_order(key, name, order_id=order.get("id"))
            _maybe_save(state, counter)
        except Exception as exc:
            summary.failed += 1
            message = "order %s: %s" % (key or "?", exc)
            summary.errors.append(message)
            log.error(message)

    if state is not None:
        state.save()
    return summary


def sync_stock(
    products: Iterable[Dict[str, Any]],
    erp: Any = None,
    dry_run: bool = False,
    warehouse: str = stock.DEFAULT_WAREHOUSE,
    submit: bool = False,
    company: str = "",
    out: Optional[Emit] = None,
    today: Optional[_dt.date] = None,
    use_variants: bool = True,
) -> SyncSummary:
    """Post the difference between Shopify and ERPNext stock as Stock Entries.

    Only called when ``--stock`` is passed.  Items that already agree are
    skipped.  A dry run prints the Stock Entries it would create and assumes
    ERPNext holds nothing, because a dry run does not talk to ERPNext at all;
    the remarks of the printed document say so.
    """
    summary = SyncSummary()

    for product in products:
        try:
            for item_code, shopify_qty, rate in variants.stock_targets(
                product, use_variants=use_variants
            ):
                if shopify_qty is None:
                    summary.skipped += 1
                    message = (
                        "stock: %s has no inventory_quantity in Shopify, skipped" % item_code
                    )
                    summary.warnings.append(message)
                    log.warning(message)
                    continue

                erpnext_qty = 0.0
                if not dry_run and erp is not None:
                    erpnext_qty = erp.get_bin_qty(item_code, warehouse)

                move = stock.StockMove(
                    item_code=item_code,
                    shopify_qty=float(shopify_qty),
                    erpnext_qty=erpnext_qty,
                    rate=rate,
                )
                if move.in_sync:
                    summary.skipped += 1
                    log.info("%s", stock.describe(move))
                    continue

                reference = "dry run, ERPNext quantity assumed 0" if dry_run else ""
                document = stock.stock_entry_document(
                    move,
                    warehouse=warehouse,
                    company=company,
                    posting_date=today,
                    reference=reference,
                )
                log.info("%s", stock.describe(move))

                if dry_run:
                    _write_out(
                        out,
                        document,
                        "POST /api/resource/Stock Entry (%s %s %s)"
                        % (move.direction, item_code, move.quantity),
                    )
                    summary.planned += 1
                    continue

                name = erp.create_stock_entry(document)
                summary.created += 1
                if submit:
                    erp.submit_doc("Stock Entry", name)
                    summary.submitted += 1
                    log.info("submitted Stock Entry %s", name)
                else:
                    log.info("Stock Entry %s created as a draft", name)
        except Exception as exc:
            summary.failed += 1
            message = "stock %s: %s" % (product.get("id"), exc)
            summary.errors.append(message)
            log.error(message)

    return summary
