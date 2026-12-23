# Security

## Reporting a problem

Report a security problem privately. Open the Security tab of the repository:

**https://github.com/AmrElsisi7/shopify-erpnext-sync/security**

and use "Report a vulnerability". That form reaches the maintainer privately.

If you cannot use that form, email **123840873+AmrElsisi7@users.noreply.github.com**,
the address on this repository's commits, which GitHub forwards to the
maintainer.

Please do not open a public issue for anything that could expose a token, a
customer record or a live ERPNext site.

Include what you did, what happened, and the version from
`python3 -m shopify_erpnext_sync --version`. A redacted payload is welcome; a
real access token is not.

You can expect an acknowledgement within a few days. Once a fix is ready it is
released as a patch version with a note in `CHANGELOG.md`.

## What this tool holds

- **Credentials.** A Shopify Admin API access token, and either an ERPNext API
  token or an API key and secret. They are read from environment variables or a
  JSON config file that you control. The tool never writes a credential to disk,
  never logs one, and `--print-config` shows them as `***`.
- **Business data.** Product and order payloads pass through the tool's memory
  on their way from Shopify to ERPNext. Nothing is uploaded anywhere else: there
  is no telemetry, no analytics and no third-party service.
- **The state file** (`sync-state.json`) holds SKUs, ERPNext document names and
  variant ids. No personal data beyond what an order name or a customer name
  implies.

## What to keep out of a bug report

Tokens, API keys and secrets, customer names, emails, phone numbers, addresses
and anything from a live production database. Replace them with placeholders
before pasting a payload.

## Supported versions

Security fixes land on the latest release. As of 0.2.0 that is Python 3.9 and
newer.

## What the tool does on purpose

- It writes to ERPNext only; Shopify is read-only for this tool.
- It never deletes a document in ERPNext.
- Stock moves only with `--stock`, and even then the Stock Entries are drafts
  unless `--stock-submit` is passed.
