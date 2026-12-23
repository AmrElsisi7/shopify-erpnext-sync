"""Command line interface.

    python3 -m shopify_erpnext_sync products --dry-run
    python3 -m shopify_erpnext_sync products --api graphql
    python3 -m shopify_erpnext_sync products --flat-items
    python3 -m shopify_erpnext_sync products --stock --stock-submit
    python3 -m shopify_erpnext_sync orders --tax-account "VAT - NC"
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import sys
from typing import Any, List, Optional, Sequence, Tuple

from . import __version__, mapping, stock, sync
from .config import APIS, Config, ConfigError
from .erpnext import ERPNextClient
from .http import HttpError
from .shopify import create_client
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
        "--api",
        choices=list(APIS),
        default=default,
        help="Shopify Admin API to read: rest (default) or graphql",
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

    products = subparsers.add_parser(
        "products", help="sync products as ERPNext Items (template plus variants)"
    )
    _add_common(products, suppress=True)
    products.add_argument("--item-group", metavar="NAME", default=None,
                          help="ERPNext Item Group (default: ERPNEXT_ITEM_GROUP or Products)")
    products.add_argument(
        "--flat-items",
        action="store_true",
        default=argparse.SUPPRESS,
        help="0.1 behaviour: one Item per product from its first variant",
    )
    products.add_argument(
        "--stock",
        action="store_true",
        default=False,
        help="also push inventory levels as ERPNext Stock Entries (off by default)",
    )
    products.add_argument(
        "--stock-submit",
        action="store_true",
        default=False,
        help="submit the Stock Entries instead of leaving them as drafts (needs --stock)",
    )
    products.add_argument(
        "--warehouse",
        metavar="NAME",
        default=None,
        help="ERPNext Warehouse for the stock push (default: ERPNEXT_STOCK_WAREHOUSE or Stores)",
    )

    orders = subparsers.add_parser("orders", help="sync orders as ERPNext Sales Orders")
    _add_common(orders, suppress=True)
    orders.add_argument("--status", default="any",
                        help="Shopify order status: any, open, closed, cancelled (default: any)")
    orders.add_argument("--delivery-days", type=int, default=mapping.DEFAULT_DELIVERY_DAYS,
                        metavar="N", help="days added to the order date for delivery_date")
    orders.add_argument(
        "--tax-account",
        metavar="ACCOUNT",
        default=None,
        help="ERPNext Account Head for tax rows (default: ERPNEXT_TAX_ACCOUNT)",
    )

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
def make_shopify_client(config: Config) -> Any:
    return create_client(
        api=config.shopify_api,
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
    if getattr(args, "api", None):
        config.shopify_api = args.api
    if getattr(args, "flat_items", False):
        config.erpnext_flat_items = True
    if getattr(args, "tax_account", None):
        config.erpnext_tax_account = args.tax_account
    if getattr(args, "print_config", False):
        print(json.dumps({"config": config.redacted(), "sources": config.sources}, indent=2))
        return EXIT_OK

    if not getattr(args, "command", None):
        parser.print_help()
        return EXIT_USAGE

    stock_mode = bool(getattr(args, "stock", False))
    stock_submit = bool(getattr(args, "stock_submit", False))
    if stock_submit and not stock_mode:
        log.error("--stock-submit needs --stock: there is nothing to submit otherwise")
        return EXIT_USAGE

    dry_run = bool(getattr(args, "dry_run", False) or config.dry_run)
    try:
        config.validate(need_erpnext=not dry_run)
    except ConfigError as exc:
        log.error("%s", exc)
        return EXIT_USAGE

    use_variants = not config.erpnext_flat_items
    log.info(
        "shop %s -> %s%s",
        config.shopify_shop,
        config.erpnext_url or "(no ERPNext, dry run)",
        " [dry run]" if dry_run else "",
    )
    log.info("shopify api: %s", config.shopify_api)
    if getattr(args, "command", "") == "products":
        log.info("item mapping: %s", "one item per variant" if use_variants else "flat, first variant only")

    try:
        state = State.load(config.state_file)
    except StateError as exc:
        log.error("%s", exc)
        return EXIT_USAGE

    summaries: List[Tuple[sync.SyncSummary, str]] = []

    try:
        shopify = make_shopify_client(config)
        erp = None if dry_run else make_erp_client(config)
        today = _dt.date.today()

        if args.command == "products":
            products = shopify.iter_products(limit=args.limit)
            if stock_mode:
                # The stock push needs a second pass over the same records.
                collected = list(products)
                products = iter(collected)
            summary = sync.sync_products(
                products,
                erp=erp,
                state=state,
                dry_run=dry_run,
                item_group=args.item_group or config.erpnext_item_group,
                set_brand=config.erpnext_set_brand,
                use_product_type=config.erpnext_use_product_type,
                use_variants=use_variants,
            )
            summaries.append((summary, "products"))
            if stock_mode:
                summaries.append(
                    (
                        sync.sync_stock(
                            collected,
                            erp=erp,
                            dry_run=dry_run,
                            warehouse=getattr(args, "warehouse", None)
                            or config.erpnext_stock_warehouse
                            or stock.DEFAULT_WAREHOUSE,
                            submit=stock_submit,
                            company=config.erpnext_company,
                            today=today,
                            use_variants=use_variants,
                        ),
                        "stock",
                    )
                )
        elif args.command == "orders":
            summaries.append(
                (
                    sync.sync_orders(
                        shopify.iter_orders(limit=args.limit, status=args.status),
                        erp=erp,
                        state=state,
                        dry_run=dry_run,
                        company=config.erpnext_company,
                        shipping_item=config.erpnext_shipping_item,
                        delivery_days=args.delivery_days,
                        today=today,
                        tax_account=config.erpnext_tax_account,
                        tax_accounts=config.erpnext_tax_accounts,
                    ),
                    "orders",
                )
            )
        else:  # pragma: no cover - argparse prevents this
            parser.print_help()
            return EXIT_USAGE
    except HttpError as exc:
        log.error("%s", exc)
        if exc.body:
            log.error("response body: %s", exc.body[:500])
        return EXIT_PARTIAL
    except ValueError as exc:
        log.error("%s", exc)
        return EXIT_USAGE
    except KeyboardInterrupt:
        log.warning("interrupted")
        try:
            state.save()
        except Exception:  # pragma: no cover
            pass
        return EXIT_PARTIAL

    failed = 0
    for summary, label in summaries:
        for line in summary.lines(label, dry_run=dry_run):
            log.info("%s", line)
        for error in summary.errors:
            log.error("%s", error)
        failed += summary.failed

    return EXIT_OK if failed == 0 else EXIT_PARTIAL
