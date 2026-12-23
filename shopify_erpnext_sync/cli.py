"""Command line interface.

    python3 -m shopify_erpnext_sync products --dry-run
    python3 -m shopify_erpnext_sync orders
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import sys
from typing import List, Optional, Sequence

from . import __version__, mapping, sync
from .config import Config, ConfigError
from .erpnext import ERPNextClient
from .http import HttpError
from .shopify import ShopifyClient
from .state import State, StateError

log = logging.getLogger("shopify_erpnext_sync")

EXIT_OK = 0
EXIT_PARTIAL = 1
EXIT_USAGE = 2


def _add_common(parser: argparse.ArgumentParser, suppress: bool = False) -> None:
    """Options accepted both before and after the subcommand."""
    default = argparse.SUPPRESS if suppress else None

    parser.add_argument(
        "--config",
        metavar="FILE",
        default=default,
        help="JSON file with settings; overrides environment variables",
    )
    parser.add_argument(
        "--state",
        metavar="FILE",
        default=default,
        help="state file path (default: sync-state.json, or SYNC_STATE_FILE)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=argparse.SUPPRESS if suppress else False,
        help="print the JSON that would be sent to ERPNext, send nothing",
    )
    parser.add_argument(
        "--limit",
        type=int,
        metavar="N",
        default=default,
        help="stop after N records (handy for a first test run)",
    )
    parser.add_argument(
        "--log-file",
        metavar="FILE",
        default=default,
        help="also write the log to this file",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=argparse.SUPPRESS if suppress else False,
        help="debug logging",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        default=argparse.SUPPRESS if suppress else False,
        help="only warnings and errors",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shopify-erpnext-sync",
        description="Copy Shopify products and orders into ERPNext (standard library only).",
    )
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="show the effective configuration with secrets hidden, then exit",
    )
    _add_common(parser)

    subparsers = parser.add_subparsers(dest="command", metavar="{products,orders}")

    products = subparsers.add_parser("products", help="sync products as ERPNext Items")
    _add_common(products, suppress=True)
    products.add_argument("--item-group", metavar="NAME", default=None,
                          help="ERPNext Item Group (default: ERPNEXT_ITEM_GROUP or Products)")

    orders = subparsers.add_parser("orders", help="sync orders as ERPNext Sales Orders")
    _add_common(orders, suppress=True)
    orders.add_argument("--status", default="any",
                        help="Shopify order status: any, open, closed, cancelled (default: any)")
    orders.add_argument("--delivery-days", type=int, default=mapping.DEFAULT_DELIVERY_DAYS,
                        metavar="N", help="days added to the order date for delivery_date")

    return parser


def setup_logging(args: argparse.Namespace) -> None:
    level = logging.INFO
    if getattr(args, "verbose", False):
        level = logging.DEBUG
    if getattr(args, "quiet", False):
        level = logging.WARNING
    handlers: List[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if getattr(args, "log_file", None):
        handlers.append(logging.FileHandler(args.log_file, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        handlers=handlers,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        force=True,
    )


# -- client factories (patched in tests) --------------------------------
def make_shopify_client(config: Config) -> ShopifyClient:
    return ShopifyClient(
        shop=config.shopify_shop,
        token=config.shopify_token,
        api_version=config.shopify_api_version,
        timeout=config.request_timeout,
    )


def make_erp_client(config: Config) -> ERPNextClient:
    return ERPNextClient(
        url=config.erpnext_url,
        token=config.erpnext_token,
        api_key=config.erpnext_api_key,
        api_secret=config.erpnext_api_secret,
        customer_group=config.erpnext_customer_group,
        territory=config.erpnext_territory,
        timeout=config.request_timeout,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    setup_logging(args)

    try:
        config = Config.from_sources(getattr(args, "config", None))
    except ConfigError as exc:
        log.error("%s", exc)
        return EXIT_USAGE

    if getattr(args, "state", None):
        config.state_file = args.state
    if getattr(args, "print_config", False):
        print(json.dumps({"config": config.redacted(), "sources": config.sources}, indent=2))
        return EXIT_OK

    if not getattr(args, "command", None):
        parser.print_help()
        return EXIT_USAGE

    dry_run = bool(getattr(args, "dry_run", False) or config.dry_run)
    try:
        config.validate(need_erpnext=not dry_run)
    except ConfigError as exc:
        log.error("%s", exc)
        return EXIT_USAGE

    log.info(
        "shop %s -> %s%s",
        config.shopify_shop,
        config.erpnext_url or "(no ERPNext, dry run)",
        " [dry run]" if dry_run else "",
    )

    try:
        state = State.load(config.state_file)
    except StateError as exc:
        log.error("%s", exc)
        return EXIT_USAGE

    try:
        shopify = make_shopify_client(config)
        erp = None if dry_run else make_erp_client(config)

        if args.command == "products":
            summary = sync.sync_products(
                shopify.iter_products(limit=args.limit),
                erp=erp,
                state=state,
                dry_run=dry_run,
                item_group=args.item_group or config.erpnext_item_group,
                set_brand=config.erpnext_set_brand,
                use_product_type=config.erpnext_use_product_type,
            )
        elif args.command == "orders":
            summary = sync.sync_orders(
                shopify.iter_orders(limit=args.limit, status=args.status),
                erp=erp,
                state=state,
                dry_run=dry_run,
                company=config.erpnext_company,
                shipping_item=config.erpnext_shipping_item,
                delivery_days=args.delivery_days,
                today=_dt.date.today(),
            )
        else:  # pragma: no cover - argparse prevents this
            parser.print_help()
            return EXIT_USAGE
    except HttpError as exc:
        log.error("%s", exc)
        if exc.body:
            log.error("response body: %s", exc.body[:500])
        return EXIT_PARTIAL
    except KeyboardInterrupt:
        log.warning("interrupted")
        try:
            state.save()
        except Exception:  # pragma: no cover
            pass
        return EXIT_PARTIAL

    for line in summary.lines(args.command, dry_run=dry_run):
        log.info("%s", line)
    for error in summary.errors:
        log.error("%s", error)

    return EXIT_OK if summary.failed == 0 else EXIT_PARTIAL
