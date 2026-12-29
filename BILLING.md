# Cantell Dox — billing foundation

## Phase 1 (manual, no charging)

- Existing/new unassigned accounts remain open (pilot). No automatic migration to a paid plan. Administrator and police profiles are exempt. A team shares one entitlement; its owner requests orders. A managed user leaving a team requires an explicit new entitlement; the team's account and ledger follow a transfer of ownership.
- The active subscription stores the agreed name, monthly allowance, and price in integer DKK øre. Periods are calendar months in Europe/Copenhagen. Included credits expire at month-end; extra credit grants carry forward. The current month's used included credits are not reset by plan changes.
- The user sends non-binding requests for a subscription or extra document packages, selecting future card or invoice payment. Invoice requests capture company, CVR/EAN (optional), invoice email and requisition. Admin approval activates entitlement or grants credits. It never indicates successful payment and never creates an invoice.
- Existing saved documents and their downloads/corrections are free. First successful save of a new ID records one usage event in the same serialized transaction as the PDF. Retries and deletion do not restore credits. Copying produces a new ID. Failed saves and pure previews do not debit a quota.
- Legacy generation analytics are kept separate. Statistics from this feature cover new finalized documents starting at deployment.
- Admin may configure access, grant extra credits with a note, create or hide packages, and handle requests. The example catalog is seeded once, not overwritten on restart.

## Phase 2 integration

Choose the card processor and invoice/accounting process before making the feature commercial. Use a provider's hosted checkout; do not store card data. Extend orders with immutable payment events, signed webhooks with idempotent provider event IDs, paid/failed/refunded states, invoice/Uniconta references and reconciliation. The subscription's entitlement and usage ledger stay independent of these adapters. Store secrets outside the app (Azure Key Vault / managed identity). Do not grant paid access on a browser redirect alone. Define cancellation, upgrade/downgrade, refund, tax/EAN, renewal, and notification policies before going live. Do not equate manual approval with payment.

**Paid export security:** the current Dox PDF renderer creates PDFs in the browser. The official save/export endpoint enforces the quota and requires a successful transaction, but this design cannot prevent a technically proficient client from extracting the raw PDF from browser internals or bypassing the intended workflow. Move final PDF rendering/delivery behind an authenticated, quota-authorized server endpoint and use a server-rendered, watermarked preview before accepting actual payment. For robust commercial protection, document finalization must bind the content/version to a server-issued document ID and avoid reuse of an old ID for a different shipment. The current free-correction behavior deliberately retains an existing document identity.

Test: `python -m unittest discover -s tests -v`.

## Phase 2 — staged provider integrations and protected server rendering

The migration `grandfather-v1` runs once and permanently records every user
already present. Administrator, verified police, and administrator-assigned
Pilot profiles also have individually unlimited free usage. Pilot is not
available through public registration. A free user's access does not depend on
the team's subscription. New standard accounts remain open until the commercial
switch is enabled; no existing user is assigned a paid subscription.

The following switches are deliberately separate:
- `CANTELL_SERVER_PDF=1`: private, network-isolated Chromium rendering of
  validated snapshots using the same Dox templates. Only watermarked JPEG
  previews are returned until an authorized, transactional save. Preview
  tokens are bound to actor/owner/document and expire after 15 minutes.
  Existing PDFs remain downloadable. Commercial shipment changes must use
  a new document (copy); issuer/logo/signature corrections remain free.
- `CANTELL_COMMERCIAL_ENABLED=1`: new standard accounts require a quota.
  Startup refuses commercial mode unless server rendering is enabled.
- Stripe requires `CANTELL_STRIPE_MODE` (test/live),
  `CANTELL_STRIPE_SECRET_KEY`, `CANTELL_STRIPE_WEBHOOK_SECRET`, and a verified
  Danish exclusive tax-rate identifier `CANTELL_STRIPE_TAX_RATE_ID`.
  Live Stripe cannot be enabled before commercial and server PDF modes.
  Register `/api/payments/stripe/webhook` with API version 2024-06-20.
  Events: checkout.session.completed, checkout.session.async_payment_succeeded,
  checkout.session.expired, invoice.paid, invoice.payment_failed,
  customer.subscription.deleted, charge.refunded, charge.dispute.created.
  Only signed, matching payment receipts grant quota; retries are idempotent.
  Stripe subscriptions use their actual confirmed monthly payment period (not
  an unchecked calendar reset). Configure the Billing Portal for cancellation
  and payment method management. Refunds/disputes are held for reconciliation.
- Uniconta requires commercial mode, `CANTELL_UNICONTA_ENABLED=1`,
  `CANTELL_UNICONTA_USERNAME`, `CANTELL_UNICONTA_PASSWORD`,
  `CANTELL_UNICONTA_COMPANY`, `CANTELL_UNICONTA_ITEM_MAP` (JSON mapping the
  stable Dox plan IDs to distinct Uniconta service item numbers),
  `CANTELL_UNICONTA_ITEM_GROUP` (approved service item group),
  `CANTELL_UNICONTA_DEBTOR_GROUP`, `CANTELL_UNICONTA_PAYMENT_TERMS`.
  The map must contain all four default plan IDs. An unmapped new plan fails
  closed and does not create invoices. Keep the actual tenant's item mapping
  in its deployment configuration, not the public source code.
  Initial invoice requests are reviewed by an administrator. The worker uses
  a unique order marker, verifies a Danish debtor and the configured service
  item for the specific plan and its group, creates an order and posts an invoice via Uniconta Web API. Entitlement
  begins only after the invoice is independently queried and confirmed. At
  calendar month rollover previously approved invoice subscriptions renew until
  cancelled. Ambiguous writes are reserved for manual review (never auto-retry).
  EAN, non-Danish VAT and currency, or conflicting debtor data require manual
  review. The Uniconta field mappings, tenant-specific configuration, actual
  posting and mail delivery MUST be validated in a test company before enabling
  production. Stripe payment settlement/accounting reconciliation with Uniconta
  is not implemented by the invoice queue; decide this with Cantell accounting.

Store all secrets as Azure Key Vault-backed Container App secret references.
Do not place secrets in the repository, documentation, shell history, or logs.
Use narrowly scoped provider credentials and verify the actual company and
Stripe mode. Test actual Checkout and signed test webhooks, invoice creation,
mail, monthly rollover, cancellations/refunds and reconciliation before enabling
live charging. This phase is gated; absent configuration no funds are charged
and no invoices are posted. Do not equate mocked provider tests with production
provider acceptance.

Tests: normal unit tests, signed provider fixture tests, and CI's private
browser-rendered PDF download test. The browser does not receive the clean
official PDF before quota authorization. As with all web apps, this does not
prevent someone from independently recreating a form from their own data.
