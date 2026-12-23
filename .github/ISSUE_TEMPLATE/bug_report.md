---
name: Bug report
about: Something synced wrongly, or did not sync at all
title: ""
labels: bug
---

## What happened

<!-- One or two sentences. What did you expect, and what did you get? -->

## Which command

```bash
# the exact command line, with tokens replaced by xxx
python3 -m shopify_erpnext_sync ...
```

## Which API and version

- [ ] `--api rest` (default)
- [ ] `--api graphql`
- Python version:
- Tool version (`python3 -m shopify_erpnext_sync --version`):
- ERPNext version, if the write side is involved:

## The record that went wrong

Paste the smallest Shopify payload that shows the problem, **with tokens,
customer names, emails, phone numbers and addresses replaced by placeholders**.
A redacted payload is worth more than a description.

```json
{}
```

And what arrived in ERPNext, if anything:

```json
{}
```

## Log output

Run again with `-v` and paste the lines for the failing record. If you used
`--dry-run`, say so: a dry-run problem is almost always a mapping problem, not a
connection problem.

```
```

## Checklist

- [ ] I ran `python3 -m unittest -v` on this checkout and it passed
- [ ] I removed every token, password and personal detail from what I pasted
- [ ] I checked the README section on the feature involved
