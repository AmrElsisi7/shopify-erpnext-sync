# shopify-erpnext-sync

A small command line tool that copies **products and orders from Shopify into ERPNext**.

It talks to the Shopify Admin REST API and the ERPNext REST API, and it uses
nothing but the Python standard library, so there is nothing to install: no
`pip`, no virtualenv, no build step. Python 3.9 or newer and a terminal is the
whole requirement.

The tool is read-only towards Shopify and only creates or updates records in
ERPNext. It never deletes anything, and a second run does not duplicate the
first one.

**Status:** version 0.1.0, early but working. Products and orders sync, dry run
is the default way to try it, and the mapping is covered by offline tests.

---

## What it does

| Command | Reads from Shopify | Writes to ERPNext |
| --- | --- | --- |
| `products` | `/admin/api/<version>/products.json` | `Item`, upsert keyed on **SKU** |
| `orders` | `/admin/api/<version>/orders.json` | `Sales Order`, upsert keyed on **order name** (`#1001`) |

Both commands:

- follow Shopify cursor pagination (`Link: rel="next"`) until the last page;
- print what they would send with `--dry-run`, without calling ERPNext at all;
- keep a small JSON state file so a rerun updates instead of duplicating;
- carry on with the next record when one record fails, then report the failures
  and exit non-zero;
- log every record to stderr, and print the JSON payloads of a dry run to stdout.

## Requirements

- Python 3.9 or newer (`python3 --version`)
- A Shopify custom app with the `read_products` and `read_orders` scopes
- An ERPNext user that can read and create `Item`, `Customer` and `Sales Order`

## Getting the code

```bash
git clone https://github.com/<your-user>/shopify-erpnext-sync.git
cd shopify-erpnext-sync
```

There is nothing to install. Run it from the top of the checkout:

```bash
python3 -m shopify_erpnext_sync --help
```

## Try it without credentials

`examples/offline_demo.py` runs the real mapping over a recorded Shopify
response and prints the ERPNext documents it would create. No network, no
tokens:

```bash
python3 examples/offline_demo.py products
python3 examples/offline_demo.py orders --shipping-item SHIPPING
```

Output of `python3 examples/offline_demo.py products`:

```json
{
  "doctype": "Item",
  "item_code": "TSHIRT-BLK-M",
  "item_name": "Organic Cotton T-Shirt",
  "item_group": "Products",
  "stock_uom": "Nos",
  "is_stock_item": 1,
  "disabled": 0,
  "standard_rate": 249.0,
  "barcode": "8901234567890",
  "description": "<p>Soft 180gsm cotton tee.</p>",
  "weight_per_unit": 0.2,
  "weight_uom": "Kg"
}
{
  "doctype": "Item",
  "item_code": "stainless-steel-bottle-8002",
  "item_name": "Stainless Steel Bottle",
  "item_group": "Products",
  "stock_uom": "Nos",
  "is_stock_item": 1,
  "disabled": 1,
  "standard_rate": 399.0,
  "description": "<strong>1L</strong> insulated bottle.",
  "weight_per_unit": 0.6804,
  "weight_uom": "Kg"
}
```

Output of `python3 examples/offline_demo.py orders`:

```json
{
  "doctype": "Sales Order",
  "customer": "Mona Hassan",
  "po_no": "#1001",
  "transaction_date": "2026-12-01",
  "delivery_date": "2026-12-08",
  "items": [
    {
      "item_code": "TSHIRT-BLK-M",
      "item_name": "Organic Cotton T-Shirt",
      "description": "Organic Cotton T-Shirt - Black / M",
      "qty": 2.0,
      "rate": 249.0,
      "amount": 498.0
    },
    {
      "item_code": "MUG-01",
      "item_name": "Enamel Mug",
      "description": "Enamel Mug",
      "qty": 1.0,
      "rate": 199.0,
      "amount": 199.0
    }
  ],
  "currency": "EGP",
  "remarks": "Shopify order #1001; total EGP 747.0; shipping 50.0; note: Please call before delivery"
}
```

The second order in the fixture has a line with no SKU, so it is skipped with a
warning instead of creating a half-empty Sales Order.

## Configuration

Everything comes from environment variables, or from a JSON file passed with
`--config` (same key names, lower case, values in the file win). No token is
ever written to a file by this tool.

| Variable | Required | Meaning |
| --- | --- | --- |
| `SHOPIFY_SHOP` | yes | Store handle. `demo` and `demo.myshopify.com` both work |
| `SHOPIFY_TOKEN` | yes | Admin API access token (`shpat_...`) with `read_products`, `read_orders` |
| `SHOPIFY_API_VERSION` | no | Admin API version, default `2024-10` |
| `ERPNEXT_URL` | yes, except in a dry run | Site URL, e.g. `https://erp.example.com` |
| `ERPNEXT_TOKEN` | one of the two | API token generated for the ERPNext user |
| `ERPNEXT_API_KEY` + `ERPNEXT_API_SECRET` | one of the two | Key pair, used as `token key:secret` |
| `ERPNEXT_COMPANY` | no | Company on the Sales Order. Set it when the site has more than one |
| `ERPNEXT_ITEM_GROUP` | no | Item Group for new items, default `Products` |
| `ERPNEXT_SHIPPING_ITEM` | no | Item code used for shipping lines. Shipping is dropped when unset |
| `ERPNEXT_CUSTOMER_GROUP` | no | Default `All Customer Groups` |
| `ERPNEXT_TERRITORY` | no | Default `All Territories` |
| `ERPNEXT_SET_BRAND` | no | `1` sends the Shopify vendor as `brand` (the Brand must exist in ERPNext) |
| `ERPNEXT_USE_PRODUCT_TYPE` | no | `1` uses Shopify `product_type` as the Item Group |
| `SYNC_STATE_FILE` | no | State file path, default `sync-state.json` |
| `SYNC_TIMEOUT` | no | HTTP timeout in seconds, default `30` |
| `SYNC_DRY_RUN` | no | `1` makes every run a dry run |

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

# 2. The real thing
python3 -m shopify_erpnext_sync products

# 3. Orders, with shipping lines posted as a line item
ERPNEXT_SHIPPING_ITEM=SHIPPING python3 -m shopify_erpnext_sync orders

# Useful extras
python3 -m shopify_erpnext_sync --print-config products   # settings, secrets hidden
python3 -m shopify_erpnext_sync orders --status open --limit 50
python3 -m shopify_erpnext_sync products --state /var/lib/shopify-sync/state.json -v
```

Exit codes: `0` everything written, `1` some records failed (see the log),
`2` configuration or usage problem.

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
| `inventory_quantity` | not synced | Stock in ERPNext belongs to Stock Entries |

Fixed values on every item: `stock_uom = Nos`, `is_stock_item = 1`.

### Order to Sales Order

| Shopify | ERPNext `Sales Order` | Note |
| --- | --- | --- |
| `name` | `po_no` | **Upsert key**, e.g. `#1001` |
| `customer.first_name` + `last_name`, else `email` | `customer` | Looked up by name, created when missing |
| `created_at` | `transaction_date` | Date part only |
| `created_at` + 7 days | `delivery_date` | Change with `--delivery-days` |
| `currency` | `currency` | |
| `line_items[].sku` | `items[].item_code` | Lines without a SKU are skipped with a warning |
| `line_items[].quantity` | `items[].qty` | |
| `line_items[].price` | `items[].rate` | |
| `quantity × price` | `items[].amount` | |
| `line_items[].name` | `items[].description` | |
| `shipping_lines[].price` | extra line with `ERPNEXT_SHIPPING_ITEM` | Only when that variable is set |
| `total_price`, `total_discounts`, `note` | `remarks` | Text only, no accounting entries |

`docs/field-mapping.md` has the same tables with a worked example and the parts
of the Shopify payload that are deliberately ignored.

## Why a rerun does not duplicate

Two layers:

1. **State file** (`sync-state.json`): SKU → Item name, order name → Sales Order
   name, plus a timestamp. It is written atomically after every 25 records, so an
   interrupted run keeps its progress.
2. **ERPNext lookup**: before creating anything the tool asks ERPNext, by
   `item_code` for items and by `po_no` for sales orders. Deleting the state file
   is safe, it just costs one extra API call per record.

Because orders are matched on `po_no`, the Shopify order name is the identity of
a Sales Order. Two Shopify stores syncing into one ERPNext site would collide on
`#1001`; run one state file per store, and use separate sites or a prefix in the
order names.

## Tests

The tests use recorded JSON from `fixtures/`, a fake ERPNext client and a fake
transport. No network, no credentials:

```bash
python3 -m unittest -v
```

They cover the field mapping, the SKU and order-name upsert keys, the dry run
(which must not touch ERPNext at all), cursor pagination across two pages, the
state file, and the CLI exit codes.

## Limitations

Being honest about what this version does not do:

- **No stock quantities.** `inventory_quantity` is ignored. Stock changes in
  ERPNext should come from Stock Entries, not from a catalogue sync.
- **One variant per product.** The first variant's SKU becomes the item. A
  product with several real variants needs one item per variant, which this
  version does not create.
- **No taxes.** Shopify tax lines are not mapped, and no tax template is set on
  the Sales Order. Set a default tax template in ERPNext, or add the mapping.
- **Discounts are text.** Order and line discounts end up in `remarks`, not as
  ERPNext discount rows, so the Sales Order total can be higher than the Shopify
  total when a discount was applied.
- **Draft documents only.** Existing Sales Orders are updated with `PUT`. Once a
  document is submitted, ERPNext will refuse the update; the tool reports the
  failure and moves on.
- **No images, no collections, no customers-only sync.** Customers are created
  as a side effect of an order.
- **Nothing is deleted.** A product removed in Shopify stays in ERPNext.
- **Customers match by name.** Two different customers with the same name in
  ERPNext will be treated as one.
- **Rate limits.** Shopify allows about two requests per second per store. The
  client retries `429` and `5xx` with backoff, but a very large catalogue will
  still take a while.

## Ideas for later

- `--since` to sync only orders changed after a timestamp
- variant level items
- mapping Shopify tax lines to an ERPNext tax template
- a `customers` subcommand
- a GitHub Actions job that runs the tests on push

## Contributing

See `CONTRIBUTING.md`. Bug reports with a redacted payload are the most useful
thing you can send.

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
python3 examples/offline_demo.py orders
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

لو عايز الشحن يتحسب كبند في طلب البيع، حدد كود صنف الشحن:

```bash
ERPNEXT_SHIPPING_ITEM=SHIPPING python3 -m shopify_erpnext_sync orders
```

### حاجات مهمة

- كل مرة تشغّل الأمر تاني مش بيتكرر: الصنف بيتقارن بالـ SKU، وطلب البيع باسم
  الأوردر (`#1001`).
- الأداة بتقرأ من شوبيفاي وبتكتب في ERPNext بس، وما بتمسحش أي حاجة.
- كميات المخزون مش بتتزامن.
- مفيش أي توكنات جوه الملفات، كل الإعدادات من environment variables.
- الملف `sync-state.json` هو ذاكرة الأداة، ومتجاهل في `.gitignore` فمش هيروح
  على GitHub بالغلط.

### الاختبارات

```bash
python3 -m unittest -v
```

كل الاختبارات بتشتغل من غير إنترنت ومن غير أي توكن.
