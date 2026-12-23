"""Show what the sync would send, using recorded Shopify responses.

No credentials, no network: this is the dry run you can show to anyone.

    python3 examples/offline_demo.py products     # flat, one item per product
    python3 examples/offline_demo.py variants     # template + one item per variant
    python3 examples/offline_demo.py orders       # sales order, no tax rows
    python3 examples/offline_demo.py taxes        # sales order with tax rows
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from shopify_erpnext_sync import mapping  # noqa: E402
from shopify_erpnext_sync.sync import sync_orders, sync_products  # noqa: E402

FIXTURES = os.path.join(ROOT, "fixtures")

WHAT = {
    "products": "shopify_products.json",
    "variants": "shopify_products_variants.json",
    "orders": "shopify_orders.json",
    "taxes": "shopify_orders_taxed.json",
}


def load(name: str):
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as handle:
        return json.load(handle)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Dry run against recorded Shopify JSON.")
    parser.add_argument("what", choices=sorted(WHAT), help="which records to map")
    parser.add_argument("--shipping-item", default="", help="ERPNext item code for shipping lines")
    parser.add_argument(
        "--tax-account",
        default="VAT - NC",
        help="ERPNext Account Head for tax rows (used by the 'taxes' demo)",
    )
    parser.add_argument(
        "--flat",
        action="store_true",
        help="map products as version 0.1 did: one item per product",
    )
    args = parser.parse_args(argv)

    if args.what in ("products", "variants"):
        summary = sync_products(
            load(WHAT[args.what])["products"],
            dry_run=True,
            use_variants=args.what == "variants" and not args.flat,
        )
    else:
        summary = sync_orders(
            load(WHAT[args.what])["orders"],
            dry_run=True,
            shipping_item=args.shipping_item,
            delivery_days=mapping.DEFAULT_DELIVERY_DAYS,
            tax_account=args.tax_account if args.what == "taxes" else "",
        )

    for line in summary.lines(args.what, dry_run=True):
        print(line, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
