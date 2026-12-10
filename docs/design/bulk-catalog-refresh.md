# W26: Full refresh in minutes

Status: Android and X4 Pro/X4 implemented; X3 remains gated; maintainer approved the shared design and UI ("I approve the fast
refresh design"). W30 coordinator approved the bounded secondary-series amendment below. Targets: Android under two minutes and X4 under ten minutes for 10,000
books. These are acceptance targets, not measured results.

This replaces the exhaustive list walk and eager details in Android's
`CacheWorker` / `CatalogPlan` and Xteink's `RefreshRunner` / `core/RefreshPlan`.
It preserves the complete offline browse inventory from
`shared/fixtures/catalog/sections.json` and the coverage work in #89.
It supersedes W9's eager-detail requirement, retaining its SD worker, storage
budget, Wi-Fi ownership and resumability. OTA and TLS are outside this change.

## Verified server contract

All upstream references below are relative to BookOrbit commit
`c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7` (the pinned v3.9.0).
The local checkout was verified at that commit.

| Fact | Pinned source |
|---|---|
| Manifest accepts size 200, opaque cursor, and scope filters. | `server/src/modules/koreader/dto/koreader-catalog-query.dto.ts:159-235` |
| Manifest enumerates by immutable book ID; a version change does not restart it. Contract changes return `restartRequired`. | `server/src/modules/koreader/koreader-catalog.service.ts:533-594` |
| Manifest carries id, title, author names, series name/index, formats and transfer files; no book-level dates, status, cover flag or series ID. | `server/src/modules/koreader/koreader-catalog.service.ts:597-669` |
| Books accepts size 100, sort, status, format, scope and IDs. IDs accept comma-separated values (up to 200); request batches of 100 with size 100. | `server/src/modules/koreader/dto/koreader-catalog-query.dto.ts:50-156` |
| Book rows carry series ID, status/progress, last-read and added/updated dates, cover flag and links. No detail request is needed for these. | `server/src/modules/koreader/koreader-catalog.service.ts:1187-1205` |
| Author/series index pages accept size 100; libraries, collections and SmartScopes return their whole index. | `server/src/modules/koreader/dto/koreader-catalog-query.dto.ts:260-304`; `server/src/modules/koreader/koreader-catalog.service.ts:435-448` |
| Section metadata includes author IDs/photos, series IDs, expected counts and member states absent from the manifest. | `server/src/modules/koreader/koreader-catalog.service.ts:967-1040` |
| Dashboard section endpoints select their own bounded ordered IDs; clients must preserve that order. | `server/src/modules/koreader/koreader-catalog.service.ts:372-432` |
| Library version hashes file/link/history state, not all book metadata or reading state. | `server/src/modules/koreader/koreader-plugin.service.ts:314-336` |

For 10,300 eligible books, complete manifest enumeration takes 52 requests (assuming
no failures or concurrent additions). The reported 24,744 Android requests and
85-minute Xteink estimate are input baselines; reproduce them with the benchmark
before claiming a measured improvement.

## One data model and fetch plan

1. Enumerate `/api/v1/koreader/plugin/catalog/manifest?size=200` to completion.
   Persist each page and its next cursor in one durable checkpoint. Deduplicate by
   ID. Use the same account, device and file variant throughout the run. Reject
   repeated/non-advancing cursors; handle `restartRequired` by discarding the staged
   generation and starting a new one, without dropping the published cache.
2. Save canonical book records plus separate membership/order records. Library
   means all manifest books; author membership uses author names. Series membership
   uses hydrated series IDs where available, with name selectors retained for
   legacy routes. Never merge two server series IDs solely because names match.
   Derive title, author, series-index and format views locally. Store once per book,
   never once per list/sort/filter combination.
3. Fetch root/Home/Discover and the three shelf indexes. Fetch author and series
   indexes once at size 100 for their non-derived metadata, retaining server IDs
   and summary fields; derive membership, counts and supported index variants
   locally. Do not crawl each author's book list. Secondary series use the bounded
   later phase below, approved by the W30 coordinator.
4. Fetch every library, collection and SmartScope membership using books size 100,
   all pages. These endpoints return rows, not an IDs-only projection; extract IDs
   and reuse their rich rows globally. Do not infer collection or SmartScope rules.
5. Fetch dynamic sources at size 100: Recently added, reading/Continue reading,
   Finished and the dashboard Want to read / Up next sections. Reuse identical
   sources across Home and browse. Fixed dashboard endpoints keep their server cap;
   adding an unsupported size parameter cannot enlarge them. Preserve returned
   selection order. See coverage and ordering below.
6. Collect missing rich-row IDs after reusing all fetched rows; fill by
   `/books?ids=<up to 100 IDs>&size=100`. Merge by ID, never response position.
   Account for omitted/deleted/inaccessible IDs and terminate without an infinite
   retry. Do not fetch per-book details during Full refresh.
7. Build local indexes and publish the completed generation. The previous cache
   remains usable while staging. Partial failures keep the old relevant list and
   report incomplete coverage; they cannot produce a successful completion stamp.

### W30 decision: bounded secondary-series phase

Primary series are derived from manifest `seriesName` / `seriesIndex`, reconciled
with rich-row `seriesId`; duplicate names never identify one server series ID.
Publish the base catalog, scope memberships and server-state lists first, so all
other lists work offline while secondary memberships are still being fetched.
Keep the previous relevant series list until its replacement is complete; completion
remains below 100% until the required later phase is published.

The pinned server has no bulk secondary-membership projection. OPDS series index
entries link to individually scoped catalog feeds (`server/src/modules/opds/opds.service.ts:98-113`);
KOReader series sections provide three previews and at most 40 status buckets,
not a complete ID list (`server/src/modules/opds/opds-book.service.ts:120-122,956-1018`;
`server/src/modules/koreader/koreader-catalog.service.ts:1005-1039`). General book
rows carry the primary series, while scoped rows carry context-specific membership
and indexes (`server/src/modules/opds/opds-book.service.ts:1527,1561-1575,1598-1646`).

Only series whose server count exceeds the complete derived primary membership,
whose identity is ambiguous, or whose previously saved secondary membership is
affected by observed changes need size-100 series membership requests. Never
request every sort/filter combination. Store contextual series fields separately
from the canonical book; a secondary list must not overwrite its primary series.
A name shared by distinct series IDs needs its own size-100 name feed in this
later phase: its contextual row is chosen by per-book membership display order,
which manifest and scoped-ID rows do not project (`server/src/modules/opds/opds-book.service.ts:1561-1575,1628-1652`).
Reuse that name feed only when its contributing series and member records are
unchanged. Rebuild unambiguous name lists from the retained contextual ID set on
every generation, including unchanged refreshes.
Record extra series requests separately in cold, unchanged and changed benchmarks.
Incremental runs reuse unchanged series and re-fetch only series with evidence of
a changed member set; count changes, affected old/new primary IDs and changed
records in saved secondary sets are reconciliation evidence. Summary equality is
not a membership hash. Membership replacement updates the owning book's
`updatedAt`, even when its primary series and file content are unchanged
(`server/src/common/services/series-membership.service.ts:35-56,149-166`).
Compare that timestamp and manifest records against the saved membership; reuse
unaffected series, and reconcile affected series when counts or member records
change. This can include a metadata edit to a member whose membership ultimately
proves unchanged; report those verification calls rather than claiming a delta API.

### Rich fields and ordering

The list-row enrichment set is `seriesId`, `progressPercentage`, `lastReadAt`,
`readStatus`, `addedAt`, `updatedAt`, `hasCover`, `thumbnailUrl` and `detailUrl`.
These support badges, date groups, cover decisions, navigation and the existing
sort/filter sheets. Title, authors, series name/index and formats come from the
manifest. `files` supports local copies and download selection without details.
Description, rating, tags, genres, publisher, ISBNs and related-detail sections
remain lazy detail data; do not fabricate them as a fully cached server detail.

Every book in All books can appear in a list row. Consequently complete offline
sort/filter behavior can require rich rows for the whole catalog, not just Home's
visible twelve. A cold upper bound for that hydration is 103 requests for 10,300
books, often already covered by Recently added and membership pages. Batch only
the remaining missing IDs. No per-book detail field is required by list rows.

Publication ordering is exposed by series lists but published dates are absent
from both manifest and rich rows. Fetch a global published-order ID sequence at
size 100 and store rank, then intersect with membership; verify tie behavior
against server responses. Date/status order is also server-defined: reuse global
ordered sources and verify local subset ordering and ties rather than assuming
`lastReadAt` alone reproduces it. Any mismatch becomes an explicit additional
ordered source, never an eager detail crawl. In particular, book author order
uses `primaryAuthorSortName`, which is absent from manifest/list rows; recently
read ties include status-update time, also absent from those rows
(`server/src/modules/opds/opds-book.service.ts:97-98,1384-1390`). Preserve title ranks as well as author,
published and recently-read ranks in both directions at size 100. Neither NULLS
LAST nor ascending-ID tie breakers permit simply reversing the opposite order.
Title order uses the database's collation, while author/series index ordering
also uses folded keys and server tie breakers; SQLite's binary order and reversing
an ascending index cannot prove equivalence. Keep title ranks and the descending
author/series index ranks as explicit ordering sources. Filtering and window
selection still happen locally, without per-identity requests. Record these costs
in the benchmark.

### Recently added and offline scope

Home requests twelve books per shelf
(`koreader-plugin/bookorbit.koplugin/bookorbit_catalog_dashboard.lua:16-18,175-194`).
That is not the offline coverage limit: Recently added also opens a normal paged
list with no fixed top-N cap, and Not on device scans the newest 500 books
(`bookorbit_catalog_lists.lua:383-409,452-487`;
`bookorbit_catalog.lua:1187-1249`). Fetch all its size-100 pages and reuse those
rows for hydration; slice the first twelve for Home. Xteink consumes the same
canonical complete sequence and applies its own screen-size window.

Finished in YEAR is a UI label; its linked query is finished/recently_read with
no year predicate (`bookorbit_catalog_board.lua:994-1007`). Preserve that behavior;
do not add an invented year filter. Want to read and Up next preserve the bounded
server dashboard selection plus any separate list endpoint exposed on a platform.

Offline must serve every finite identity in `sections.json`, including combinations
of order, status, library, format, device IDs, author and series, plus letter jumps,
offsets and arbitrary UI page sizes. Search text remains outside this finite
coverage promise. Author biography/photo and detail-only metadata remain lazy;
previously fetched values stay available offline. An unseen detail screen can
show the cached title/authors/files and request its richer body when online.

## Incremental refresh and deletion

Start each new enumeration at the beginning; an old terminal cursor is not a
delta cursor. Checkpoint cursors resume only an interrupted run with the same
query/account/device identity. Compare complete manifest records, not only file
`contentVersion`: title or author changes need not modify file content. Reuse
unchanged records and indexes. Only a completed, valid enumeration can remove
missing IDs from published membership. A version change during enumeration is
not a transactional snapshot: retain old data until completion and schedule
reconciliation if concurrent changes leave the generation inconsistent.

Refresh dynamic lists and scope memberships even when manifest file versions are
unchanged. Refresh rich-row state through these sources and size-100 batches for
remaining IDs as needed for the complete offline promise; there is no proven
reading-state delta API. A matching library version alone cannot skip metadata
or reading-state work. Skip unchanged writes, index rebuilds, details and covers;
do not promise zero network requests for unchanged catalogs.

Invalidate cached details when observed metadata/file state changes, but refetch
only on demand. Covers remain a separate lazy, screen-size background queue under
the existing storage limit; Full refresh completion does not wait for every cover.

## Platform implementation

Android: network/JSON/derivation/writes run in the companion worker. Add canonical
manifest and membership/rank storage to SQLite, and answer existing list-window
identities from those indexes. The plugin submits the plan and reads small cached
windows. Preserve reading gates, bounded database waits and worker version checks.

X4 Pro/X4: retain #93's global worker and SD budget/checkpoint ownership. Stream
manifest pages and rows into SD records and disk indexes; keep page-sized buffers
and window-sized reads. Do not retain 10,000 rich JSON objects or all list identity
combinations in RAM. A size-200 manifest includes files and may be substantially
larger than 200 list rows: measure peak heap and parser limits before enabling it.
Keep the old published generation on cancellation, no network, SD failure or
storage-limit exhaustion. The worker must not take focus during reading.

The X4 implementation stores canonical and manifest records in 256 SD buckets,
with separate numeric membership/rank files and compact durable source-page
markers. JSON allocation is page/window bounded in PSRAM; numeric indexes use
PSRAM buffers with allocation headroom checks. Catalog reads project requested
windows directly through the client's existing JSON field filter, without
materializing duplicate reply files. Fourteen global ordering sequences retain
both directions for all supported book sorts; this costs more requests than the
Android plan and is measured explicitly. Secondary/name feeds stay in the later
phase and preserve contextual fields independently of primary records. The same
engine runs in host tests and the SDL firmware against the synthetic HTTP server.

X3: remain gated unless all required builds fit under the existing 99.5% gate and
RAM/parser tests pass. The cited 98.7% is an input, not a fresh measurement.
No OTA/TLS code or configuration changes.

## UI review (both platforms)

The existing screens and controls retain their layout. These text mockups show
the observable states to approve; percentages are illustrative, not timing claims.

```text
Catalog                              37%
Continue reading
Recently added
Library / Authors / Series / Shelves

Catalog                              Done
[Every browse list works with network disabled]

Book title
Author · Series 2
[cached files / existing download controls]
[richer description appears after an online detail fetch;
 previously fetched details remain available offline]
```

Only a manual Full refresh shows existing progress/completion feedback. Progress
is monotonic and stays below 100 until all required data/indexes are published;
discovery cannot cause a backwards jump. Preserve existing pause/error labels and
silent incremental behavior. While reading, only existing permitted indicators
may update; no new popup or focus change is introduced.

## Shared fixture, verification and performance evidence

Add synthetic fixtures under `shared/fixtures/catalog/bulk-refresh/`, registered
in `REGISTRY.json`, consumed by JVM and C++ tests. Include cursor pages, rich rows,
dashboard selections, overlapping scopes and expected ID sequences/windows.
Cover duplicate series names with distinct IDs, fractional/null series indexes,
multiple authors/files/formats, missing IDs, timestamp ties, status changes,
metadata-only updates, additions/deletions, restartRequired, repeated cursors,
interruption and publication failures. Keep the existing section inventory as
the coverage authority; extend its behavioral coverage to Xteink.

Generate a deterministic 10,300-book benchmark from the fixture schema. Both
implementations must run the same catalog shape and expected browse windows.
Reject any per-book-detail or cover request during the catalog phases. Disconnect
the fake transport after publication and enumerate all supported list identities
and windows, including later pages and filters, asserting expected contents and
zero network calls. Test lazy detail requests and persistence separately.

Log each phase's requests, received payload bytes and monotonic elapsed seconds:
manifest, section metadata, memberships, dynamic selections, missing-row batches,
ordering sequences, local indexing/publication. Include failures/retries and a
total; covers/details log separately. Never log credentials or response bodies.
Compare cold, unchanged and changed runs. Record JVM and simulator measurements,
peak memory and SD bytes. Do not present request arithmetic as measured results.

The base enumeration is 52 requests. A complete Recently added traversal is 103
requests and can supply all rich rows. Other membership/ordering/section work adds
to that total; its cost depends on scope count and overlap. This is hundreds of
requests for ordinary libraries rather than tens of thousands, but no universal
request cap is possible with arbitrary server-defined scopes.

Estimate real-device time from measured phase request counts and bytes, separately
accounting for request latency, throughput, parsing and SD/SQLite work. Publish
assumptions and uncertainty. JVM/simulator results cannot establish that the real
device targets pass. The maintainer tests the eventual workflow artifacts on USB;
agents use no devices and publish no releases/tags.

## Delivery

Based on #93 while open; rebase onto main after its merge before final delivery.
After design approval, implement and validate Android and Xteink against the same
fixtures, with separate PRs if useful. Run the touched tests and component suites;
merge origin/main before each push and merge only when all checks are green.
Move W26 into FEATURES only as each platform actually ships; keep pending platform
status explicit. Clean up only clean worktrees and merged branches.

## Android 0.12.1 performance repair

The approved companion-owned design still applies. This repair changes execution,
not UI or server endpoints. Acceptance uses a QEMU-verified Android emulator and
an isolated stage-0 project, with 10,020 additional synthetic books, 1,501 authors,
821 series and 809 collections. Ordinary reader-scenario EPUBs remain available.
`tools/e2e/catalog_scale.py` constructs only disposable fixture database records;
no user catalog or physical device participates.

The pinned API prevents a safe version-only delta: the version hashes file/link/
hash-history state, not every metadata, scope or reading-state change
(`server/src/modules/koreader/koreader-plugin.service.ts:314-335`). Manifest items
omit the author sort name, publication date and status-update tie breaker
(`server/src/modules/koreader/koreader-catalog.service.ts:660-669`;
`server/src/modules/opds/opds-book.service.ts:93-113,1384-1390`). Keep all server
ordering sources, including both directions, and verify all current inputs on a
normal refresh. The catalog controller has no throttle metadata; the global
sensitive-endpoint guard throttles only endpoints carrying that metadata
(`server/src/modules/koreader/koreader-catalog.controller.ts:25-75`;
`server/src/common/guards/sensitive-endpoint-throttler.guard.ts:14-31`). All paths
above are at pinned commit `c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7`.

Execution uses at most sixteen concurrent bounded raw transport tasks, reduced
when heap admission cannot reserve their worst-case buffers and one decoded body. They inherit
the existing background thread priority and reading checkpoints. Only the owner
thread decodes a page, accesses SQLite, publishes status, services queued UI work or advances
checkpoints. Once a source's first page establishes its total, subsequent pages
can fill the continuous window; each committed page frees a slot for the next
request while other responses are processed. Separate sources share that same
window. A failure cancels
and joins the remaining tasks before the account lifetime ends. Already committed
responses are retained; uncommitted GETs can be enumerated again on resume.

Manifest, membership and rank writes bind batches of at most 100 rows (at most
900 parameters, below legacy Android SQLite's 999 limit). Fixed-column membership
and rank records from at most eight pages share one transaction with their
checkpoints; complete decoded reply trees are never retained for that batch.
Network and page parsing remain outside writer transactions.
Global ordering pages stream only ID, title and author columns into the model,
while retaining their buckets; ignored JSON is still syntax/depth validated.
Scoped and rich/hydration replies retain every field. The complete Recently added source supplies canonical rich fields once per book;
ordering and membership pages no longer repeatedly decode and rewrite those
records. Reading/finished filtered passes had no independent stored selection:
they enriched a subset of those same rows, so they are unnecessary. A final SQL
identity check still rejects rows inserted after manifest enumeration.

Each completed generation also seals SHA-256 fingerprints of every fetched
manifest, metadata, membership, canonical and ordering response, including any
secondary fetches. A normal refresh re-fetches all of those exact pages in bounded
windows (at most 16 transports, reduced under memory pressure). Only when every
response matches byte for byte can it retain the published generation without
JSON decoding or SQLite rebuilding. Root/dashboard dynamic replies are excluded
from this audit and always fetched and settled again. A changed reply falls back
to the complete executor; a failed/interrupted audit leaves the published cache
intact and a subsequent Resume follows the checkpointed executor. Fingerprints
are sealed only after complete successful execution and are collected with their
generation. Older caches without a complete seal use the ordinary executor.
This still enumerates the API; it does not infer freshness from counts or a
library version, or reuse a cached HTTP response without validation.

On a rebuild normal refresh, compare both directions of the complete canonical book,
section, section-order, book-order and scope-member sets in SQLite. Only exact
equality, with a previously completed generation, permits copying derived series
memberships and retained heads and retaining the search/detail index. Dynamic
replies still refresh. Changed inputs run the ordinary derivation and secondary
reconciliation. Reuse and publication are checkpointed independently; stopping
between them does not expose a half-published generation. This is verified-input
reuse, not a new server delta protocol or a promise of zero network requests.

`FastCatalogTest.fullRefreshMatchesPreview83EveryPersistedCatalogValue` compares
all catalog columns against hashes recorded from the unmodified `a8503a55`
executor using the shared contextual-series/rank fixture. Generation IDs, page bookkeeping and transport fingerprints are excluded. Tests also cover 10,020 books, concurrent interruption,
retained published data, bounded request windows and owner-thread-only writes.
The release-tagged `catalog-full-performance` and
`catalog-unchanged-performance` scenarios exercise the shipping APK and API;
budgets are 120 seconds (headroom under the three-minute goal) and 60 seconds
(the 30-second goal is measured on an ARM64 AVD; the shared CI runner is server-bound
at ~31 seconds for the same ~2,200 verification requests).
Response verification keeps every admitted transport busy: one pool for the
whole audit, replies compared in completion order, heap and reader admission
before each request. Per-window in-order waits made slow deep-offset pages
idle about a third of the transports and pushed the scenario past its budget
on a slower runner (`FastCatalogTest.aSlowVerificationReplyDoesNotHoldBackTheRest`).
The existing contention scenario retains its two-minute reader overlap with a
7.5-second injected per-request delay to account for the new request concurrency.
Measurements and CI acceptance belong in the PR; host JVM timings are not device
acceptance, and emulator results are not physical-reader measurements.

A completed catalog run tags its neutral changed event with its run identity.
The plugin's completion poll uses the same run/outcome/progress identity; the
library interface invalidates retained views once for either delivery order, with
eight recent identities bounded per owner. A later completion after a paused
execution is a distinct publication, even when its durable run ID is unchanged. Other source changes and account events remain
independent. This avoids two complete Home publication batches delaying the next
refresh; performance measurement includes actual command admission and completion.

The global jump-bucket index is independent of page/offset
(`server/src/modules/koreader/koreader-catalog.service.ts:468-492` at the pin).
Request it on the first fetched page of each title/author ordering source, retain
it for later pages, and reacquire it on resume. Canonical checkpoint identities
still match the older executor, so interrupted old runs retain completed pages.
Unpaged library/collection/SmartScope sections reuse their complete reply and
encoded rows locally; the persisted projection remains equivalent to the older
executor. Rich canonical rows are read in guarded 100-ID windows rather than
one SQLite query per book. New generations skip impossible old-page lookups;
resumes still consult every durable checkpoint. Storage capacity is reserved
once per committed compact-record batch.
