"""Orchestration: read Shopify records, map them, write them to ERPNext.

The two functions here are the whole sync.  They take plain iterables of
Shopify JSON, so tests can feed recorded fixtures and a fake ERPNext client
instead of talking to the network.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional

from . import mapping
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
) -> SyncSummary:
    """Upsert every Shopify product as an ERPNext Item, keyed on SKU."""
    summary = SyncSummary()
    counter = 0

    for product in products:
        counter += 1
        try:
            sku = mapping.product_sku(product)
            if not sku:
                summary.skipped += 1
                message = "product %s has no SKU and no id, skipped" % product.get("id")
                summary.warnings.append(message)
                log.warning(message)
                continue

            item = mapping.map_product_to_item(
                product,
                item_group=item_group,
                uom=uom,
                set_brand=set_brand,
                use_product_type=use_product_type,
            )

            if dry_run:
                _write_out(out, item, "POST /api/resource/Item (item_code=%s)" % sku)
                summary.planned += 1
                continue

            name = (state.item_name(sku) if state is not None else None) or erp.find_item(sku)
            if name:
                erp.update_item(item, name)
                summary.updated += 1
            else:
                name = erp.create_item(item)
                summary.created += 1
            if state is not None:
                state.set_item(sku, name, product_id=product.get("id"))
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
) -> SyncSummary:
    """Upsert every Shopify order as an ERPNext Sales Order, keyed on order name."""
    summary = SyncSummary()
    counter = 0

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
