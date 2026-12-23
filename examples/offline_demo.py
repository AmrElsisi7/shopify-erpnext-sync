"""Show what the sync would send, using a recorded Shopify response.

No credentials, no network: this is the dry run you can show to anyone.

    python3 examples/offline_demo.py products
    python3 examples/offline_demo.py orders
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


def load(name: str):
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as handle:
        return json.load(handle)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Dry run against recorded Shopify JSON.")
    parser.add_argument("what", choices=["products", "orders"], help="which records to map")
    parser.add_argument("--shipping-item", default="", help="ERPNext item code for shipping lines")
    args = parser.parse_args(argv)

    if args.what == "products":
        summary = sync_products(load("shopify_products.json")["products"], dry_run=True)
    else:
        summary = sync_orders(
            load("shopify_orders.json")["orders"],
            dry_run=True,
            shipping_item=args.shipping_item,
            delivery_days=mapping.DEFAULT_DELIVERY_DAYS,
        )

    for line in summary.lines(args.what, dry_run=True):
        print(line, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
