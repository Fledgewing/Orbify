# Firmware catalog refresh performance

The maintainer's acceptance targets are 10,020 books in at most 900 guest
seconds on X4 Pro and 1,800 on X3. A 1,000-fold improvement is an ambition.
X4 shares the Pro path; Android retains its companion worker. No setting or
reader field is removed. There are no server changes, physical-device tests,
releases or tags in this work.

The completed timing verdicts, before/after phase ledgers, floor calculation,
memory samples and exact-head CI status are maintained in
[PR #315](https://github.com/Fledgewing/BookSync/pull/315). This document records
the implementation and reproducible method. Private emulator images and logs
remain outside git; only numeric measurements belong in the public report.

## Workload and measurement boundaries

The reference implementation is `c3717caa`. Its replay changes instrumentation
only. The shape fixture has 10,020 books, 2,725 authors, 1,482 primary series,
5,094 EPUB books and 5,135 EPUB files. EPUB books have 5,840 author links and
3,228 primary-series links, spanning 2,660 authors and 1,422 series. Other
formats are retained for exact catalog/SmartScope behavior. An earlier seed
with only ten authors and three series is supporting evidence, not acceptance.

`xteink/test/fixtures/refresh-shape.json.gz` contains numeric lengths, format
labels and synthetic graph ordinals. Degree-preserving rewiring and shuffled
lengths remove original relationships and names. The private paired server
keeps one fixed anonymized graph; the public seed is degree-equivalent, not
bit-identical. Generated files and unread history are synthetic. Secondary
memberships and read-state correctness are independently tested by native
oracles; the final signed-in Pro run validates the actual catalog.

To reproduce without a signed-in identity:

1. Run `tools/e2e/seed_refresh_shape.py --state <new-owned-directory>` against
   its separately owned Compose project. This uses existing kit/admin APIs,
   never changes server code, refuses an existing ready server, and prints
   aggregate counts only. Its ownership marker and lock prevent clobbering
   another worker's server. Seeding uses one upload connection at a time.
2. Copy a blank emulator seed beneath `~/booksync-review/emu-runs/`, then use
   `tools/e2e/provision_refresh_shape.py` to call the runner's unchanged
   `seed_e2e` boundary with only that project's ports overridden.
3. Build with `BOOKSYNC_REFRESH_PROFILE` for numeric-only telemetry. Use the
   authoritative `tools/emu-loop` runner and `device-loop` parser. The profile
   wrapper adds only strict numeric log allowlists; gate logic is unchanged.
   Run Pro and X3 serially against the same server. X3 uses Down, then a
   1,500 ms Confirm hold on Home's sync tile.
4. For the real catalog, acquire the shared signed-identity isolation lock,
   make a fresh copy of the immutable signed-in snapshot beneath `emu-runs`,
   and run that copy once. Never modify the source snapshot or print account,
   server, device, network or book data.

The gate is percentage advancement within 60 guest seconds, terminal success,
and the original heap checks. Pro requires internal minimum >=32,768 B and
largest block >=16,384 B. The same unchanged runner checks apply to X3;
report its actual values. Failed runs are retained, never retried into green.
Guest totals include boot/navigation and any requested SD calibration probe.

`RPROF` records guest elapsed time, HTTP elapsed and received response bodies.
`RCPU` uses the pinned ESP/FreeRTOS task runtime counter, yielding before a
sample to flush the current slice; it separately counts the HTTP worker's CPU.
HTTP elapsed includes transport handling and other scheduled work. Subtracting
HTTP CPU is not a measurement of packet-only latency.

`RHAL` counts HAL read/write calls, transferred bytes, open attempts (including
failures), metadata calls and explicit syncs. These are filesystem API
operations, not SD sectors. HAL timing is inclusive and can overlap UI work,
worker CPU and HTTP time; those columns must not be added. Earlier logical IO
counters include existence checks and must not be labeled physical opens.
Each reported phase uses the last numeric sample, with incomplete baselines
explicitly marked. Setup includes the initial count and manifest page.

The original shape-matched Pro build stops for insufficient memory at
1,705.942 guest seconds, internal minimum 108,468 B / largest block 65,524 B.
The original X3 build fails discovery progress at 84.296 guest seconds,
62,788 B / 62,364 B. Neither completed and neither is a full-refresh speedup
denominator. Pro's three largest measured baseline phases are sources
1,322.466 s, local indexes 280.893 s and manifest 84.362 s. X3's last discovery
sample has 62.229 s elapsed, 0.753 s HTTP, 3,599 opens and 1,799 syncs.

The supplied device build-1025 log contains no completed matching inventory,
source or index phase, only three failure/pause markers. A numerical
emulator/device factor cannot be derived. Fixed timeout durations are not a
substitute for matched completed work. No physical-device access is authorized.

## Existing API limits and invariant behavior

All BookOrbit traffic remains behind the existing catalog client/plugin
interface. At BookOrbit `c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7`:

- Books cap at 100 and manifest at 200; there is no field-selection query
  (`server/src/modules/koreader/dto/koreader-catalog-query.dto.ts:87,175`).
  A read-only synthetic-server probe accepts 100 and returns HTTP 400 for
  200, 500 and 1,000 book rows.
- Gzip/Brotli are already registered (`server/src/main.ts:96`). Keep-alive
  and Pro's PSRAM reply buffer already existed and are retained.
- List rows omit files, device paths and detail metadata
  (`koreader-catalog.service.ts:1187,1208,1269`). C3 keeps one detail request
  per EPUB book; removing it would change offline cards/downloads.
- Ordinary membership predicates precede the common ordering; author equality
  is exact. SmartScope bypasses ordinary format/status predicates
  (`server/src/modules/opds/opds-book.service.ts:325-338,344-413`, especially
  `:366-369`). It needs all-format ranks, even on EPUB-only readers.
- Hidden sort/tie/NULL rules (`:88-113`) require both server directions.
  Scoped series context replaces primary series fields (`:1561-1575`), so
  both scoped series orders are retained. Jump buckets use that same server
  tuple (`:1087-1102`); filtered rank positions preserve those hidden keys.

## Pro and X4 implementation

Hydrated global ranks project only IDs and jump buckets; canonical rows,
read states, contextual series and required metadata keep their reader fields.
Primary section projection retains counts including reading/finished counts,
while omitting unused previews. Up to 64 hydrated ID-rank pages share one durable journal
transaction within the existing 256 KiB cap; failed groups replay safely.

Membership work batches 100 distinct keys or 32,768 collected IDs, with the
target branch's byte budget. Book derivation follows physical record order.
Immutable journal segments reuse an admitted external 64 KiB sequential window;
random small reads do not fetch whole windows. Nullable allocation preserves
failure handling. Catalog scratch is destroyed before consolidation.

The final real-catalog verification exposes additional reopen work that the
synthetic timing target alone does not bound. Pro/X4 retain at most 32 physical
read handles with LRU eviction, under the existing read mutex. Growth is
optional and requires 48 KiB internal free and a 24 KiB largest block; denied
growth reuses an existing handle. A cached immutable segment supplies its size
without another FAT lookup. Replacement invalidates the matching handle before
publication; cleanup, network admission and refresh reset close all handles and
release their path buffers. No record contents or library-sized path dictionary
are retained. Cached 32-bit path hashes reject mismatches before full string
comparison; collisions still require exact paths. The 10,020-row / 32-stream
replay reduces 320,640 opens to 32 and full-path comparisons from 5,291,056 to
320,608, while checking eviction, failed opens, replacement, reset, denied
growth and real hash collisions. Small local index transactions hold up to 256
records; all retain the existing 256 KiB byte cap. A full engine replay reduces
physical writes from 987 to 705; its <800-write bound fails before the wider
bounded groups. Source fetch/head cuts and capped-memory/resume checks pass.

Journal segments whose indices are not yet named by the checked head now use
exclusive creation, one sequential write and a sync. They need no temporary
file, backup, size probe or rename: the head remains the sole publication
point. Reopening or retrying after a failed segment/head write removes only the
next unpublished segment and its old sidecars once. Consolidation still prunes
the inactive epoch first. SDK empty-file allocation anchoring remains enabled
through `Storage.open(O_WRONLY|O_CREAT|O_EXCL)`: at CrossInk
`0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`, `lib/hal/HalStorage.cpp:362-394`
passes the writable/empty test to `HalFileWriteAnchor.h:14`. Byte/sector boundary cuts,
head failure, reopen and retry preserve the previous head in the native oracle;
the routing assertion fails against the earlier implementation.

Two exact parent-directory hints avoid repeated positive FAT probes. Failed
probes are never cached; cleanup and budget reset clear the hints. An open
failure clears them and retries a real parent check. A 10,020-transaction
alternating head/segment replay bounds probes to 400 instead of 20,040.
These changes apply only to the Pro/X4 physical journal backend. They do not
change the C3 record layout or publication path. They must not be transplanted
as truncating writes to 0.12's shared payload file: its older committed references
still share that file and require its existing append/padding ordering.

An evaluated per-segment sequential heuristic was rejected: four sparse streams
made it read 16,515,584 bytes to return 32,768 bytes, and the emulator's partial
index phase exceeded the previous completed phase's read bytes. The final code
keeps the existing single-window admission policy. The new regression returns
exactly 32,768 physical bytes for those streams, alongside the existing scattered
read, sequential window and epoch/reset checks.

The previous catalog remains published while secondary context and ranks are
fallible. A checked journal transaction publishes the replacement only after
all work succeeds. Cancellation and failed commits leave the previous catalog
usable. Gzip CRC, size, truncation and complete deflate consumption are checked
before decoded bytes are published. Larger transfer buffers use PSRAM only.

## C3 implementation

Shared all-format ranks for seven sorts in both directions replace the former
48 order/status queries per facet. Three read-state sets, library/collection/
SmartScope membership, both contextual series directions, and existing shelves
remain. Author membership comes from canonical rows. A separate EPUB canonical
sequence supplies exactly one detail job per supported book. No library-sized
RAM index is introduced.

C3 source transfers use 100 rows with a bounded compact ID projection; the UI
still reads exact ten-row windows. Installed W9/1 queues retain ten-row page
numbers; W9/2 ranges retain their next-page cursor. A 201-book old-queue test
catches reinterpretation that would skip rows. Queue reads retain one handle,
a 256-byte buffer and a bounded row memo; consumed offsets remain exact.

A checked disk seen table replaces per-job marker files and is rebuilt from
durable queues on resume. Each step batches queue commits. Cursors commit
within sixteen jobs or five seconds; a cut replays at most fifteen already
durable replies. Discovery receives the first fifth of progress; completed
work advances the percentage, never a timer heartbeat. One tick yields after
each completed reply instead of a fixed ten-millisecond delay.

One checked reply record replaces JSON/sidecar/rename sets. Two header sectors
and separated payload regions retain the old readable body until commit;
readers verify payload and header integrity and can fall back after torn or
reordered writes. One explicit commit sync suffices. Legacy replies remain
readable and migrate durably. Read leases protect cached parsing from writers.
The codec covers 5,499 write/sync cuts, including persisted-sector subsets.

The HTTP worker borrows the existing 1,900-byte wire loan and returns it before
filter/parse allocation. Overflow spills once. Small identity replies stay in
memory only with 32 KiB free / 16 KiB contiguous plus overhead; fragmented or
large replies retain the SD path. TLS closes before decompression/parse when
required by C3's memory budget. All paths preserve the reader's field union,
raw updatedAt, pagination and jump buckets. A shared non-owning stream decoder
reduces flash use without changing output, bounds, truncation or cursors.

The generation owns immutable basic rows, checked locators, a disk ID/ordinal
hash table, server ranks and membership bitmaps. Source-cache replacement
cannot corrupt the prior generation. Display-field overlays and cache-clock
arbitration preserve existing incremental behavior. CRC-protected edges use
an admitted fixed buffer (16 KiB on device), partitioned bitmap OR spills,
and durable partition checkpoints. Common EPUB/CBZ masks write once; descending
series validates rather than recommits identical scope/name/alias metadata.

Generation 4 shards keyed objects into at most 128 directories per type with
strict 8.3 names. A bijective mixer chooses the bucket; eleven base-37 digits
encode the remaining 57 bits without collisions. Generation-3 prototypes
remain readable. Recursive scans keep directory cursors and yield every sixteen
entries. Only one checked head publishes a fully derived inactive generation.

Aggregate usage snapshots are deferred behind a durable dirty marker and
storage mutation revisions. Successful cache-directory creation is remembered.
SdFat maintains exact free-cluster counts in all compilation units (including
libraries, preserving ABI). FAT16/FAT32 tests compare allocation/deletion/
truncation/reboot with independently scanned oracles: 1,500 queries go from
95,622 sector reads to zero.

The normal corrected images are 6,508,432 B (X3) and 6,493,088 B (Pro), below
the unchanged 6,520,832 B flash gate. Size/LTO policy covers owned catalog
units and existing catalog activities; TLS, MicroLink and partition layouts
are unchanged. CI builds all three reader targets.

## C3 rank lookup and local progress repair

The sharded candidate passes Pro in 698.974 guest seconds but fails X3's
unchanged progress gate at 1,398.324 seconds, showing 80%. Its memory minima
are 34,840 B / 32,288 B. The inactive generation contains four complete global
ranks and part of the fifth. The old queue-byte progress weights do not account
for the large global ranks at the beginning of that phase.

Local rank progress now counts actual mapped rows and completed query commits,
with persisted counters at the existing query checkpoints. A metadata preflight
counts the complete work; canonical construction gets 75–79%, disk-index preparation 80%, completed
metadata records 80–83%, ranks 83–93%, memberships 93–97%, then references
97–99%.
A separately admitted 16 KiB cache reuses metadata totals from preflight,
reloading any page with jump buckets so their values remain exact. Large-query
work checkpoints bound replay after interruption. Paused-80% startup and a
sixty-second metadata pass now report completed records within 42 modeled
seconds. An older unpublished staging checkpoint replays local ranks from cached sources;
network checkpoints and the active catalog remain intact. This does not add a
clock heartbeat or relax the 60-second gate. The conservative host timing replay
has a 58.612-second maximum gap, versus 290.944 seconds for queue-byte weighting.

An optional read-only ordinal map avoids per-ID SD sector lookup when numeric
IDs occupy a bounded range. It validates the disk hash table first, admits at
most 32 KiB while preserving both heap floors plus 8 KiB for query work, and
falls back to the checked disk table for sparse IDs or denied allocation. It
owns no book metadata. The closed real-catalog copy's 10,020 books span 10,440
numeric values: 20,880 bytes of ordinal storage, without retaining or publishing
original IDs. A high-64-bit-ID replay with that density reduces fourteen ranks'
reads from 140,980 to 2,047. Sparse-ID, hole, CRC, owner and 1–8-row table tests
retain exact results; the small-table test also covers a partial final sector.
The next fresh X3 run is recorded separately from the retained failed candidate.

## Regression and floor interpretation

The 10k host replay enforces fewer than 800 writes, 2,000 reads, 28 MiB
written and 200 modeled SD seconds; the original implementation fails it.
Independent oracles cover 22,400 offline query identities/windows, contextual
series, hidden ties, cancellation, nullable allocation and journal epochs.
The C3 production backend has 383 query/filter/bucket oracles and a 22-second
host bound, checks short physical names and single metadata commits, preserves
the active head on staging interruption, and resumes without detail HTTP.
Seven fragmented-reserve/restart/cancel scenarios retain their original gates.

The 3,000-job queue test bounds opens/syncs at 150/300 and resume at fewer than
ten syncs. The actual 10,020-row edge codec reduces append opens from 6,693 to
862 with identical bytes/order/CRC. Stream decoder tests compare every truncation,
full/filtered output and cursor with ArduinoJson. Framing tests cover fixed,
close-delimited and chunked bodies, trailers, large headers, short reads and
borrowed-buffer aliasing. Projection audits use the pinned reader's real filters.

CI's older Android leave/return failure exposed Home clearing a caller's
cache-only lease. The wrapper now restores its previous value. Its regression
fails on the old code and passes after restoration; all 260 Linux flow tests
and the next Android emulator release suite pass. No failing scenario was
skipped or retried unchanged.

The report's empirical bytes-plus-sequential-SD floor divides received body
bytes by the measured baseline API transfer rate and adds one write of the
retained output at the independent 4 MiB SD probe rate. Header allowance is
separate. This exposes the gap to streaming throughput, while serialized
requests, HTTP CPU, FAT metadata, exact ordering/membership work, transient
writes and decode/index CPU explain additional time. It is not a calibrated
real-device saturation limit. HAL calls must not be confused with sectors,
retained bytes with transient write volume, or elapsed-minus-HTTP with CPU.

## 0.12 port

The requested `dev-0.12-device` worktree is now present. Read-only inspection
at `c8684e4876143a78e4f15df94dec94406736926c` supersedes the earlier snapshot:
its compact projection/reference format and numeric join are already implemented.
No files in that worktree were edited. Paths below are relative to its
`src/booksync/` directory.

1. Measure its existing two-feed stream first. `Catalog::openPage()` requests
   200 inventory / 100 metadata rows (`server/bookorbit/Catalog.cpp:141-142`):
   51 + 101 pages for 10,020 books, before any auxiliary work. Preserve its native
   query semantics and adapter capabilities; do not import fourteen 0.11 rank
   downloads or the C3 facet walk.
2. Port gzip negotiation/validated streaming and framing-buffer reuse beneath
   `ServerAdapter`, through its `DeviceHttp`/`HttpPort` transport. The native
   catalog parser already streams rows, so do not add a temporary JSON file,
   legacy reply-record cache, or ID-only DOM. Bring over the CRC/truncation,
   chunk/trailer, cancellation and aliasing tests at that transport seam.
3. Preserve the sole publication pointer. `ProjectionStore::commit()` seals
   and syncs the payload, syncs/closes the record stream, then calls
   `index_.commit()` (`storage/ProjectionStore.cpp:638-667`). Its sector boundary
   padding prevents later appends rewriting a published payload sector
   (`:574-584`). Do not add a separate 0.11 generation or rank-file pointer.
4. Measure compact bytes, not the legacy fixed row. New append paths measure
   variable-length row/index payloads, reuse byte-checked unchanged payloads,
   and append a 32-byte reference (`ProjectionStore.cpp:606-629`,
   `Index.h:70`). One 10,020-row reference stream is 320,640 bytes; the old
   9,643-byte row is only a legacy path and is not the normal 0.12 floor.
   Instrument encoded payload bytes and two-feed reuse before computing its
   network/SD floor. Apply bounded sequential buffering to `Codec::bytes`
   (`ProjectionStore.cpp:24-47`) and reference append if the measured call counts
   dominate; logical offsets, hashes, compare/measure modes and sync boundaries
   must remain exact.
5. Reuse its existing join before adding another map. `CatalogFrame::files()`
   calls `inventory.findNumericAlias()` and restores only `CatalogMetadata`
   (`server/bookorbit/LiveSync.cpp:75-80`). Compact lookup binary-searches
   32-byte references and reads one checked matching payload
   (`ProjectionStore.cpp:747-768`, `Index.cpp:260-284`); the legacy path probes
   only 64-byte aliases, not fourteen full records. Measure those probes and
   per-row file opens. If costly, retain worker-scoped read handles and bounded
   sector windows, with exact alias/hash/provenance checks. The 0.11 physical
   read-order technique applies; its numeric ordinals are not 0.12 identities.
   An admitted alias/reference cache can use the same bounded technique; scope
   it to one index generation, invalidate it on commit/remap, retain sparse
   fallback and verify the full alias/hash/provenance before using a reference.
6. Build native search/query keys during the existing row stream and batch
   checkpoint bookkeeping as measurements justify. Keep C3 buffers admitted
   against its internal floor, with larger scratch only on PSRAM hardware.
   Repeat cold/warm 10k Pro/X3 guest timing, progress, IO and memory tests;
   include interrupted payload/reference publication, malformed gzip and
   cancellation. Preserve the previous committed projection throughout.
