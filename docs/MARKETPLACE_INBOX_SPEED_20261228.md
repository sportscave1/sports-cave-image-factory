# Marketplace customer inbox read consolidation

The actual private inbox reads at most 100 member indexes, then independently
fetches every thread. A populated baseline in the reviewed network-isolated
Docker preview exercises real PostgreSQL, ChatStore.inbox, customer HTML and
opening the oldest indexed conversation. The baseline makes 103 SELECTs per
100-thread inbox, including account, pending seller claims and member indexes.
This is distinct from the completed staff listing selector and public photos.

Plan: measure seven alternating paired empty/1/10/100/125-thread workloads;
replace only indexed thread reads with one parameterised bounded primary-key
query; preserve index ordering/duplicates, missing rows, membership filtering,
public projection and errors. Seller claim transactions, authentication, read
receipts, notifications, message pagination and mutations remain unchanged.
Require at least 20% populated store latency reduction, 103 to 4 SELECTs,
improved actual private inbox route median, less than 1ms small-workload overhead,
strict desktop/mobile pixel and output parity, access/failure/retry and concurrent
independent-session checks. No cache, schema, index, provider or UI change.

Release only the exact clean tested commit using the installed protected
launcher, fresh-main two-tree guard and normal release checks. Verify existing
Render services, CI, exact revision, health and permitted read-only live routes.
Rollback reverts the focused inbox hunk; no persistent data migration exists.
Synthetic results describe the stated workload, not a populated production gain.
