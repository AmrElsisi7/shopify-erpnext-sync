# Contributing

Thanks for looking. Small, focused changes are easiest to review.

1. Run the tests before and after your change: `python3 -m unittest -v`.
   They need no network and no credentials.
2. Keep the standard library only. A pull request that adds a dependency will
   be asked to explain why.
3. Add a fixture under `fixtures/` and a test for any new mapping rule. A
   recorded Shopify or ERPNext response is better than a hand-built dict,
   because it also documents the shape the API really sends.
4. Update `CHANGELOG.md` under an "Unreleased" heading.
5. If the change moves a field, update both tables: `README.md` and
   `docs/field-mapping.md`. They are the contract.

## Where things live

| Module | What it owns |
| --- | --- |
| `shopify_erpnext_sync/mapping.py` | pure Shopify JSON → ERPNext document functions |
| `shopify_erpnext_sync/variants.py` | variants: template, attributes, item codes |
| `shopify_erpnext_sync/taxes.py` | tax lines → Sales Taxes and Charges rows |
| `shopify_erpnext_sync/stock.py` | the delta and the Stock Entry it becomes |
| `shopify_erpnext_sync/graphql.py` | the GraphQL Admin API path |
| `shopify_erpnext_sync/sync.py` | orchestration: read, map, write |
| `shopify_erpnext_sync/erpnext.py` | the ERPNext REST calls |
| `shopify_erpnext_sync/cli.py` | flags, logging, exit codes |

The rule that keeps the tests cheap: mapping, variants, taxes and stock are pure
functions. No network, no files, no clock. Everything that talks to an API lives
in `erpnext.py`, `shopify.py`, `graphql.py` and `http.py`.

Bug reports are welcome, especially with the Shopify payload that caused the
problem, with tokens, customer names and emails replaced by placeholders.

Security problems have their own route: see `SECURITY.md`.
