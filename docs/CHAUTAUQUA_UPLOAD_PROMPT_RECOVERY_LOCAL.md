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

The initial prompt-only investigation made no production changes. The user then
authorised investigation of the stuck upload, its handoff and a live release.
Existing ChatGPT messages are not rewritten. A separate copyable recovery
addendum remains available for the original ChatGPT conversation.

## Confirmed mapping blocker and repair

Live read-only investigation on 30 November found the upload at stage 5, already
published. Its mapping error was “This product or PSD already has preparation
work.” The authoritative product-to-file relationship existed, but pointed at
the file's earlier live path. An October Auto Editions `Needs PSD Repair` queue
record retained an older revision and content hash. The new approved revision
was in Review. LIVE mode took the first-attachment preparation-hold path instead
of the revision-refresh path.

The mapping service now recognises the verified Publish Now package's exact
existing product/file association and uses the existing locked refresh workflow.
It does not infer association from the title. It requires an administrator,
unchanged source/package, matching target, unchanged mapping snapshot, consistent
active edition run, no conflicting file mapping, no other upload hold, and no
active preparation/render/reset/replacement work. The verified Dropbox move,
mapping audit and current-revision Auto Editions admission retain their existing
transaction and lost-response recovery. Older preparation assets remain stored.

Regression cases cover LIVE-mode same-file recovery, a lost Dropbox move reply,
an already-moved source, active preparation waits, rejection of unverified or
different-file recovery, and the existing explicit-refresh safeguards.

Production baseline: edition run `912e751e-e083-48dd-9b2c-04796e0da9c5`, edition
total 100, next number 51, sold 50, remaining 50, last assigned 50. The repair
must leave these values unchanged. No schema or infrastructure changes are part
of this release; deployment uses the existing canonical services from `main`.
