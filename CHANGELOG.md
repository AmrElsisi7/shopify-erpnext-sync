# Changelog

All notable changes to this project are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [semantic versioning](https://semver.org/).

## [0.2.0] - 2026-12-23

Variants, taxes, an optional stock push, a GraphQL path and CI.

### Added

- **Variants.** A Shopify product with at least two variants and at least one
  real option now becomes an ERPNext `Item` template (`has_variants = 1`,
  `variant_based_on = Item Attribute`) plus one `Item` per variant with
  `variant_of` and the option values in `attributes`. Product options become
  Item Variant Attributes, and the tool creates the missing `Item Attribute`
  records and attribute values, because ERPNext refuses a variant whose attribute
  value does not exist. A product with a single variant still produces one flat
  item, so upgrading renames nothing in a single-variant catalogue.
- **`--flat-items`** (and `ERPNEXT_FLAT_ITEMS=1`): the 0.1 mapping, one item per
  product from its first variant.
- **`--stock`** on `products`: push `inventory_quantity` to ERPNext as a Stock
  Entry for the difference against `Bin` (Material Receipt when Shopify has more,
  Material Issue when it has less). Off by default. Entries are drafts unless
  `--stock-submit` is also passed, and `--warehouse` (or
  `ERPNEXT_STOCK_WAREHOUSE`) picks the warehouse.
- **Taxes.** Shopify `tax_lines` become `taxes` rows on the Sales Order
  (`charge_type = Actual`, running `total`, `rate` as a percentage) when an
  Account Head is configured with `--tax-account` / `ERPNEXT_TAX_ACCOUNT`, or per
  tax title with `erpnext_tax_accounts` in the config file. With no account
  configured, tax lines are skipped with a warning. When Shopify reports no tax,
  the remarks record `no tax reported by Shopify`. When `taxes_included` is true,
  no tax rows are written, because the rates already contain the tax.
- **`--api graphql`** (and `SHOPIFY_API=graphql`): read products and orders
  through the Shopify GraphQL Admin API, with cursor pagination on
  `pageInfo.endCursor`. Every node is translated back into the REST shape the
  mapping already reads, so both paths share one mapping and one set of fixtures.
  REST stays the default.
- **Variant id fallback for order lines**: a line with no SKU is matched to the
  item the state file recorded for its Shopify variant id.
- **CI**: `.github/workflows/tests.yml` runs `python3 -m unittest` on Python 3.9,
  3.11 and 3.12 for every push to `main` and every pull request.
- `SECURITY.md`, an issue template, a pull request template, README badges, a
  Roadmap section, and tests for the housekeeping files.

### Changed

- `Config` gained `shopify_api`, `erpnext_flat_items`,
  `erpnext_stock_warehouse`, `erpnext_tax_account` and `erpnext_tax_accounts`.
  `--print-config` shows all of them, and the tax map is the one setting that only
  the JSON config file can carry.
- The state file gained a `variants` map (variant id → item code). Files written
  by 0.1 still load; the map starts empty.
- The REST field list now asks Shopify for `options`, `tax_lines`,
  `subtotal_price`, `total_tax` and `taxes_included`.
- `SyncSummary` gained a `submitted` counter for the stock push.

### Notes

- Behaviour change on purpose: a multi-variant product no longer collapses to its
  first variant. Existing flat items are not renamed or deleted, so a site that
  switches to variants will hold both the old flat item and the new template plus
  variants until the old items are retired by hand. `--flat-items` keeps the old
  mapping for anyone who needs it.
- Stock Entries are the only documents this tool submits, and only with
  `--stock-submit`.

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
