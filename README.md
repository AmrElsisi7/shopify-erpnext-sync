# shopify-erpnext-sync

[![tests](https://github.com/AmrElsisi7/shopify-erpnext-sync/actions/workflows/tests.yml/badge.svg)](https://github.com/AmrElsisi7/shopify-erpnext-sync/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![python 3.9 | 3.11 | 3.12](https://img.shields.io/badge/python-3.9%20%7C%203.11%20%7C%203.12-blue.svg)](#requirements)

A small command line tool that copies **products and orders from Shopify into ERPNext**.

It reads the Shopify Admin API (REST by default, GraphQL on request) and writes
to the ERPNext REST API, and it uses nothing but the Python standard library, so
there is nothing to install: no `pip`, no virtualenv, no build step. Python 3.9
or newer and a terminal is the whole requirement.

The tool is read-only towards Shopify and only creates or updates records in
ERPNext. It never deletes anything, and a second run does not duplicate the
first one.

**Status:** version 0.2.0. Products sync as an Item template plus one Item per
variant, orders sync with tax rows when a tax account is configured, stock can be
pushed as Stock Entries behind `--stock`, and the whole mapping is covered by
offline tests. `--dry-run` is still the default way to try it.

---

## What it does

| Command | Reads from Shopify | Writes to ERPNext |
| --- | --- | --- |
| `products` | products, options and variants | `Item` template plus one `Item` per variant, upsert keyed on **SKU** |
| `products --flat-items` | the same | one `Item` per product from its first variant (the 0.1 behaviour) |
| `products --stock` | `inventory_quantity` per variant | `Stock Entry` (Material Receipt or Material Issue) for the difference |
| `orders` | orders, line items, tax lines | `Sales Order`, upsert keyed on **order name** (`#1001`) |

Every command:

- follows Shopify cursor pagination to the last page (REST `Link: rel="next"`,
  GraphQL `pageInfo.endCursor`);
- prints what it would send with `--dry-run`, without calling ERPNext at all;
- keeps a small JSON state file so a rerun updates instead of duplicating;
- carries on with the next record when one record fails, then reports the
  failures and exits non-zero;
- logs every record to stderr, and prints the JSON payloads of a dry run to stdout.

## Requirements

- Python 3.9 or newer (CI runs 3.9, 3.11 and 3.12)
- A Shopify custom app with the `read_products` and `read_orders` scopes
- An ERPNext user that can read and create `Item`, `Item Attribute`, `Customer`,
  `Sales Order` and, with `--stock`, `Stock Entry` and `Bin`

## Getting the code

```bash
git clone https://github.com/AmrElsisi7/shopify-erpnext-sync.git
cd shopify-erpnext-sync
```

There is nothing to install. Run it from the top of the checkout:

```bash
python3 -m shopify_erpnext_sync --help
```

## Try it without credentials

`examples/offline_demo.py` runs the real mapping over recorded Shopify
responses and prints the ERPNext documents it would create. No network, no
tokens:

```bash
python3 examples/offline_demo.py products    # one item per product (0.1 style)
python3 examples/offline_demo.py variants    # template plus one item per variant
python3 examples/offline_demo.py orders      # a sales order, no tax rows
python3 examples/offline_demo.py taxes       # a sales order with tax rows
```

The `variants` demo prints five documents for one product: the template, then
one Item per variant, each with `variant_of` pointing back at the template.

```json
{
  "doctype": "Item",
  "item_code": "classic-tee-8100",
  "item_name": "Classic Tee",
  "has_variants": 1,
  "variant_based_on": "Item Attribute",
  "attributes": [
    { "attribute": "Color", "attribute_values": "Black, White" },
    { "attribute": "Size", "attribute_values": "M, L" }
  ],
  "item_group": "Products",
  "stock_uom": "Nos",
  "is_stock_item": 1,
  "disabled": 0
}
```

```json
{
  "doctype": "Item",
  "item_code": "TEE-BLK-M",
  "item_name": "Classic Tee - Black / M",
  "variant_of": "classic-tee-8100",
  "attributes": [
    { "attribute": "Color", "attribute_value": "Black" },
    { "attribute": "Size", "attribute_value": "M" }
  ],
  "item_group": "Products",
  "stock_uom": "Nos",
  "is_stock_item": 1,
  "disabled": 0,
  "standard_rate": 199.0,
  "barcode": "8900000000011",
  "weight_per_unit": 0.25,
  "weight_uom": "Kg"
}
```

The `taxes` demo adds the two rows Shopify's tax lines become:

```json
"taxes": [
  {
    "charge_type": "Actual",
    "account_head": "VAT - NC",
    "description": "VAT (14%)",
    "tax_amount": 50.0,
    "total": 747.0,
    "category": "Total",
    "add_deduct_tax": "Add",
    "rate": 14.0
  },
  {
    "charge_type": "Actual",
    "account_head": "VAT - NC",
    "description": "Shipping tax (20%)",
    "tax_amount": 10.0,
    "total": 757.0,
    "category": "Total",
    "add_deduct_tax": "Add",
    "rate": 20.0
  }
]
```

## Configuration

Everything comes from environment variables, or from a JSON file passed with
`--config` (same key names, lower case, values in the file win). No token is
ever written to a file by this tool.

| Variable | Required | Meaning |
| --- | --- | --- |
| `SHOPIFY_SHOP` | yes | Store handle. `demo` and `demo.myshopify.com` both work |
| `SHOPIFY_TOKEN` | yes | Admin API access token (`shpat_...`) with `read_products`, `read_orders` |
| `SHOPIFY_API_VERSION` | no | Admin API version, default `2024-10` |
| `SHOPIFY_API` | no | `rest` (default) or `graphql` |
| `ERPNEXT_URL` | yes, except in a dry run | Site URL, e.g. `https://erp.example.com` |
| `ERPNEXT_TOKEN` | one of the two | API token generated for the ERPNext user |
| `ERPNEXT_API_KEY` + `ERPNEXT_API_SECRET` | one of the two | Key pair, used as `token key:secret` |
| `ERPNEXT_COMPANY` | no | Company on the Sales Order and the Stock Entry. Set it when the site has more than one |
| `ERPNEXT_ITEM_GROUP` | no | Item Group for new items, default `Products` |
| `ERPNEXT_SHIPPING_ITEM` | no | Item code used for shipping lines. Shipping is dropped when unset |
| `ERPNEXT_CUSTOMER_GROUP` | no | Default `All Customer Groups` |
| `ERPNEXT_TERRITORY` | no | Default `All Territories` |
| `ERPNEXT_SET_BRAND` | no | `1` sends the Shopify vendor as `brand` (the Brand must exist in ERPNext) |
| `ERPNEXT_USE_PRODUCT_TYPE` | no | `1` uses Shopify `product_type` as the Item Group |
| `ERPNEXT_FLAT_ITEMS` | no | `1` keeps the 0.1 mapping: one item per product, first variant only |
| `ERPNEXT_STOCK_WAREHOUSE` | no | Warehouse for the stock push, default `Stores` |
| `ERPNEXT_TAX_ACCOUNT` | no | Account Head for tax rows. Tax mapping is off while this is empty |
| `SYNC_STATE_FILE` | no | State file path, default `sync-state.json` |
| `SYNC_TIMEOUT` | no | HTTP timeout in seconds, default `30` |
| `SYNC_DRY_RUN` | no | `1` makes every run a dry run |

One setting only the config file can carry: `erpnext_tax_accounts`, a JSON
object that maps a Shopify tax title to an Account Head, for shops that report
more than one tax:

```json
{
  "erpnext_tax_account": "VAT - NC",
  "erpnext_tax_accounts": { "Shipping tax": "Shipping Tax - NC" }
}
```

### Shopify token

Shopify admin, **Settings → Apps and sales channels → Develop apps → Create an
app**, give it the Admin API scopes `read_products` and `read_orders`, install
it, then copy the **Admin API access token**. That token is shown once.

### ERPNext token

In ERPNext, open the user, **Settings → API Access → Generate Keys**, and use
the key and secret as `ERPNEXT_API_KEY` and `ERPNEXT_API_SECRET`. A token made
from those two can also be used directly as `ERPNEXT_TOKEN`.

## Usage

```bash
export SHOPIFY_SHOP=demo
export SHOPIFY_TOKEN=shpat_xxxxxxxx
export ERPNEXT_URL=https://erp.example.com
export ERPNEXT_TOKEN=xxxxxxxx

# 1. See what would be sent, five records only, nothing written
python3 -m shopify_erpnext_sync products --dry-run --limit 5

# 2. The real thing: one item template plus one item per variant
python3 -m shopify_erpnext_sync products

# 3. The old flat mapping, for a site that already holds the 0.1 items
python3 -m shopify_erpnext_sync products --flat-items

# 4. Orders, with shipping lines posted as a line item and tax rows
ERPNEXT_SHIPPING_ITEM=SHIPPING \
  python3 -m shopify_erpnext_sync orders --tax-account "VAT - NC"

# 5. Read through the GraphQL Admin API instead of REST
python3 -m shopify_erpnext_sync products --api graphql

# 6. Push stock as draft Stock Entries, then submit them
python3 -m shopify_erpnext_sync products --stock --warehouse Stores
python3 -m shopify_erpnext_sync products --stock --stock-submit

# Useful extras
python3 -m shopify_erpnext_sync --print-config products   # settings, secrets hidden
python3 -m shopify_erpnext_sync orders --status open --limit 50
python3 -m shopify_erpnext_sync products --state /var/lib/shopify-sync/state.json -v
```

Exit codes: `0` everything written, `1` some records failed (see the log),
`2` configuration or usage problem.

## Variants: a template plus one item per variant

ERPNext holds a product with options as an **Item template** (`has_variants = 1`)
and one Item per variant that points back at it with `variant_of`. Version 0.2
maps Shopify products that way:

- A product with **at least two variants and at least one real option** becomes
  the template `classic-tee-8100` plus one item per variant. The template item
  code is `<title-slug>-<product id>`.
- A variant's item code is its **SKU**, or `<template>-<VALUE>-<VALUE>` when the
  variant has none (`classic-tee-8100-WHITE-M`).
- Product options become **Item Variant Attributes**. The tool creates the
  missing `Item Attribute` records (`Color`, `Size`) and adds any value a variant
  uses but the attribute does not have yet, because ERPNext refuses a variant
  whose attribute value does not exist.
- A product with **one variant** keeps producing a single flat Item, exactly as
  in 0.1. That is why upgrading does not rename anything for a shop of
  single-variant products.
- `--flat-items` (or `ERPNEXT_FLAT_ITEMS=1`) forces the 0.1 mapping for every
  product, first variant only.

Order lines are matched to Items by SKU. When a line has no SKU, the tool falls
back to the Shopify variant id recorded in the state file, which is how a shop
whose variants have no SKUs still gets order lines.

## Stock (optional, off by default)

ERPNext stock is a ledger, not a number, so the push works on the difference
between Shopify and the ERPNext `Bin`:

```
delta = Shopify inventory_quantity - ERPNext Bin actual_qty
```

- `delta > 0` posts a **Material Receipt** into `--warehouse`.
- `delta < 0` posts a **Material Issue** out of it.
- `delta = 0` posts nothing.

Receipts carry the Shopify price as `basic_rate`, because a receipt needs a
valuation rate; issues do not.

Nothing happens without `--stock`. With `--stock`, the Stock Entries are created
as **drafts**, so a wrong warehouse or a stale Shopify quantity cannot move stock
on its own; `--stock-submit` submits them straight away through
`frappe.client.submit`. A `--dry-run --stock` prints the entries it would create
and assumes ERPNext holds nothing, because a dry run never talks to ERPNext; the
printed remarks say so. With `--stock` the product list is read once into memory,
so the item pass and the stock pass see exactly the same records.

## Taxes

Shopify reports tax per order in `tax_lines`. ERPNext keeps tax in the `taxes`
child table of the Sales Order, where every row needs an **Account Head** that
exists in the chart of accounts. That account is the one thing the tool cannot
invent, so it comes from configuration: `--tax-account` / `ERPNEXT_TAX_ACCOUNT`
for one account, and `erpnext_tax_accounts` in the config file for a title →
account map.

| Shopify | ERPNext `taxes[]` |
| --- | --- |
| `tax_lines[].title` | `description` (with the rate, `VAT (14%)`) |
| `tax_lines[].rate` (a fraction) | `rate`, as a percentage |
| `tax_lines[].price` | `tax_amount` |
| configured account | `account_head` |

Fixed on every row: `charge_type = Actual`, `category = Total`,
`add_deduct_tax = Add`, and `total` as a running sum on top of the posted line
amounts.

Documented defaults, all of them tested:

- **No tax account configured**: tax lines are not mapped at all, and an order
  that carries tax gets a warning saying so. The Sales Order then behaves as in
  0.1, with whatever default tax the site applies.
- **Shopify reports no tax**: no tax rows are written, and the remarks record
  `no tax reported by Shopify` so the omission is visible on the document instead
  of silent.
- **Tax included in prices** (`taxes_included: true`): no tax rows are written,
  because the rates already contain the tax and an `Actual` row would count it
  twice. A warning says so.

## Shopify GraphQL API

The REST Admin API is deprecated; `--api graphql` (or `SHOPIFY_API=graphql`) reads
products and orders through `/admin/api/<version>/graphql.json` instead. REST
stays the default for now.

The GraphQL client turns every node back into the REST shape the mapping already
reads: `gid://shopify/Product/8100` becomes `8100`, `{shopMoney: {amount:
"249.00"}}` becomes `"249.00"`, `selectedOptions` becomes `selected_options`,
`taxLines {priceSet}` becomes `tax_lines {price}`, and `weightUnit` `GRAMS`
becomes `weight_unit` `g`. So there is one mapping, one set of fixtures, and the
two API paths cannot drift apart.

Paging uses `pageInfo.hasNextPage` / `endCursor`, and `--status` becomes a
GraphQL query filter (`status:open`).

## Field mapping

### Product to Item

| Shopify | ERPNext `Item` | Note |
| --- | --- | --- |
| `title` | `item_name` | Cut to 140 characters |
| `variants[0].sku` | `item_code` | **Upsert key**. Falls back to `<title-slug>-<product id>` |
| `variants[0].price` | `standard_rate` | Selling rate |
| `variants[0].barcode` | `barcode` | Only when the variant has one |
| `product_type` | `item_group` | Only with `ERPNEXT_USE_PRODUCT_TYPE=1` |
| `vendor` | `brand` | Only with `ERPNEXT_SET_BRAND=1` |
| `body_html` | `description` | HTML kept as it is |
| `status` | `disabled` | `active` → `0`, anything else → `1` |
| `variants[0].weight` | `weight_per_unit` | Converted to Kg, skipped when `0` |
| `variants[0].weight_unit` | `weight_uom` | Always `Kg` after conversion |
| `options[]` | `attributes[]` on the template | Item Variant Attributes, one per option |
| `variants[]` | one `Item` each with `variant_of` | Unless `--flat-items` |
| `inventory_quantity` | not synced by default | With `--stock`, posted as a Stock Entry |

Fixed values on every item: `stock_uom = Nos`, `is_stock_item = 1`. On the
template: `has_variants = 1`, `variant_based_on = Item Attribute`.

### Order to Sales Order

| Shopify | ERPNext `Sales Order` | Note |
| --- | --- | --- |
| `name` | `po_no` | **Upsert key**, e.g. `#1001` |
| `customer.first_name` + `last_name`, else `email` | `customer` | Looked up by name, created when missing |
| `created_at` | `transaction_date` | Date part only |
| `created_at` + 7 days | `delivery_date` | Change with `--delivery-days` |
| `currency` | `currency` | |
| `line_items[].sku` | `items[].item_code` | Lines without a SKU fall back to the variant id |
| `line_items[].quantity` | `items[].qty` | |
| `line_items[].price` | `items[].rate` | |
| `quantity × price` | `items[].amount` | |
| `line_items[].name` | `items[].description` | |
| `shipping_lines[].price` | extra line with `ERPNEXT_SHIPPING_ITEM` | Only when that variable is set |
| `tax_lines[]` | `taxes[]` | Only when a tax account is configured |
| `total_price`, `total_discounts`, `note`, tax total | `remarks` | Text only, no accounting entries |

`docs/field-mapping.md` has the same tables with worked examples and the parts of
the Shopify payload that are deliberately ignored.

## Why a rerun does not duplicate

Two layers:

1. **State file** (`sync-state.json`): SKU → Item name, variant id → item code,
   order name → Sales Order name, plus a timestamp. It is written atomically after
   every 25 records, so an interrupted run keeps its progress.
2. **ERPNext lookup**: before creating anything the tool asks ERPNext, by
   `item_code` for items and by `po_no` for sales orders. Deleting the state file
   is safe, it just costs one extra API call per record and loses the variant id
   fallback for lines without a SKU.

Because orders are matched on `po_no`, the Shopify order name is the identity of
a Sales Order. Two Shopify stores syncing into one ERPNext site would collide on
`#1001`; run one state file per store, and use separate sites or a prefix in the
order names.

## Tests

The tests use recorded JSON from `fixtures/`, a fake ERPNext client and fake
transports. No network, no credentials:

```bash
python3 -m unittest -v
```

They cover the field mapping, the SKU and order-name upsert keys, the variant
mapping (template, attributes, item codes, the flat fallback), tax rows and the
documented tax defaults, the stock push (delta, receipts, issues, drafts and
submission), the GraphQL translation and pagination, the dry run (which must not
touch ERPNext at all), REST cursor pagination across two pages, the state file,
the CLI exit codes, and the repository housekeeping this README describes.

GitHub Actions runs the same suite on Python 3.9, 3.11 and 3.12 for every push to
`main` and every pull request (`.github/workflows/tests.yml`).

## Roadmap

Short and honest, in the order these would actually help:

- **0.3**: `--since` so only orders changed after a timestamp are read, and a
  `customers` subcommand.
- **0.3**: submit the Sales Order in the same run (`--submit-orders`), so a paid
  Shopify order can become a submitted document.
- **0.4**: discounts as ERPNext discount rows instead of text in `remarks`.
- **0.4**: image URLs on items, once a file or URL strategy is chosen.
- **Later**: make GraphQL the default and drop the REST path, once the GraphQL
  cost-based rate limits are handled with a proper budget check.
- **Later**: a `--reconcile` report that lists what differs between the two
  systems without writing anything.

## Limitations

Being honest about what this version does not do:

- **One variant per product in flat mode.** `--flat-items` keeps the 0.1
  behaviour, so a multi-variant product becomes one item from its first variant.
- **No stock by default.** `inventory_quantity` is only read with `--stock`, and
  only as a delta against `Bin`. Shopify locations are not mapped to warehouses;
  every move goes to the one warehouse you name.
- **Discounts are text.** Order and line discounts end up in `remarks`, not as
  ERPNext discount rows, so the Sales Order total can be higher than the Shopify
  total when a discount was applied.
- **Taxes need an account.** With no `--tax-account` and no
  `erpnext_tax_accounts`, tax lines are skipped with a warning.
- **Draft documents only** for orders. Existing Sales Orders are updated with
  `PUT`. Once a document is submitted, ERPNext will refuse the update; the tool
  reports the failure and moves on. Stock Entries are the one exception, and only
  with `--stock-submit`.
- **No images, no collections, no customers-only sync.** Customers are created
  as a side effect of an order.
- **Nothing is deleted.** A product removed in Shopify stays in ERPNext.
- **Customers match by name.** Two different customers with the same name in
  ERPNext will be treated as one.
- **Rate limits.** Shopify allows about two requests per second per store, and
  GraphQL adds a calculated cost per query. The client retries `429` and `5xx`
  with backoff, but a very large catalogue will still take a while.

## Contributing

See `CONTRIBUTING.md`. Bug reports with a redacted payload are the most useful
thing you can send. Security problems have their own route in `SECURITY.md`.

## License

MIT, see `LICENSE`.

Maintained by **Amr Elsisi**.

---

## بالعربي

الأداة دي بتنقل المنتجات والأوردرات من شوبيفاي لـ ERPNext، وبتحتاج Python 3.9 وبس،
من غير أي مكتبات تتنزّل.

### تجربة من غير أي بيانات حقيقية

```bash
python3 examples/offline_demo.py products
python3 examples/offline_demo.py variants
python3 examples/offline_demo.py orders
python3 examples/offline_demo.py taxes
```

هتشوف شكل الـ JSON اللي هيتكتب في ERPNext، من غير ما يتبعت أي حاجة فعلاً.

### الإعداد

1. من شوبيفاي: Settings ثم Apps and sales channels ثم Develop apps، اعمل app
   واختيار الصلاحيات `read_products` و `read_orders`، وبعدين خد الـ Admin API
   access token (بيظهر مرة واحدة).
2. من ERPNext: افتح المستخدم ثم Settings ثم API Access ثم Generate Keys، وخد
   الـ key والـ secret.
3. حط القيم في environment variables:

```bash
export SHOPIFY_SHOP=demo
export SHOPIFY_TOKEN=shpat_xxxxxxxx
export ERPNEXT_URL=https://erp.example.com
export ERPNEXT_API_KEY=xxxxxxxx
export ERPNEXT_API_SECRET=xxxxxxxx
```

### التشغيل

جرّب الأول من غير ما تكتب حاجة، وشوف أول 5 منتجات بس:

```bash
python3 -m shopify_erpnext_sync products --dry-run --limit 5
```

لما تتأكد إن الشكل مظبوط، شيل `--dry-run`:

```bash
python3 -m shopify_erpnext_sync products
python3 -m shopify_erpnext_sync orders
```

### الجديد في 0.2

- المنتج اللي ليه أكتر من variant بقى بيتعمل له Item template وكل variant ليه
  Item لوحده. لو عايز السلوك القديم: `--flat-items`.
- الضرائب بتتنقل لـ Sales Order لو حددت الحساب:
  `--tax-account "VAT - NC"`.
- المخزون بيتنقل بـ `--stock` بس، والـ Stock Entry بتتعمل draft إلا لو ضفت
  `--stock-submit`.
- فيه `--api graphql` لو عايز تقرا من الـ GraphQL Admin API بدل REST.

### حاجات مهمة

- كل مرة تشغّل الأمر تاني مش بيتكرر: الصنف بيتقارن بالـ SKU، وطلب البيع باسم
  الأوردر (`#1001`).
- الأداة بتقرأ من شوبيفاي وبتكتب في ERPNext بس، وما بتمسحش أي حاجة.
- مفيش أي توكنات جوه الملفات، كل الإعدادات من environment variables.
- الملف `sync-state.json` هو ذاكرة الأداة، ومتجاهل في `.gitignore` فمش هيروح
  على GitHub بالغلط.

### الاختبارات

```bash
python3 -m unittest -v
```

كل الاختبارات بتشتغل من غير إنترنت ومن غير أي توكن.
