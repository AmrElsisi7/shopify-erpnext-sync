# Field mapping

This page is the detailed version of the tables in the README. It answers one
question: given a Shopify record, what exactly arrives in ERPNext?

The code that does the work lives in `shopify_erpnext_sync/mapping.py`,
`variants.py`, `taxes.py` and `stock.py`. Every function there is pure, so the
tables below and the code cannot drift apart without a test failing.

There are two shapes for a product in this tool:

- **flat** (version 0.1, and `--flat-items` today): one `Item` per product, from
  its first variant;
- **variant** (the 0.2 default): an `Item` template plus one `Item` per variant.

A product only takes the variant shape when it has at least two variants **and**
at least one real option, so a catalogue of single-variant products keeps exactly
the documents it had in 0.1.

## Products, flat shape: Shopify `product` → ERPNext `Item`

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
| `inventory_quantity` | not mapped here | With `--stock`, posted as a Stock Entry; see below |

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

## Products, variant shape: template plus one item per variant

One Shopify product with options becomes `1 + n` documents: the template, then
one Item per variant.

### The template

| Shopify field | ERPNext `Item` (template) | Transformation |
| --- | --- | --- |
| `<title-slug>-<product id>` | `item_code` | Built by the tool, for example `classic-tee-8100` |
| `title` | `item_name` | Cut to 140 characters |
| — | `has_variants` | Always `1` |
| — | `variant_based_on` | Always `"Item Attribute"` |
| `options[]` | `attributes[].attribute` | The option name, for example `Color`. The placeholder option `Title` is ignored |
| `options[].values` | `attributes[].attribute_values` | Joined with `", "`, for example `"Black, White"` |
| `product_type` / `ERPNEXT_ITEM_GROUP` | `item_group` | Same rule as the flat shape |
| `body_html` | `description` | HTML kept as it is |
| `status` | `disabled` | `active` → `0`, anything else → `1` |
| `vendor` | `brand` | Only when `ERPNEXT_SET_BRAND=1` |

The template carries no rate, no barcode and no weight: those belong to the
variants.

### Each variant

| Shopify field | ERPNext `Item` (variant) | Transformation |
| --- | --- | --- |
| `variants[].sku` | `item_code` | The SKU, or `<template>-<VALUE>-<VALUE>` when the variant has none |
| `title` + option values | `item_name` | `"Classic Tee - Black / M"`, cut to 140 characters |
| — | `variant_of` | The template item code |
| `option1`/`option2`/… (REST) or `selectedOptions` (GraphQL) | `attributes[].attribute_value` | One row per option, `{"attribute": "Color", "attribute_value": "Black"}` |
| `variants[].price` | `standard_rate` | Float |
| `variants[].barcode` | `barcode` | Omitted when empty |
| `variants[].weight` + `weight_unit` | `weight_per_unit` + `weight_uom` | Converted to Kg |
| `product.status` | `disabled` | The product's status, not the variant's |

A variant whose option values are missing is skipped with a warning, because
ERPNext cannot build a variant item without them.

### Item Attributes

ERPNext refuses a variant item whose attribute or attribute value does not
exist, so the tool makes sure they do, before it writes any item:

```json
{
  "doctype": "Item Attribute",
  "attribute_name": "Color",
  "item_attribute_values": [
    { "attribute_value": "Black", "abbr": "BLA" },
    { "attribute_value": "White", "abbr": "WHI" }
  ]
}
```

An existing `Item Attribute` is extended with any value a variant uses and the
record does not have yet. Nothing is ever removed from it.

### Worked example

Input, `fixtures/shopify_products_variants.json`, shortened:

```json
{
  "id": 8100,
  "title": "Classic Tee",
  "status": "active",
  "options": [
    { "name": "Color", "values": ["Black", "White"] },
    { "name": "Size", "values": ["M", "L"] }
  ],
  "variants": [
    { "id": 91001, "sku": "TEE-BLK-M", "price": "199.00", "option1": "Black", "option2": "M" },
    { "id": 91003, "sku": "", "price": "209.00", "option1": "White", "option2": "M" }
  ]
}
```

Output, two of the five documents:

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
  ]
}
```

```json
{
  "doctype": "Item",
  "item_code": "classic-tee-8100-WHITE-M",
  "item_name": "Classic Tee - White / M",
  "variant_of": "classic-tee-8100",
  "attributes": [
    { "attribute": "Color", "attribute_value": "White" },
    { "attribute": "Size", "attribute_value": "M" }
  ],
  "standard_rate": 209.0
}
```

The second document is the variant with no SKU: its item code is built from the
template and its attribute values.

## Orders: Shopify `order` → ERPNext `Sales Order`

| Shopify field | ERPNext field | Transformation |
| --- | --- | --- |
| `name` | `po_no` | The upsert key, for example `#1001` |
| `customer.first_name` + `customer.last_name`, else `email` | `customer` | Looked up by `customer_name`, created as an Individual when missing |
| `created_at` | `transaction_date` | Date part only, in the order's own timezone |
| `created_at` + `--delivery-days` (7) | `delivery_date` | A default, not a promise |
| `currency` | `currency` | Omitted when empty |
| `line_items[].sku` | `items[].item_code` | Lines without a SKU are skipped, with a warning |
| `line_items[].variant_id` | `items[].item_code` | Fallback when the line has no SKU: the state file knows which item that variant became |
| `line_items[].quantity` | `items[].qty` | Lines with quantity `0` are skipped |
| `line_items[].price` | `items[].rate` | |
| `quantity × price` | `items[].amount` | Rounded to 2 decimals |
| `line_items[].name` | `items[].description` | Falls back to `title`, cut to 140 characters |
| `shipping_lines[].price` | extra line with `item_code = ERPNEXT_SHIPPING_ITEM` | Only when that variable is set and the amount is above zero |
| `tax_lines[]` | `taxes[]` | Only when an Account Head is configured; see below |
| `total_price`, `total_discounts`, `note`, the tax total | `remarks` | Plain text summary, cut to 1000 characters |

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

## Taxes: Shopify `tax_lines[]` → ERPNext `taxes[]`

| Shopify field | ERPNext field | Transformation |
| --- | --- | --- |
| `tax_lines[].title` | `description` | With the rate: `VAT (14%)` |
| `tax_lines[].rate` | `rate` | Shopify sends a fraction (`0.14`), ERPNext wants a percentage (`14.0`) |
| `tax_lines[].price` | `tax_amount` | The order-level amount, rounded to 2 decimals |
| configured account | `account_head` | From `--tax-account`, or `erpnext_tax_accounts[title]` |

Fixed on every row: `charge_type = "Actual"`, `category = "Total"`,
`add_deduct_tax = "Add"`. `total` is a running sum on top of the posted line
amounts (the items, plus the shipping line when one is posted).

Input, `fixtures/shopify_orders_taxed.json`:

```json
"tax_lines": [
  { "title": "VAT", "rate": 0.14, "price": "50.00" },
  { "title": "Shipping tax", "rate": 0.2, "price": "10.00" }
]
```

Output with `--tax-account "VAT - NC"` and no shipping line:

```json
"taxes": [
  { "charge_type": "Actual", "account_head": "VAT - NC", "description": "VAT (14%)",
    "tax_amount": 50.0, "total": 747.0, "category": "Total", "add_deduct_tax": "Add", "rate": 14.0 },
  { "charge_type": "Actual", "account_head": "VAT - NC", "description": "Shipping tax (20%)",
    "tax_amount": 10.0, "total": 757.0, "category": "Total", "add_deduct_tax": "Add", "rate": 20.0 }
]
```

### The three documented defaults

| Situation | What the tool does | Why |
| --- | --- | --- |
| No Account Head configured | No `taxes` rows, and a warning on the order | ERPNext rejects an unknown Account Head, and a wrong-but-existing one silently misstates the books. Guessing is worse than skipping |
| Shopify reports no tax | No `taxes` rows, and `no tax reported by Shopify` in `remarks` | The document shows why it has no tax instead of looking as if tax was forgotten |
| `taxes_included: true` | No `taxes` rows, and a warning | The item rates already contain the tax, so an `Actual` row would count it twice |

## Stock: Shopify `inventory_quantity` → ERPNext `Stock Entry`

Only with `--stock`. ERPNext stock is a ledger, so the push posts the
difference, never an absolute number:

```
delta = Shopify inventory_quantity - ERPNext Bin actual_qty
```

| delta | Document | Warehouse field | Valuation |
| --- | --- | --- | --- |
| `> 0` | `Stock Entry`, `stock_entry_type = "Material Receipt"` | `t_warehouse` | `basic_rate` = the Shopify price |
| `< 0` | `Stock Entry`, `stock_entry_type = "Material Issue"` | `s_warehouse` | none |
| `0` | nothing | — | — |

Example:

```json
{
  "doctype": "Stock Entry",
  "stock_entry_type": "Material Receipt",
  "purpose": "Material Receipt",
  "posting_date": "2026-12-23",
  "items": [
    { "item_code": "TEE-BLK-M", "qty": 7.0, "t_warehouse": "Stores", "basic_rate": 199.0 }
  ],
  "remarks": "Shopify inventory 12.0 -> ERPNext 5.0 (Material Receipt 7.0)"
}
```

The entries are drafts unless `--stock-submit` is passed. A draft moves nothing
in ERPNext until somebody submits it, which is the point: a wrong warehouse or a
stale Shopify quantity cannot change stock on its own.

## Deliberately ignored

| Shopify field | Why |
| --- | --- |
| `images`, `image` | Images need a public URL or a file upload. Not part of this version |
| `tags`, `handle`, `published_at` | No obvious ERPNext home without custom fields |
| `discount_codes`, `total_discounts` as an amount | Discounts are in `remarks` as text. Posting them needs ERPNext discount rows and an account |
| `fulfillments`, `refunds`, `cancelled_at` | This tool creates drafts. Fulfilment and returns belong to ERPNext's own workflow |
| `metafields` | No generic target field |
| Shopify locations | The stock push uses one warehouse, named once. Locations are not mapped |

## Changing the mapping

1. Add the rule in the module that owns it: `mapping.py`, `variants.py`,
   `taxes.py` or `stock.py`.
2. Add a fixture in `fixtures/` if the shape is new.
3. Add or update a test in the matching `tests/test_*.py`.
4. Update the table in this file and in the README.

If the change is about which ERPNext field an existing value goes to, that is a
breaking change for anyone who already synced: note it in `CHANGELOG.md`.
