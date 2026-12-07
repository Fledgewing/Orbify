# Everyday firmware delta refresh

Status: designing; implementation awaits maintainer approval. Requested 2026-12-06.
This proposal adds no server code, endpoint, service or physical-device operation.
The working base is `9ca18ff5` on `perf/refresh-speed`; tap mapping is owned by
`fix/tap-refresh`. The 0.12 device worktree is outside this change.

## Measurement before implementation

The source reference throughout is BookOrbit
`c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7` (the repository pin).
`tools/e2e/probe_delta.py` observes catalog replies through the existing plugin
interface; its optional mutations use only the disposable kit's admin API.
The helper refuses arbitrary origins and requires the owned Docker project.
Only response field names, counts, host durations and boolean comparisons are
written to its report. The recorded [observations](../../shared/fixtures/e2e/delta-api-observations.json)
include passing assertions for the measured clock and membership behavior.
These are API measurements, not emulator guest timings.

The isolated shape seed failed during upload at ordinal 7,912 with a malformed
HTTP status line. This is retained as a setup failure, not retried into a passing
10k result. Subsequent matrix experiments use that partial synthetic catalog.
No 10,020-book timing claim follows from these measurements.

Measured response structure:

| Existing route | Observed information | Limit / missing information |
|---|---|---|
| `catalog/books` | `total`, `size`, `page`, `hasNext`, book `updatedAt`, `addedAt`, authors, primary series, formats, cover presence, read state, progress, last-read time | 100 accepted; 200 and 500 rejected with 400. No membership digest or list revision. |
| `catalog/manifest` | Cursor, `manifestVersion`, `restartRequired`, IDs, titles, authors, primary series, files with `contentVersion`, hash, device path and size | 200 accepted. No book clock, tags, genres, read state, total or page size in response. |
| `sections/libraries` | Complete `items` array with member count, reading count, previews | No library membership revision or book-ID digest. |
| `sections/collections` | Collection entries and counts/previews | No collection revision in the plugin projection. |
| `sections/smart-scopes` | Scope entries and optional counts/previews | No predicate, predicate revision or membership digest in the plugin projection. |
| `catalog/books?fields=id` | HTTP 400 | There is no server-side field-selection option. `ids=` is an input filter, not an IDs-only output. |

The book-query DTO supports `ids` up to 200 and manifest up to 500, but they
still return normal rich rows (`server/src/modules/koreader/dto/koreader-catalog-query.dto.ts:87,113-121,175,200-208`).
Firmware's JSON projection reduces retained memory, not server response bytes.
Book-list mapping is `koreader-catalog.service.ts:1187-1205`; manifest mapping
is `:599-669`; collection/library/scope projections are `:852-916`.

### Change-detection matrix

The measured columns describe isolated API writes on synthetic EPUBs, before
and after each write. A negative clock result does not mean the detail stayed
unchanged. In particular, tag/genre details changed without a manifest-row
change. Author-only edits changed the manifest but not the book clock.

| Change | Book clock advances? | Other observed / source signal | Required refresh action |
|---|---|---|---|
| Added book | Yes, measured (new row) | Newly visible ID and total; insertion initializes clock | Hydrate new ID, update every affected index. |
| Title edit | Yes, measured | Manifest row changes | Watermark walk plus changed-row hydration. |
| Description edit | Yes, measured | Manifest row unchanged; detail changes | Fetch detail from clock signal. |
| Author-only edit | **No**, measured | Manifest authors change | Full lightweight manifest or list census; invalidate affected author facets. |
| Tag-only edit | **No**, measured | Detail changes; manifest row unchanged | Cannot select this book cheaply from these probes; see completeness decision below. |
| Genre-only edit | **No**, measured | Detail changes; manifest row unchanged | Same restriction as tag-only edits. |
| Age/content policy | No independent age field in the pinned book-edit DTO | Policy is user tag/genre inclusion/exclusion; changing account rules need not write books | Census the whole accessible ID set, including equal-count replacements. Source-backed, not mutation-measured yet. |
| Cover added/replaced | Yes, measured | Manifest row unchanged; detail changes | Hydrate changed detail and invalidate its saved cover version. |
| Primary/secondary series replacement | Yes, measured | Manifest changes for primary series; secondary relation needs scoped reconciliation | Reconcile both old and new affected series, including unchanged counts. |
| Removed book | No surviving row to timestamp, measured | Total decreases; recent head can remain identical | Complete accessible-ID census; do not rely on net total difference alone. |
| Move library | Yes, source-backed | Move writes `books.updatedAt` and file paths | Reconcile both library memberships and detail. Live mutation not yet measured. |
| Collection add/remove | **No**, measured | Detail collections change; scoped membership changes | Enumerate membership of every opaque collection. |
| Equal-count collection replacement behind page 1 | **No**, measured | **Same total and same first 100 IDs** | Heads/totals cannot safely skip this membership walk. |
| SmartScope predicate change | **No**, measured | Book detail can remain identical | Enumerate every accessible SmartScope; count/head equality is insufficient. |
| Reading / read / unread / want-to-read | **No**, measured for all four | Book detail changes; manifest unchanged | Reconcile state using a full list-row census and shelf membership. |

Source corroboration: recently-updated sorts `books.updatedAt`, not metadata,
file or user-state clocks (`server/src/modules/opds/opds-book.service.ts:91-92`).
Scalar book edits call `BookRepository.updateMetadataFields`, which bumps the
book clock (`server/src/modules/book/book.repository.ts:2586-2606`). Author,
genre and tag replacements are separate calls
(`server/src/modules/book/book.service.ts:2133,2159-2178`). Collection membership
writes only `collectionBooks`
(`server/src/modules/collection/collection.repository.ts:102-111`). Library
moves explicitly bump the book clock
(`server/src/modules/book-move/book-move.repository.ts:385-397`). Secondary series
replacement bumps it too
(`server/src/common/services/series-membership.service.ts:149-166`). Account
content filters live separately from books
(`server/src/modules/user/content-filter.repository.ts:85-116`;
`server/src/common/utils/content-filter-sql.utils.ts:11-26`).

## Completeness decision

A timestamp walk plus totals/head probes cannot implement the requested
complete refresh over this API. The synthetic equal-count collection swap is
an explicit counterexample. More significantly, a tag-only or genre-only edit
can change cached detail without changing either book `updatedAt` or its
manifest row. Such a change can occur on any old book, including one not
selected by any saved SmartScope. Neither a timestamp watermark nor a
manifest-version comparison proves that those details are current.

A fallback must not claim to detect an invisible edit. With the existing API,
there are two honest policies requiring a maintainer decision:

1. **Complete refresh:** perform a full detail validation sweep on every normal refresh for fields
   without a change signal, plus the membership census below. This preserves
   correctness but cannot promise seconds-to-a-minute normal refresh; detail
   requests can scale with catalog size even for no changes.
2. **Fast delta with explicit detail limits:** update every observable list,
   membership, clocked detail, manifest/file and state change. Pure tag/genre
   detail changes without an observable signal require manual Full refresh.
   This needs explicit approval as a narrower outcome. Full refresh must not
   launch automatically after every short tap, and this policy must never
   report that all detail metadata was verified.

File embedding may later change `contentVersion`/hash, allowing detection by
manifest comparison. That is an optimization when observed, not a correctness
guarantee: it depends on library settings and asynchronous work completing.
Changing server code or adding components is outside both policies.
The pinned post-save path checks `fileWriteEnabled` and defaults it to false
(`server/src/modules/book/book.service.ts:2225-2243`), so a deferred file hash
change cannot be assumed for metadata edits.

## Proposed delta mechanics after the decision

Use one worker owner and the existing catalog/plugin transport. No network or
parsing work runs on the UI thread. Keep normal refresh's existing view; tap
mapping comes from its separate branch. No new screens or settings are proposed,
so the UI review is the unchanged short-tap interaction and explicit Full
refresh repair action.

1. Open the published generation and its committed checkpoint, bound to the
   account/device/format identity. Missing/corrupt checkpoint or an incompatible
   layout requests Full refresh repair; never fabricate a watermark from boot
   time. Migration from a legacy generation needs one validated baseline.
2. Walk `recently_updated&order=desc` with explicit pages through all rows at or
   newer than the committed server timestamp minus 120 seconds. A page may end
   on a tied timestamp: stop only after a valid strictly older row, after
   processing that page. Deduplicate by ID. Never use a one-page cap. Malformed,
   missing or nonmonotone clocks invalidate early stopping.
3. Independently census all accessible IDs and manifest/file fields, then all
   list-row state. This is required for deleted/restricted books, old author
   edits and user state. Net totals are diagnostics, not proof of identity.
   Maintain the same EPUB/all-format distinction as Full refresh, including
   SmartScopes that bypass ordinary format predicates.
4. Re-enumerate section definitions. Enumerate every opaque collection and
   SmartScope's full membership, even when count/previews/head match. Libraries
   require exact member sets where moves/access cannot be derived. Derive
   author/primary-series membership from canonical rows; reconcile secondary
   series based on both old and new summaries and changed affected books.
5. Hydrate only new/changed details selected by reliable clocks or changed
   manifest/list fields, plus books affected by membership or state changes.
   Under policy 1, also validate all otherwise unobservable details. Rebuild
   affected ranks using authoritative server order wherever local collation
   cannot reproduce it; never silently approximate title/author/series ordering.
6. Recheck census consistency before publication. Concurrent offset pagination
   is not a server snapshot: duplicate IDs, unstable totals/order or changed
   head anchors require another bounded validation attempt or an interrupted
   result retaining the previous publication. Do not advance a successful
   checkpoint on an uncertain pass. A finite overlap cannot guarantee a
   snapshot under unbounded concurrent edits; report that limit explicitly.
7. Publish one transaction containing catalog, memberships, ranks and the next
   watermark. Choose the watermark from the server's observed data, retaining
   the run's start boundary so changes made during the run remain eligible on
   the next pass. On cancellation, power loss, parse/IO/auth/memory/network
   failure, keep the previous committed head and checkpoint readable.

The no-change request lower bound is already proportional to catalog/list
size for these censuses; counters and guest-time measurements must determine
whether the requested latency is achievable. A successful HTTP microbenchmark
is not evidence of firmware timing.

## Storage and memory on 0.11

Pro and Classic use `orbify::bulk::Catalog` with active/stage generation and a
journal publication batch. Add delta staging there; do not call the legacy
in-place `mergeRecent` for an active generation. All changed records, deletions,
membership arrays, ranks and watermark belong to the same publication batch.
Readers hold the previous active generation until the commit is durable.

X3 uses `OrbifySmallStore` and its own generation/publish path, not bulk-v2.
Add an equivalent staged overlay/tombstone and bounded ID-stream merge there;
sharing a protocol planner must not pull Pro's catalog-sized vectors into C3.
Spill candidate IDs/memberships to SD. Keep at most one projected page and one
working detail in RAM; use bounded buffers and bounded merge runs for indexes.

Retain the existing worker admission and per-request heap guards. Acceptance
requires minimum internal free >=32,768 B and largest block >=16,384 B for
both Pro and X3, with no bypass or smaller reserve. An admission failure leaves
both active data and watermark unchanged. No interruption may make an active
catalog depend on a half-written staging record.

## Regression and emulator acceptance plan

Cover every matrix row, including a metadata change on an old book behind the
watermark; >100 changed books; equal timestamp ties crossing pages; the 120 s
overlap; clock rollback and missing clocks; duplicate/moving offset-page rows;
net-zero add/remove; equal-count membership swaps behind page 1; inaccessible
books; and a scope whose policy changes without modifying its books.

Inject cancellation, network failure and failed writes before/after every
publication boundary. Assert byte-equivalent previous responses and unchanged
checkpoint until commit. Retry from staging must be idempotent; never retry a
failed scenario into green. Compare all offline filters and sorts against the
existing server oracles after publication, not just detail fields.

After implementation and source-appropriate host checks, build all three
firmware profiles. On copied synthetic cards with one identical committed
10,020-book baseline, run independent N=0, 10, 500 cases plus deletion and
membership replacement. Report refresh-only guest seconds separately from
boot/navigation, requests/bytes, internal minimum and largest block. Failed
runs stay in the report. Pro and X3 results remain pending.

For the real no-change case, acquire the existing shared signed-identity lock,
copy the immutable signed-in Pro snapshot into a new owned run directory and
run only that copy. All real-server traffic stays read-only through existing
plugin routes. The lock was busy during initial investigation; no source
snapshot has been copied or modified and no real API result is claimed yet.

## 0.12 port plan

Do not copy the 0.11 active/stage storage layout into 0.12. Extract the neutral
protocol planner and its matrix oracles; adapt transport behind BookSync's
library interface with explicit capabilities for timestamp ordering,
manifest/census and opaque memberships. UI code calls that interface only.

Write delta records, tombstones, exact membership sets, ranks and the next
checkpoint into a ProjectionStore staging revision. Validate their references
before moving its single commit pointer. The pointer must publish the
watermark and catalog together; an interrupted delta must not expose new
book rows through old membership indexes or advance the watermark separately.
Readers continue to use their pinned old projection. Retire old segments only
after commit and after old readers release them. Checkpoint identity includes
adapter/filter/format/schema revision; a changed capability or scope policy
requires an exact census rather than assuming the old watermark is valid.

Run the same protocol/interruption tests against both storage adapters, then
port the Pro/X3 guest timing cases. Keep the same internal memory floors and
streaming C3 bound. Android keeps its companion worker; any later equivalent
algorithm belongs there, not KOReader's UI thread. This request does not change
Android behavior. All four feature cells must be updated when implementation
ships; no shipped capability is claimed by this design-only change.
