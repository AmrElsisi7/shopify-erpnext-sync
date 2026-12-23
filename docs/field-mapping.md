# Field mapping

This page is the detailed version of the two tables in the README. It answers
one question: given a Shopify record, what exactly arrives in ERPNext?

The code that does the work is `shopify_erpnext_sync/mapping.py`. Every function
there is pure, so the tables below and the code cannot drift apart without a
test failing.

## Products: Shopify `product` → ERPNext `Item`

| Shopify field | ERPNext field | Transformation |
| --- | --- | --- |
| `variants[0].sku` | `item_code` | Trimmed. This is the upsert key. If no variant has a SKU, `<title-slug>-<product id>` is used instead |
| `title` | `item_name` | Trimmed, cut to 140 characters, falls back to the item code |
| `product_type` | `item_group` | Only when `ERPNEXT_USE_PRODUCT_TYPE=1`. Empty `product_type` falls back to `ERPNEXT_ITEM_GROUP` |
| `variants[0].price` | `standard_rate` | Float |
| `variants[0].barcode` | `barcode` | Omitted when empty |
| `vendor` | `brand` | Only when `ERPNEXT_SET_BRAND=1`. The Brand record must exist in ERPNext |
| `body_html` | `description` | HTML kept as it is |
| `status` | `disabled` | `active` → `0`, anything else → `1` |
| `variants[0].weight` + `weight_unit` | `weight_per_unit` + `weight_uom` | Converted to kilograms, omitted when the weight is `0` or the unit is unknown |
| `inventory_quantity` | not mapped | See "Deliberately ignored" below |

Fixed values written on every item: `stock_uom = "Nos"`, `is_stock_item = 1`.

Weight conversion factors:

| Shopify unit | Factor to Kg |
| --- | --- |
| `kg` | 1 |
| `g` | 0.001 |
| `lb` | 0.45359237 |
| `oz` | 0.028349523125 |

### Worked example

Input, `fixtures/shopify_products.json`, first product:

```json
{
  "id": 8001,
  "title": "Organic Cotton T-Shirt",
  "product_type": "Apparel",
  "vendor": "Cairo Threads",
  "status": "active",
  "body_html": "<p>Soft 180gsm cotton tee.</p>",
  "variants": [
    {
      "sku": "TSHIRT-BLK-M",
      "price": "249.00",
      "barcode": "8901234567890",
      "weight": 0.2,
      "weight_unit": "kg"
    }
  ]
}
```

Output with the default settings:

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
```

`item_group` stays `Products` because `ERPNEXT_USE_PRODUCT_TYPE` is off. With it
on, the group would be `Apparel`, and that Item Group has to exist in ERPNext or
the insert is rejected.

## Orders: Shopify `order` → ERPNext `Sales Order`

| Shopify field | ERPNext field | Transformation |
| --- | --- | --- |
| `name` | `po_no` | The upsert key, for example `#1001` |
| `customer.first_name` + `customer.last_name`, else `email` | `customer` | Looked up by `customer_name`, created as an Individual when missing |
| `created_at` | `transaction_date` | Date part only, in the order's own timezone |
| `created_at` + `--delivery-days` (7) | `delivery_date` | A default, not a promise |
| `currency` | `currency` | Omitted when empty |
| `line_items[].sku` | `items[].item_code` | Lines without a SKU are skipped, with a warning |
| `line_items[].quantity` | `items[].qty` | Lines with quantity `0` are skipped |
| `line_items[].price` | `items[].rate` | |
| `quantity × price` | `items[].amount` | Rounded to 2 decimals |
| `line_items[].name` | `items[].description` | Falls back to `title`, cut to 140 characters |
| `shipping_lines[].price` | extra line with `item_code = ERPNEXT_SHIPPING_ITEM` | Only when that variable is set and the amount is above zero |
| `total_price`, `total_discounts`, `note` | `remarks` | Plain text summary, cut to 1000 characters |

`company` is only sent when `ERPNEXT_COMPANY` is set. Leaving it out lets ERPNext
pick its default company, which is right for a single-company site.

### Worked example

Input, `fixtures/shopify_orders.json`, first order (shortened):

```json
{
  "name": "#1001",
  "email": "mona@example.com",
  "created_at": "2026-12-01T09:12:44-05:00",
  "currency": "EGP",
  "total_price": "747.00",
  "total_discounts": "0.00",
  "note": "Please call before delivery",
  "customer": { "first_name": "Mona", "last_name": "Hassan", "email": "mona@example.com" },
  "line_items": [
    { "sku": "TSHIRT-BLK-M", "quantity": 2, "price": "249.00", "title": "Organic Cotton T-Shirt",
      "name": "Organic Cotton T-Shirt - Black / M" },
    { "sku": "MUG-01", "quantity": 1, "price": "199.00", "title": "Enamel Mug", "name": "Enamel Mug" }
  ],
  "shipping_lines": [{ "title": "Standard delivery", "price": "50.00" }]
}
```

Output with `ERPNEXT_SHIPPING_ITEM=SHIPPING`:

```json
{
  "doctype": "Sales Order",
  "customer": "Mona Hassan",
  "po_no": "#1001",
  "transaction_date": "2026-12-01",
  "delivery_date": "2026-12-08",
  "items": [
    { "item_code": "TSHIRT-BLK-M", "item_name": "Organic Cotton T-Shirt",
      "description": "Organic Cotton T-Shirt - Black / M", "qty": 2.0, "rate": 249.0, "amount": 498.0 },
    { "item_code": "MUG-01", "item_name": "Enamel Mug", "description": "Enamel Mug",
      "qty": 1.0, "rate": 199.0, "amount": 199.0 },
    { "item_code": "SHIPPING", "item_name": "Shipping", "description": "Standard delivery",
      "qty": 1, "rate": 50.0, "amount": 50.0 }
  ],
  "currency": "EGP",
  "remarks": "Shopify order #1001; total EGP 747.0; shipping 50.0; note: Please call before delivery"
}
```

The item codes must already exist in ERPNext. This tool syncs items from
Shopify products, so a SKU that only ever appears on an order (a gift card, a
custom line, a shipping item) has to be created in ERPNext once by hand, or the
Sales Order insert is rejected for that order.

## Deliberately ignored

| Shopify field | Why |
| --- | --- |
| `inventory_quantity`, `inventory_levels` | Stock in ERPNext is a ledger. Overwriting it from a catalogue would break valuation |
| `images`, `image` | Images need a public URL or a file upload. Not part of a first version |
| `tags`, `handle`, `published_at` | No obvious ERPNext home without custom fields |
| `total_tax`, `tax_lines` | Needs an ERPNext tax template choice, which is a business decision, not a mapping |
| `discount_codes`, `total_discounts` as an amount | Discounts are in `remarks` as text. Posting them needs ERPNext discount rows and an account |
| `fulfillments`, `refunds`, `cancelled_at` | This tool creates drafts. Fulfilment and returns belong to ERPNext's own workflow |
| `variants[1:]` | One item per product in this version. Multi-variant products need a decision about naming |
| `metafields` | No generic target field |

## Changing the mapping

1. Add the rule in `shopify_erpnext_sync/mapping.py`.
2. Add a fixture in `fixtures/` if the shape is new.
3. Add or update a test in `tests/test_mapping.py`.
4. Update the table in this file and in the README.

If the change is about which ERPNext field an existing value goes to, that is a
breaking change for anyone who already synced: note it in `CHANGELOG.md`.
