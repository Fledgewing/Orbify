# Refresh recovery regression

The M8C log's first relevant failure is `SQLITE_BUSY` during `endTransaction()` in
`storage()`'s legacy retirement. Android has already unwound its session when native
COMMIT fails. SQLite retains the uncommitted transaction; the next BEGIN reports
`cannot start a transaction within a transaction`. This is distinct from a helper
joining an active CacheStore transaction, which the existing ownership monitor handles.

`CacheCommitFailureTest` holds a deferred reader snapshot on Android's native SQLite,
forces that commit failure, releases the snapshot, then calls storage again with a
legacy catalog present. Before this fix it reproduces the exact nested-transaction
exception. Afterward it succeeds: the shared CacheSql owner invalidates and closes
any failed outer transaction's connection before another cache operation can use it.
All callers (legacy retirement, storage eviction, cache observations, patches, cover
retention, mirror batches, generation publication and schema initialization) use this
owner. A nested helper's error still poisons its outer transaction; disposal happens
only after the outer delegate has unwound.

The plugin retains a single paused indicator through automatic attempts. Failure
reasons are bounded descriptions, never raw URLs or exception messages. Delays are
60, 120, 240, 480 and 900 seconds, followed by a pause requiring explicit Full refresh.
Home, wake and network events obey the deadline. An explicit action clears it.
Navigation does not own, stop or replace the companion job.

85% is a phase boundary before local indexing/publication, not 85% of elapsed time.
Indexing now commits at most 50 books per batch and reports actual row counts through
85–87%; publication reports rows through 87–89%. The bulk indicator estimates only
remaining work in the measured phase, excluding time spent waiting at the reading
gate. It does not extrapolate a restored percentage into a whole-run ETA. Unknown
phase totals have no ETA. The crawl engine likewise subtracts restored work from its
throughput sample.

Validation is entirely host/emulated; no USB commands or physical readers are used.
`test_flows.lua` covers retry exhaustion, silent automatic resume, retained run identity
across leaving/returning and measured-phase presentation. `FastCatalogTest` covers
row throughput with synthetic reading pauses. This change does not release a build.

![Host presentation text captures](captures/refresh-status.png)

These are text captures from the production `Mirror.retry`, `Badge.draw`,
`Badge.long` and `Badge.finish` functions with host UI stubs. The image is a
font/layout preview of those captured strings, not a KOReader/device screenshot.
The [plain transcript](captures/refresh-status.txt) preserves the exact strings.
