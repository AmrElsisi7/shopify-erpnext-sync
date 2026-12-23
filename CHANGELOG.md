# Changelog

All notable changes to this project are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [semantic versioning](https://semver.org/).

## [0.1.0] - 2026-12-23

First working version.

### Added

- `products` command: reads Shopify products and upserts them as ERPNext Items,
  keyed on SKU.
- `orders` command: reads Shopify orders and upserts them as ERPNext Sales
  Orders, keyed on the Shopify order name in `po_no`.
- `--dry-run`: prints the exact JSON that would be sent and never calls ERPNext.
- Cursor pagination for the Shopify Admin REST API, following `Link: rel="next"`.
- Retry with backoff on `429` and `5xx`, honouring `Retry-After`.
- Local JSON state file, written atomically, so a rerun updates instead of
  duplicating.
- Customers are looked up by name and created when missing.
- Configuration from environment variables or a JSON file (`--config`), with
  `--print-config` showing the settings with secrets hidden.
- Offline test suite (`python3 -m unittest`) with recorded fixtures, covering
  mapping, upsert keys, dry run, pagination, state and CLI exit codes.
- `examples/offline_demo.py` to see the mapping output without any credentials.

### Known limitations

- No stock quantities, no taxes, no images, no multi-variant items.
- Discounts are kept in `remarks` rather than posted as discount rows.
- Only draft documents can be updated.
