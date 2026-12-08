# Gallery sport classification — 9 December 2026

The Design Studio legacy-artwork reader sorts the same 103 sport aliases for
every PSD. The taxonomy is constructed once from versioned constants; repository
reference review found no runtime registry mutation or registration API. Prepare
its stable longest-label ordering once at module initialization. Matching,
normalization, defaults, ambiguity, collections and all gallery actions retain
their existing behavior. This adds a bounded tuple of 103 existing pairs; it adds
no cache entries, database reads/writes, provider requests or retained artwork.

## Phases and acceptance

1. Reconcile prior Speed releases and current main; profile populated legacy PSD
   metadata in the network-isolated Docker preview. Record server CPU separately
   from provider listing, browser rendering and deployment/network time.
2. Remove repeated sorting. Compare exact previous-revision outputs across every
   alias pair, unknown labels, mixed sports, Unicode and defaults. Require seven
   comparable 500-row samples, lower median metadata cost and identical outputs.
3. Exercise real gallery rendering with 60 synthetic artworks at desktop/mobile
   widths, three browser sessions per revision/width. Require every expected card
   and queue control, identical visual output, selection/refresh/reload behavior,
   access denial, listing timeout/recovery and bounded concurrent readers/soak.
   Browser timings include Streamlit/browser overhead; a metadata improvement is
   not a claim of equivalent page-wide or production latency improvement.
4. Run focused disposable PostgreSQL and UI tests without skipped database cases,
   normal offline release validation, topology and current-main fence. Publish
   only the clean exact tested commit; verify terminal deployment revision,
   health and read-only live workflow on the existing services. Never exercise
   publication, generation or provider writes as production tests.

The preview contract now explicitly prepares its synthetic account schema/admin
before reading it. The preview exporter includes the existing `os_ai` source
package required by current navigation; its workers, secrets, data and bytecode
remain excluded. No AI implementation or activation setting changes.

The provider-widget regression restores its choice through the keyed session
state API rather than AppTest's frontend event serialization. The latter kept
the old selection in the preview's Streamlit 1.65, while the local release
environment uses 1.58. Both still assert legacy alias normalization and persistence
across reruns. The isolated browser separately exercises real filter events.
Native checkbox inputs are covered by keyboard selection; the gallery's visual
labels can intercept direct automation clicks on their underlying inputs.
Visual acceptance checks every card title and its geometry exactly. Screenshot
comparison permits at most 100 pixels per viewport differing by at most one RGB
level, accounting for observed rounded-border rasterization; any larger change
fails. Focus/caret artifacts are excluded consistently from both variants.

Raw profiles, screenshots and fixture logs stay in the owned task's ignored
`output/daily-speed` directory. Only compact validated evidence enters the daily
report. Aggregate storage review grants no authority to delete shared records.
Unused-import scan findings in gallery code are retained pending separate proof;
no feature, dependency, asset, migration, recovery or access check is removed.

Rollback is a focused revert of the fixed alias ordering after normal validation;
there are no schema migrations, data transformations or provider effects.
