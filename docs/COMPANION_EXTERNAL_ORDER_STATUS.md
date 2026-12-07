# Companion: externally completed order recovery

An operator can finish an existing Prodigi order after Companion has stopped on
a product-selection or upload handoff. The supplier can then be paid and in
production while the OS still holds the earlier preparation failure and has not
completed its independent customer certificate job.

The existing GET-only reconciliation pins the order, item, merchant references,
quantity, product and attached asset before retiring that stale failure. It
records an external submission fence, preserves history and starts independent
certificate recovery. It does not replay fulfilment or claim that historical
automatic artwork QA passed. This recovery was observed completing successfully
during diagnosis; no new supplier submission or payment was requested.

## Changes in this task

- Use the same certificate-completion signal in the table and detail checklist.
  A recovered certificate can be complete while production continues and earlier
  automatic QA remains unconfirmed.
- Label an existing submitted order's link **View Prodigi order**. Preserve
  **Approve edition** for drafts and **View held order** for customer requests.
- After an externally fulfilled order enters a hold, cancellation or failure,
  record the verified new supplier state instead of treating it as a failed GET
  and continuing to display the old production status. Preserve its submission
  fence and any existing certificate. Terminal failures need review, with no
  full reset or automatic resubmission.
- Keep server pagination and browser filtering consistent: a supplier failure or
  current execution error takes priority over stale certificate/success labels.
- Reject unknown supplier states, draft regressions and identity/artwork changes
  without overwriting the last confirmed supplier state.

Prodigi's **Image pending** preview and OS certificate status are separate from
the supplier's production state. This patch does not infer print QA from a
thumbnail, remove asset identity checks or assert why Prodigi has not rendered a
preview.

## Validation

All fixtures are synthetic. PostgreSQL tests use disposable local PGlite; live
customer records and production credentials are not used in development tests.

- `python -B -m pytest -q tests/test_prodigi_external_status.py tests/test_prodigi_status_sync.py tests/test_orders_external_certificates.py tests/test_orders_prodigi_grid.py`: 77 passed.
- `python -B -m pytest -q tests/test_orders_feed.py`: 22 passed; existing Starlette test-client deprecation warning.
- `node --test tests/test_orders_grid_ui.cjs`: 11 passed.
- `node --test tests/test_orders_live_feed.cjs tests/test_orders_pagination.cjs tests/test_orders_row_patching.cjs`: 18 passed.
- Component inline JavaScript and grid core syntax checks passed.
- Studio Verify checks syntax, Studio contracts, changed-file secret patterns and whitespace.

Task `20261205-0a555142` remains local and uncommitted. Applying this patch to the
live app requires separate release authorization under AGENTS.md.
