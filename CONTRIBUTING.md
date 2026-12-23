# Contributing

Thanks for looking. Small, focused changes are easiest to review.

1. Run the tests before and after your change: `python3 -m unittest -v`.
   They need no network and no credentials.
2. Keep the standard library only. A pull request that adds a dependency will
   be asked to explain why.
3. Add a fixture under `fixtures/` and a test for any new mapping rule.
4. Update `CHANGELOG.md` under an "Unreleased" heading.

Bug reports are welcome, especially with the Shopify payload that caused the
problem, with tokens, customer names and emails replaced by placeholders.
