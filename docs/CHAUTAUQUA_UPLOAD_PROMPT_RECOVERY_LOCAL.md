# Chautauqua upload prompt recovery — local changes

Task: `20261130-6767ee2a`; owner: `codex-chautauqua-20261130-f6a5fec0`.

The supplied screenshot shows “Chautauqua Horse Racing Wall Art” taking longer,
with a request to check Companion. It does not contain ChatGPT's rejection,
tool response, product ID or execution transcript. The user reports that the
block concerned updating an existing product. The precise remote failure is
therefore unconfirmed; no production records or customer data were queried.

Code inspection found two relevant prompt problems:

- Smart Upload's new-design path demanded a supplied ID even when read-only
  catalogue inspection could establish the unique exact original. It now permits
  bounded media-only recovery after verifying that identity, preserving commercial
  values, copy and edition history. Similar subject/title matches remain insufficient.
- The outer automatic handoff selected update instructions only from
  `upload_intent`, ignoring an explicit UPDATE mode. It now uses the same mode
  resolver as the inner prompt, so UPDATE never receives create-first instructions.

Existing-product continuation now explicitly covers selected scope, stable IDs,
partial results, narrow writes, readback, preservation and unnecessary repeated
confirmation. It does not override actual tool permissions, approvals or safety
rejections. Explicit refresh targets and stale-revision checks remain mandatory.
Missing or conflicting identity still requires resolution; it cannot safely be
converted into unconditional success. Saved template additions cannot grant
permissions beyond the selected workflow.

Shopify supports adding media to an existing product through productUpdate:
[Shopify Admin API 2026-04 documentation](https://shopify.dev/docs/api/admin-graphql/2026-04/mutations/productUpdate).
No new GraphQL operations, API calls or services were added here.

Validation: `python -m pytest tests/test_product_upload_compact.py tests/test_design_review_smart_upload.py tests/test_product_upload_live_edition_prompt.py tests/test_product_upload_prompts.py tests/test_product_upload_modes.py -q`
returned **84 passed, 2 skipped, 32 subtests passed**. The two existing tests
require optional local integration fixtures. One existing Starlette/httpx
deprecation warning remains. Tests include both explicit UPDATE and Smart refresh
handoffs, exact catalogue recovery, mode publication and prompt-size contracts.

No commit, push, deployment, production mutation or live retry was performed.
These prompt changes affect newly generated prompts only after approved
integration/deployment. Existing ChatGPT messages are not rewritten. A separate
copyable recovery addendum is provided for the user to inspect and submit in the
original ChatGPT conversation.
