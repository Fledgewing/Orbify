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
Indexing commits at most 50 books per batch and measures row throughput, excluding
reading-gate waits. Like #289's 0.12.1 worker, an overall estimate combines measured
remaining work with saved durations for all later stages of a same-size library.
A cold run, changed library size or unknown future cost leaves the estimate off.
Phase names, row counts and phase-only estimates stay internal. Readers see only
`Full refresh · 87% · about 2 min left`, with the time omitted when unknown.
The crawl engine likewise subtracts restored work from its throughput sample.

Retry reasons use reader words: `can't reach your server`, `busy saving your library`
and `not enough space`. Automatic retries show their actual local deadline, for
example `Refresh paused: busy saving your library. Trying again at 16:52`.
Exhaustion says `Refresh paused: busy saving your library. Hold ⟳ to try again`.
Completion says `Full refresh done at 16:50`, using the actual local completion time.

Validation is entirely host/emulated; no USB commands or physical readers are used.
`test_flows.lua` covers retry exhaustion, silent automatic resume, retained run identity
across leaving/returning and plain progress/retry/completion wording. `FastCatalogTest` covers
row throughput with synthetic reading pauses, cold/mismatched timing history and
overall estimates that include later stages. This change does not release a build.

Captures are kept outside the repository under the coordinator's requested
`scratchpad/fx/REF-r011/` directory. They are host captures of production strings
with a font/layout preview, not device screenshots. No review images or transcripts
are committed in this PR.
