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
