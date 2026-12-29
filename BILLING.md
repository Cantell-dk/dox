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
  New card subscriptions are anchored to the first of the month (UTC), with
  Stripe's prorated initial invoice and full document quota; invoice orders use
  a whole-day pro rata first month, then normal monthly price. Renewal still
  requires a confirmed receipt. The checkout shows both the first and recurring
  amounts; card's initial quote is approximate until confirmation. Card
  checkout is unavailable immediately before the anchor if the prorated charge
  is below the provider minimum or a checkout session would expire after the
  anchor. Customers can schedule cancellation directly in Dox, to the end of
  the confirmed period. Only the account owner may do so, and only the matched
  Stripe subscription ID is updated. The restricted API key requires Checkout
  Sessions, Customer Portal and Subscriptions write; no refund or payout access.
  The customer portal is used solely for changing payment details. Existing
  paid periods and non-expiring extra credits remain available after scheduling
  cancellation. Refunds/disputes are held for reconciliation.
- Uniconta requires commercial mode, `CANTELL_UNICONTA_ENABLED=1`,
  `CANTELL_UNICONTA_USERNAME`, `CANTELL_UNICONTA_PASSWORD`,
  `CANTELL_UNICONTA_COMPANY`, `CANTELL_UNICONTA_ITEM_MAP` (JSON mapping the
  stable Dox plan IDs to distinct Uniconta service items), item group,
  debtor group, and payment terms. The approved map is held in deployment
  configuration. Both card purchases and invoice purchases create **sales
  orders only**, including each confirmed recurring monthly payment or credit
  renewal. Dox never generates, posts, or sends Uniconta invoices. The write
  boundary permits only debtor creation and sales-order creation; the
  Uniconta user requires no journal-posting or item-creation rights.
  A credit purchase is submitted directly, without admin approval, and
  receives its entitlement only after Uniconta independently confirms the
  order and exact item, quantity, and price. Card entitlement is granted by
  the signed verified Stripe receipt; that same transaction durably queues
  the corresponding order, including each renewal. Card orders include a
  prominent paid-via-Stripe note and receipt reference. The accounting team
  invoices manually and reconciles the already-received Stripe payment;
  Dox never posts payments or attempts a second charge. Ambiguous writes,
  missing or conflicting debtor data, and EAN require manual review; never
  blindly retry a provider write. Danish addresses, DKK and 25% exclusive VAT
  apply. The actual tenant permissions, debtor/order field values, payment
  marker and tax must be confirmed before commercial launch.
- At the first commercial launch, explicitly set
  `CANTELL_GRANDFATHER_ON_LAUNCH=1` to preserve all prelaunch accounts once.
  New standard registrations require e-mail verification when commercial
  mode is enabled. Existing, police, administrators and Pilot are exempt.

Store all secrets as Azure Key Vault-backed Container App secret references.
Do not place secrets in the repository, documentation, shell history, or logs.
Use narrowly scoped provider credentials and verify the actual company and
Stripe mode. Test actual Checkout and signed test webhooks, sales-order creation,
mail, monthly rollover, cancellations/refunds and reconciliation before enabling
live charging. Never test by posting a real invoice or charging a real card. This phase is gated; absent configuration no funds are charged
and no invoices are posted. Do not equate mocked provider tests with production
provider acceptance.

Tests: normal unit tests, signed provider fixture tests, and CI's private
browser-rendered PDF download test. The browser does not receive the clean
official PDF before quota authorization. As with all web apps, this does not
prevent someone from independently recreating a form from their own data.
