# Firmware catalog refresh performance

Maintainer-requested repair, 2026-12-05. Targets: 10,020 books in at most 900
guest seconds on X4 Pro and 1,800 on X3. A 1,000-fold improvement is an
ambition, not a correctness or timing gate. X4 shares the Pro implementation;
Android retains the companion worker. No new UI or settings are introduced.
No server change, device access, release or tag is part of this work.

## Measurement boundaries

The reference is `c3717caa`. Numeric-only `BOOKSYNC_REFRESH_PROFILE` telemetry
records phase guest time, HTTP elapsed time and received response bodies.
`RCPU` uses the pinned FreeRTOS task runtime counter (ESP timer microseconds),
yielding before each sample to flush the current slice. It also records the
HTTP worker's CPU time. HTTP elapsed includes transport/HTTP handling and time
scheduled in other tasks; elapsed minus HTTP CPU is not packet-level latency.

`RHAL` counts HAL read/write calls and their requested/transferred bytes, open
attempts (including failures), metadata calls and explicit syncs. Its elapsed
time is inclusive, can overlap UI activity and worker CPU, and does not measure
SD sectors, close/seek costs or implicit SdFat syncs. Do not add CPU, HTTP and
HAL elapsed as exclusive costs. Earlier `RPROF` IO counters were logical adapter
operations, including some existence checks; they are not physical file opens.
The initial count and manifest page precede the first phase observer, so setup
and manifest are aggregated below.
The real pinned e2e server is seeded with exactly 10,020 generated books,
retaining the kit's series and role books. These are synthetic credentials and
content. This fixture establishes cardinality; it does not establish equality
with the private library's author/series distribution or string lengths.
Emulator images, private logs and test responses remain outside git. Every run
uses a separate copy under `~/booksync-review/emu-runs/refresh-speed/`.

The gate remains terminal success, percentage advancement within 60 guest
seconds, and the runner's original internal-memory floors. Pro requires at
least 32,768 free bytes and a 16,384-byte largest block. Failed runs are retained.
The X3 runner needs physical button steps: Down selects Home's second stop,
then a 1,500 ms Confirm hold requests Full refresh. The default touch gesture
does not start a refresh on X3.

## Costs and repair

The unchanged 10,020-row host replay performs 1,581 requests, 3,495 physical
file writes, 56,057 reads, and writes 34,285,316 bytes. Its deterministic SD
model charges 217.689 seconds. The three largest phase costs are sources
(101.854 modeled SD seconds), collection/reopen (55.104), and local indexes
(48.934). The baseline guest-time leaders are sources **869.711 s**, local indexes
**101.781 s**, and setup/manifest **77.236 s**. Within sources, HTTP takes
330.905 s and measured storage 252.771 s.
The firmware measurement is authoritative for guest time; this model
is a regression budget, not device calibration.

* Already-hydrated global ranks decode only IDs and jump buckets. Initial
  hydration, read-state lists, metadata and contextual series keep their fields.
  Server rank sequences remain authoritative in both directions.
* Up to eight rank pages share one durable journal transaction, capped by the
  existing 256 KiB group budget. Progress advances after publication. A failed
  group is refetched; earlier groups and the published catalog remain usable.
* Derived memberships flush at 100 distinct keys or 32,768 collected IDs,
  instead of rewriting growing author/format sets every hundred books.
* Immutable journal segments share a 64 KiB PSRAM read buffer, including boot
  replay and consolidation. Allocation denial falls back to direct reads.
  Reset, repair and epoch publication invalidate the cached source identity.
* The active catalog pointer, owner and completion stamp publish together,
  after secondary ranks succeed. Cancellation during secondary work retains
  the prior published catalog.
* Full refresh negotiates gzip on the existing adapter. CRC, size, framing and
  complete deflate consumption are checked before publishing decoded bytes.
  Pro uses admitted PSRAM output or sequential SD spill; X3 closes TLS first,
  decodes to SD in 32 KiB output blocks, and releases scratch before JSON parse.
  Saved cache payloads remain plain JSON.
* C3 full refresh fetches 100-row source pages with an ID-only parse filter.
  Saved replies retain all server fields. Bounded streaming extracts the exact
  existing ten-row browser windows under the original JSON allocation cap.
  A single canonical global sequence supplies detail IDs.
* C3 cache references use append-only 136-byte page hints, including CRC and
  a Bloom membership filter. False positives are checked against the actual
  JSON row; old/new hint union prevents false negatives. A torn tail is repaired
  before appending. Adaptive hash-partition compaction uses admitted 544-byte scratch blocks
  and publishes only after sync;
  concurrent readers/writers retain the complete original log. Cached write
  effects stream one row at a time into a separately budgeted temporary file.
* C3 cache JSON and queue records use 256-byte buffered reads.
  Queue offsets count consumed bytes, never the file's read-ahead position.
* C3 stores remaining list pages as one range, with one durable range marker.
  The plan still executes each individual page. A durable cursor is saved at
  most every sixteen completed jobs or five seconds; a cut replays at most
  fifteen completed jobs, whose payloads are already durable. Installed single
  rows and `W9 1` checkpoints remain readable; `W9 2` checkpoints retain the
  next page inside a range. Partial installed prefixes are completed without
  duplicate or skipped jobs. Discovery receives a bounded first fifth of
  progress; completed work, never a clock heartbeat, advances the percentage.
* C3 detail IDs are deduplicated exactly in sixteen binary bucket files,
  rebuilt from the authoritative queue at startup. Each canonical page appends
  up to 100 detail jobs in one synced write, followed by bounded bucket appends.
  Lost derived buckets are rebuilt; IDs are compared exactly, never by title
  or probabilistic membership.
* C3 writes one durable usage-dirty marker before a full-refresh payload
  mutation, defers repeated aggregate snapshots, and flushes the total at
  completion. A restart with that marker scans actual files before applying
  budgets. An open-mode write forces a fresh snapshot. Payloads and sidecars
  retain their own durability; only the aggregate is deferred.
* Full C3 budgets reuse Home/sleep byte totals only while their storage
  mutation revision remains unchanged. Writable opens, writes, syncs, closes,
  renames and removals invalidate that revision through a weak storage hook;
  a mutation during a scan forces a new scan on the next check. New runs reset
  the snapshot. Full mode always fetches; it reads the previous payload size
  for replacement budgets instead of parsing a freshness sidecar twice.
* Cache file publication reuses existence checks and skips redundant removal
  operations for new files. Failed backup recovery preserves the old backup.
  Cut-point tests cover every publication stage.
* HTTP framing shares a fixed 256-byte client buffer across headers, chunk
  lines and body readers. Read-ahead across the header/body boundary is drained
  before another socket read. Existing deadlines, retry and cancellation rules
  still apply.

The existing API is already at its page caps: books 100, manifest 200
(`server/src/modules/koreader/dto/koreader-catalog-query.dto.ts:87,175`, BookOrbit
`c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7`). There is no field-selection query
in that DTO. Gzip and Brotli are already registered globally at
`server/src/main.ts:96` at that same pin. A read-only probe measured a book page
at 37,134 identity bytes versus 2,071 gzip bytes, and a manifest page at 97,871
versus 9,780. Proxy response headers add approximately 1,140 bytes per request.
Keep-alive and Pro's PSRAM reply buffer already existed; they are retained.
C3 retains one detail request per book: the list mapper omits files, device
paths and detail metadata (`koreader-catalog.service.ts:1187,1208,1269` at the
same server pin). Dropping those requests would change offline detail and
download behavior. Duplicate detail discovery across saved views is removed.

The tightened host gate requires fewer than 1,000 writes, 2,000 reads, 28 MiB
written and 200 modeled seconds on this replay. Original source fails it.
Original HTTP framing also fails the new transport-call bound. Tests exercise
all 22,400 offline query identities/windows, contextual ordering, cancellation,
allocation denial, page resume, journal epoch changes, gzip corruption and
truncation, framing boundaries, and restart after every page of a compact range.

## Evidence and limits

An intermediate Pro candidate passed the unchanged emulator gate in **477.297
guest seconds** (1,335.786 host seconds), with internal minimum **108,980 B**
and largest-block minimum **65,524 B**. It fetched 1,682 response bodies totaling
3,789,478 bytes. This is supporting evidence, not final-head sign-off.

The supplied real-device build-1025 log never completes inventory and contains
no completed manifest/source/index phase. A matched emulator/device timing
factor cannot be calculated from it. Comparing its 30-second failed inventory
wait with a fresh synthetic run would compare different work and a timeout.
No physical-device access is authorized for this task.

## Pro phase comparison

Latest matched Pro comparison: **1,101.883 → 442.049 guest seconds** (2.49×),
with the same 10,020-book fixture and full numeric telemetry on both builds.
The baseline replay adds measurement hooks to `c3717caa`, not performance fixes.
It passes the unchanged gate. Candidate `b5de1985` also passes, with free internal
minimum **108,304 B** and largest block **65,524 B**; baseline minima are
108,284 B / 65,524 B. Both include the optional sequential SD probe. The private
build-1077 failure remains a different workload, not a valid before/after pair.

All paired columns are **before / after**. CPU and HAL times overlap other
columns as described above.

| Phase | Guest s | HTTP s | Worker CPU s | HTTP CPU s | Inclusive HAL s |
|---|---:|---:|---:|---:|---:|
| Setup + manifest | 74.919 / 61.123 | 19.099 / 2.669 | 43.819 / 41.765 | 4.209 / 1.079 | 15.890 / 16.397 |
| Transition | 0.019 / 0.018 | 0.000 / 0.000 | 0.017 / 0.017 | 0.000 / 0.000 | 0.000 / 0.000 |
| Sources | 853.571 / 297.022 | 329.591 / 69.581 | 333.799 / 141.942 | 83.955 / 29.273 | 290.693 / 116.408 |
| Local indexes | 95.390 / 23.167 | 0.000 / 0.000 | 55.889 / 11.545 | 0.000 / 0.000 | 38.550 / 11.394 |
| Publish | 0.268 / 0.121 | 0.000 / 0.000 | 0.047 / 0.015 | 0.000 / 0.000 | 0.248 / 0.119 |
| Consolidate/reopen | 60.142 / 43.365 | 0.000 / 0.000 | 8.387 / 5.875 | 0.000 / 0.000 | 69.411 / 47.126 |

| Phase | Requests | Received body B | HAL reads / B | HAL writes / B | Open attempts | Metadata calls | Explicit syncs |
|---|---:|---:|---:|---:|---:|---:|---:|
| Setup + manifest | 52 / 52 | 4,969,933 / 473,475 | 0 / 0; 0 / 0 | 117 / 117; 5,540,950 / 5,540,950 | 172 / 172 | 2,044 / 2,036 | 117 / 117 |
| Transition | 0 / 0 | 0 / 0 | 0 / 0; 0 / 0 | 0 / 0; 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Sources | 1,630 / 1,630 | 59,884,931 / 3,316,011 | 10,161 / 440; 13,597,337 / 15,183,120 | 3,384 / 916; 11,440,533 / 11,420,964 | 5,335 / 1,918 | 58,094 / 20,773 | 3,384 / 916 |
| Local indexes | 0 / 0 | 0 / 0 | 11,905 / 337; 16,125,696 / 8,013,453 | 258 / 20; 8,286,326 / 165,819 | 735 / 496 | 3,874 / 850 | 258 / 20 |
| Publish | 0 / 0 | 0 / 0 | 0 / 0; 0 / 0 | 4 / 2; 83 / 177 | 6 / 3 | 60 / 30 | 4 / 2 |
| Consolidate/reopen | 0 / 0 | 0 / 0 | 11,973 / 731; 16,368,820 / 18,826,697 | 40 / 38; 16,786,392 / 16,786,147 | 1,789 / 1,192 | 2,500 / 2,444 | 40 / 38 |

The three largest baseline phases are sources **853.571 s**, local indexes
**95.390 s**, and setup/manifest **74.919 s**. Sources alone include 329.591 s
of HTTP, 333.799 s of worker CPU and 290.693 inclusive HAL seconds. The fix
reduces those source measurements to 69.581 / 141.942 / 116.408 s respectively.
Request count stays identical: compression and reduced per-record IO explain
the improvement, rather than omitting catalog views.

The host replay supplies actual process CPU counters (not guest CPU):

| Phase | Host CPU s before/after |
|---|---:|
| Setup | 0.000369 / 0.000341 |
| Manifest | 0.037195 / 0.037654 |
| Transition | 0.000017 / 0.000017 |
| Sources | 0.354158 / 0.334520 |
| Local indexes | 0.039544 / 0.021682 |
| Publish | 0.000148 / 0.000081 |
| Consolidate/reopen | 0.027241 / 0.024295 |

An earlier host candidate replay performs 963 writes, 965 reads and 26,175,391 written
bytes, with 3,133,013 bytes peak admitted arena, 152.083 modeled SD seconds
and 0.419 process CPU seconds. The host uses recorded/uncompressed synthetic
responses; its CPU and byte counts do not include firmware HTTP/gzip.

The C3 wider-page/reference candidate failed the unchanged progress gate at
74.798 guest seconds (181.123 host), with 43,064 B free internal minimum and
38,400 B largest-block minimum. It completed work while the discovery estimate
still displayed zero. Discovery now receives the first fifth of progress;
only completed jobs advance it. The first fifth fixed initial discovery, but that follow-up also failed the
60-second gate at **861.142 guest seconds**, with 959 HTTP requests accounting
for 59.316 seconds in the source phase. It retained the same 43,064/38,400 B
memory minima. Queue buckets, grouped appends, deferred usage snapshots and
batched cursors address that remaining local work; a fresh run is pending. Its
earlier telemetry covered transfer/inflate IO only, so C3 zeros must not be
interpreted as no cache/queue SD work.

The rebased C3 run (direct progress scaling and external-inventory revision
cache) reached 42% at 999.502 guest seconds. Its source phase had made 3,276
requests, received 6,110,048 bytes and written 105,305,082 bytes through the
transfer/inflate instrumentation. This is a new measured bottleneck: saving
expanded response bodies dominates their compressed wire size. This candidate
continues running; it is not a passing 30-minute result.

The next candidate admits a contiguous, verified gzip output only when the
32,768-byte free reserve and 16,384-byte free block can coexist with both the
output and inflater state. The output replaces the circular dictionary; it
is not allocated beside another 32 KiB dictionary. Allocation denial and replies
over 48 KiB keep the existing bounded SD path. TLS is already closed, and JSON
pools are prepaid. This avoids writing expanded temporary bodies and reading
them again just to parse them.

For this admitted C3 path, cached book lists retain the union of the list
reader's fields (ID, title, authors, series name and added date), with top-level
pagination and letter buckets preserved verbatim. Rows are stripped in place by the bounded JSON scanner, preserving the
retained raw tokens, before the first filtered parse. No second DOM is built. Detail replies retain exactly the existing detail reader filter,
including card and file/download context. Other catalog endpoints retain their
complete response. Cached files remain plain JSON and use the same synced
replacement protocol. The regression compares every 10-row view with the rich
source and preserves the original source on output failure. A host replay of
10,100 rich rows writes 2,044,240 bytes in 0.025 CPU seconds; its byte and CPU
ceilings guard against retaining the rich source or rebuilding whole-page DOMs.
The gzip suite now runs the same valid/corrupt/truncated/cancelled fixtures
through both circular and contiguous output, including an undersized output.
Firmware timing and memory proof for this candidate are pending.

### Transfer and write lower-bound model

The matched baseline manifest delivered 4,871,488 body bytes in 18.675 HTTP
seconds: approximately **260,863 B/s**. Candidate response bodies total
3,789,486 B. At that observed API transfer rate their body transmission takes
14.5 seconds. A separate 4 MiB guest SD probe measured Pro sequential writes
in **2.411368 s** (1,739,388 B/s), reads in **1.365617 s**; X3 writes in
**3.196367 s** (1,312,209 B/s), reads in **1.748420 s**, using 64 KiB / 2 KiB
chunks respectively. The final Pro catalog contains **16,786,156 bytes**;
writing that once at the probe rate takes **9.65 s**.

Thus the measured-rate **body + final-output model is about 24.2 s**. Adding
the earlier approximate response-header allowance (1.92 MB, not captured wire
bytes) makes it about **31.6 s**. The 442.049 s result is **18.3× / 14.0×**
these two models. This is a model for the existing request plan, not a calibrated
physical limit: the API measurement includes HTTP CPU/latency and is not raw
link saturation. Serialized round trips, request/TLS bytes, FAT metadata,
staging and exact server ordering/membership are excluded. Some requested rank
bytes could be avoided only by proving identical local ordering and membership;
no such equivalence is claimed. These limits prevent an unsupported claim that
all 3.79 MB are intrinsically necessary or that the observed rate is the
hardware's maximum. Real-catalog bytes/shape and the final X3 result remain
pending.

The probe runs only when a disposable SD copy contains
`/.crosspoint/profile-sd.request`; ordinary refreshes never write probe data.

A subsequent C3 candidate reached the same 36% at **296.131 seconds**, versus
790.822 seconds before grouped queue/cursor/usage writes. It failed the unchanged
progress gate at **364.601 guest seconds**: double rounding and the old job
weights no longer represented the faster enqueue phase. At 1,026 source
requests it recorded 53.076 HTTP seconds, 200.356 inclusive HAL seconds,
33,118 reads / 27,744,421 bytes, 7,261 writes / 23,913,499 bytes, 10,144 counted
opens, 24,203 metadata calls and 7,713 syncs. Those opens precede instrumentation
of the direct open-for-read/write helpers. The new weighted replay includes
6,991 list jobs and 10,000 details; direct scaling removes double rounding and
its maximum percentage gap is **56.2 modeled seconds**. Runtime proof is pending.

The native fragmented-reserve regression now uses 201 C3 books, so it exercises
multiple 100-ID transfers under the unchanged 2,048/2,292/7,156-byte limits.
The wider page holds numeric IDs, never 100 full book objects. Full reference
compaction uses small independent blocks; device builds preserve the existing
32 KiB / 16 KiB gate, while native tests retain their existing prepaid fragmented
C3 budget. No memory or progress gate is lowered.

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
6. Build native search/query keys during the existing row stream and batch
   checkpoint bookkeeping as measurements justify. Keep C3 buffers admitted
   against its internal floor, with larger scratch only on PSRAM hardware.
   Repeat cold/warm 10k Pro/X3 guest timing, progress, IO and memory tests;
   include interrupted payload/reference publication, malformed gzip and
   cancellation. Preserve the previous committed projection throughout.

The first retained-output C3 candidate failed the unchanged 60-second progress
gate at 478.973 guest seconds (902.608 host), with internal minima
36,236 B free and 41,968 B largest block. Reduced byte volume alone did not
suffice. The next candidate loans one prepaid 1,900-byte JSON arena during
HTTP, spills overflow exactly once to SD, and releases the loan before building
the JSON filter. Identity responses materialize before release; gzip output
owns a separate admitted buffer. Cached output uses the existing prepaid 2 KiB
transfer buffer for sequential writes. The bounded spill regression now covers
1/1,899/1,900/1,901/6,201-byte replies across three transport fragment sizes;
fragmented native C3 normal/restart/cancel tests pass. Guest timing is pending.

Catalog error diagnostics now report parser error, HTTP status and byte count,
without response previews. The source guard rejects payload-preview logging and
checks loan release before filter construction. Task telemetry regression checks
CPU versus elapsed time, nested SD scopes, reset and counter rollover.

The C3 accounting loop also reopened all three authoritative queue files after
every completed job. Their committed byte lengths are now read once at startup
and updated only after a successful append/sync. The 10,020-visit regression
checks exact physical queue/bucket sizes, zero accounting opens, and resume.
The cache's 256 owned hash directories use a 32-byte successful-creation set,
reset on account/cache wipe; failed creation is retried. The regression bounds
10,020 directory visits to 256 creates and exercises failure/reset. This avoids
repeated directory creation probes for both payloads and metadata.

### C3: one atomic reply record instead of payload and metadata files

The latest 10,020-book C3 attempt fails at 1,985.177 guest seconds. Its list
phase alone takes 1,842.248 seconds: 6,985 HTTP requests / 14,418,043 received
bytes, 1,081.247 inclusive HAL seconds, 73,023 open calls, 75,280 metadata
calls and 23,363 explicit sync calls. Its first 395 details take 86.954 seconds,
including 58.598 HAL seconds, 2,791 opens and 4,165 metadata calls. Network
elapsed is only 13.543 seconds for those details. Smaller body buffers and
fewer bytes cannot remove these directory and publication operations.

The next C3 representation stores one reply and its existing IndexEntry metadata
in a single file. Two 512-byte CRC-protected headers point to separate current
and next payload regions. The worker writes the inactive body and alternate header, then commits them
with one sync. Every reader verifies the body checksum: a header persisted
ahead of an incomplete body falls back to the untouched active pair. A partial
body, header or sync leaves that older verified header/body available. Payload checksums, owner/key checks,
bounded offsets and logical-length readers keep headers and unused capacity out
of every JSON consumer. A read lease protects a selected cached snapshot while
the adapter parses it; a writer cannot reuse that region during a read.

There is no library-sized RAM index. Regions grow geometrically and reuse their
capacity on later refreshes; the storage budget counts physical file sizes.
This trades additional retained SD capacity for fewer opens, directory walks,
new-file allocations and renames. Legacy JSON/sidecar replies remain readable
until a replacement is durable. Pro/X4 keep their existing catalog/rank format.
No API, setting or reader field changes. Detail snapshots also retain the raw
updatedAt field used by incremental refresh, without adding another JSON tree.

The standalone record test currently passes 5,499 interrupted write/sync cuts,
verified fallback, owner isolation, metadata-only updates, region reuse and
logical bounds. Its 10,020-record replay performs 50,100 writes / 10,020 explicit
syncs / 20,520,960 bytes in 0.093 host CPU seconds. Firmware integration passes the native fragmented-reserve scenarios, including
legacy migration and warm region reuse. Full guest timing and cached/write-through
path verification remain pending.
The per-reply record format is not a proposed 0.12 port: ProjectionStore already
owns its projection and commit pointer. Only the bounded IO, transport and
validation techniques apply there.

### Follow-up C3 subphase measurements

A partial, intentionally stopped diagnostic resumed 217 detail requests from a
copy of the earlier failed synthetic state. It is not a fresh acceptance run.
It measured 25.365 guest seconds: HTTP 7.401 s, inclusive HAL 9.181 s, inflate
0.375 s, filter construction 0.120 s, JSON parse 1.722 s, cache store 10.146 s,
and post-fetch detail handling 0.033 s. All 217 replies were gzip, none identity.
Per-reply storage (46.8 ms), HTTP (34.1 ms) and parsing (7.9 ms) dominate; caching
the filter or changing TLS close behavior would address much smaller terms.

The small identity-copy optimization therefore covers a separate measured-code
path, not the main detail workload. It retains at most 1,900 bytes only when
32 KiB free / 16 KiB contiguous plus a 4 KiB overhead reserve remain; otherwise
the original SD materialization remains. The native firmware test forces both
the fragmented fallback and an admitted 201-book identity-copy run.

A separate 221-source diagnostic measured 442 physical-free-space checks in
0.179 guest seconds, ruling these scans out as a primary cost on this image.
The pinned SdFat maintained-count option still removes repeated full FAT reads:
1,500 host queries read 95,622 sectors before, zero after. FAT16 and FAT32 counts
match independently mounted full-scan oracles after allocation, deletion,
truncation, preallocation and reboot. It changes the volume object by four bytes
and is defined for every compilation unit/library to preserve ABI consistency.

The queue reader now retains one handle and a 256-byte buffer, plus a bounded
257-byte row memo for repeated range pages. Appends invalidate the read lease
before publication. Its real-adapter replay reads 10,020 jobs with one open,
and 1,000 requests for the same range with one read/open; exact cursor, long-row,
append and resume checks remain. Fixed pacing drops from 10 ms to one RTOS tick
per completed request: 17,011 jobs add at most 17.011 s of explicit idle time,
instead of 170.110 s, while yielding after every reply.

The record codec now needs one explicit commit sync per reply rather than two.
Its tests cover 5,499 write/sync cuts, including arbitrary persisted sector
subsets with either header current. The untouched active body/header and payload
verification are required parts of this protocol; unchecked header-only reads
must not publish a cached body. The native test converts all generated records
back to installed legacy JSON/sidecars, opens lists/details with zero HTTP,
migrates them, refreshes repeatedly without growing reused regions, and again
opens list/detail cards through the real cached UI path with zero HTTP.

## Real-shape correction and C3 request growth

A read-only extraction from the closed CI1077 emulator image, copied beneath the
owned run directory, recovered only anonymized structural data. Its 51 stored
manifest pages total 5,337,480 bytes and contain 10,020 books, 2,725 author names,
1,482 primary series, and 5,094 books with EPUBs (5,135 EPUB files). EPUB books
have 5,840 author links and 3,228 primary-series links, spanning 2,660 authors and
1,422 primary series. No real titles, names, paths, account fields or identifiers
are included in this report or committed fixtures. The older count-only seed
(10 authors / 3 series, almost all EPUB) is not a shape-matched acceptance case.

C3's existing `browseQueries` emits 48 order/status variants for a facet with an
implicit default sort (`core/Mirror.h:49`). At the recovered cardinality, authors
and primary series alone imply over 200,000 requests even before extra pages,
other scopes or details. At the diagnostic's 34.1 ms mean detail HTTP time that
would be over 6,800 seconds of serialized HTTP; this is a workload model, not a
measured minimum empty-response RTT. File optimizations cannot meet the target
while preserving that enumeration.

The C3 repair must therefore derive existing views from server ranks, as the
S3 implementation already does. This changes the backend of shipped controls,
not their UI or available settings. The source contract is pinned BookOrbit
`c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7`:

- `server/src/modules/opds/opds-book.service.ts:325-338,344-413` applies ordinary
  membership predicates before the same ordering; author membership is exact
  author-name equality. Smart scopes bypass ordinary filters, including format
  and read status (`:366-369`), so a global EPUB-only dataset is insufficient.
- The sort tuples, including tie and NULL behavior, are explicit at `:88-113`.
  Keep server sequences for both directions; never reverse or re-sort locally.
- Series context can replace primary series fields (`:1561-1575`), and scoped
  series sorting needs its own server order. Retain both scoped directions.
- Jump buckets are ranked with the same server tuple (`:1087-1102`), so filtering
  those rank positions preserves hidden primary-author sort keys and collation.

### Bounded C3 derived store

Use all-format global ranks for seven sorts in both directions, plus the three
read-state membership queries. Fetch one membership sequence per library,
collection and SmartScope; fetch both series-context directions per series.
Author membership comes from the canonical all-format rows, not per-author
requests. Keep the existing EPUB per-book detail snapshots and dashboard shelves. The
separate EPUB canonical sequence fixes the detail queue; all-format ranks exist
for exact SmartScope behavior, not to fetch unsupported-format detail cards.
This bounds requests by books/pages and series/scopes, rather than multiplying
every author/series by 48.

A staging generation contains a disk hash table from book ID to a canonical
ordinal, a fixed locator array, server-order ordinal files, and compact scope
bitmaps. A sequential immutable snapshot keeps only displayed row fields, with fixed
locators and per-row checksums. It belongs to the generation, so replaying or
overwriting a cached network page cannot invalidate the previous catalog. Small
checksummed overlays retain incremental changes to displayed fields. This is
not a duplicate rich-book store, and no library-sized RAM vector is required.

Append CRC-protected `(scope hash, ordinal)` edges in bounded page batches.
Build bitmaps by partitioned streaming with an admitted fixed scratch set;
overflow spills/merges partial bitmaps rather than dropping memberships. A
partition checkpoint follows durable outputs. Rank building similarly commits
one source query at a time. Retry repeats only uncommitted local work; duplicate
edges are idempotent. The current active generation stays usable throughout.
Publish the new owner/version/clock/generation pointer only after all ranks,
locators, bitmaps and checksums are complete. Prefer a later explicit cached
view refresh over the generation using the cache's monotone use clock.

Offline queries intersect bounded bitmaps while streaming a server rank; only
the requested rows are decoded. Preserve SmartScope filter semantics, scoped
series display context, all counts and server jump buckets. Existing installed
legacy unfinished journals remain resumable through their old walk; an explicit
new Full refresh selects the new layout. Keep the reading, cancellation,
progress and memory gates, and budget both active and staging generations.

Acceptance still requires a shape-matched synthetic server run on Pro and X3,
the real Pro run, and exact-head CI. This section is a design and current work
record, not evidence that the new C3 backend has passed those gates.

## C3 derived backend implementation checks

The implementation now uses shared all-format server ranks, a separate EPUB
canonical detail sequence, scoped series ranks in both directions, and checked
membership masks. Immutable basic rows and locators belong to one of two
complete generations; only a checked head record publishes the new generation.
Cached network pages may be replaced without invalidating the previous basic-row
snapshot. The native firmware passes 383 independent rank/filter/bucket oracles,
including hidden tie keys, secondary-series membership, named series, later
windows, and SmartScope ignoring ordinary filters. This replay takes 294 HTTP
requests and 3.119 host seconds (22-second work/time limit).

A staging interruption after canonical construction leaves the active pointer
byte-identical and offline list/card reads usable. Resuming the local index
makes no additional detail requests. All seven existing fragmented-memory,
one-restart and cancellation scenarios pass, including 2 KiB fragments.

The first shape-matched C3 attempt failed the unchanged progress gate at
177.287 guest seconds (internal minimum 35,392 B, largest observed block minimum
62,364 B). Discovery's early sample spent 132.706 of 138.660 guest seconds in
inclusive HAL work: 6,284 opens, 6,061 writes, and 3,297 syncs. Cache storage
accounted for 19.485 s and HTTP for 14.548 s; queue bookkeeping dominated.
The repaired queue batches append publication and replaces per-job marker files
with a checked disk seen table rebuilt from durable queues on resume. Its real
adapter regression saves 3,000 discovery jobs with 150 queue opens / 300 syncs,
and rebuilds the derived seen table with fewer than ten syncs. Detail dedup also
uses that table, including adversarial IDs sharing the same low bits.

All-format rank cache pages retain only IDs and contextual series names; the
canonical page retains the complete reader list projection. Memory and SD
projection paths produce identical compact bytes, and retain root metadata and
server jump buckets. Ordinary browser/legacy cache keys retain their existing
row fields. This removes repeated row materialization without changing API
parameters or server behavior.

The opt-in profile C3 binary is 6,542,384 bytes in its existing 6,553,600-byte
app partition. The owned catalog units and catalog adapter share the existing
size/LTO policy; TLS, MicroLink and partition layouts are unchanged. The Pro
profile build also fits. Subsequent shape-matched timing runs remain in flight;
these checks do not establish either end-to-end timing target.

The supplied redacted device-1025 log contains no completed matching inventory,
source or index phases: only three failure/pause markers. An emulator/device
compute-speed factor cannot be inferred from it. Fixed timeout durations are
not a substitute for completed matched work.


The reproducible test shape is `xteink/test/fixtures/refresh-shape.json.gz`:
only numeric lengths/counts, anonymized graph indexes and seven format labels.
Nodes, title/name lengths and book order are shuffled; edges are rewired within
EPUB/non-EPUB classes while preserving every degree and format count. Per-file
sizes and paths are omitted. No original names, titles, book IDs, relationships
or account values are retained. `tools/test/test-refresh-shape.py`
checks this vocabulary and the exact graph degrees/file-format counts.
`python3 tools/e2e/seed_refresh_shape.py --state <disposable-state>` starts an
isolated Compose project, seeds it through existing administrative APIs, checks
the manifest shape, and leaves its fault proxy running. Rare non-EPUB/CBZ files
are metadata-only fixtures; these runs test refresh, not downloading them.
Provision blank disposable cards with
`tools/e2e/provision_refresh_shape.py --state <seed-state> --emulator-state <card-root> --runner <tools/emu-loop> --device x3|x4pro`.
It invokes the runner's unchanged `seed-e2e`, overriding only the synthetic seed
ports; its identity-overwrite guard remains in place.
The separately extracted closed snapshot has 1,480 server series facets versus
1,482 distinct primary-series strings; their total links both equal 8,141.
The synthetic shape preserves primary-name cardinality, author links, primary
series links, multi-file counts and format mix; it does not reproduce private
secondary-series edges or read-state history. Dedicated native oracles cover
those semantics independently.


The primary S3 section projection now retains exactly the reader's requested
fields plus `readingCount` and `finishedCount` for local sorting/filtering.
Unused preview books previously increased parse/storage and later index work.
The projection regression and a contract check against the pinned reader's real
JSON filter protect every displayed field. Manifest records remain complete.
C3 membership edges use a fixed 16 KiB device buffer (2 KiB in the existing
fragmented native fixture), plus admitted EPUB/CBZ masks. The actual bucket codec
replay reduces 10,020-row append opens from 6,693 to 862; data/CRC/order match
exactly and append failures stop the writer. Common format masks write once.


## Final flash-budget correction

The normal C3 image initially linked at 6,536,016 bytes and failed the existing
99.5% slot budget (6,520,832 bytes). Sharing one bounded stream JSON decoder
across file/slice/row adapters and extending the existing size/LTO policy to the
BookOrbit catalog controls, followed by the sharded directory layout, reduced
the normal image to 6,506,240 bytes: 29,776 bytes smaller, 14,592 bytes below
the gate. Direct memory parsing, wire loans, JSON fields and
logical read bounds keep their existing behavior. The shared decoder regression
compares every truncation, full/filtered output, consumed cursor and bounded row
stream against ArduinoJson's original path. All seven native C3 scenarios and
383 ordering/filter/bucket oracles pass with the shared decoder.

The earlier shape Pro/C3 binaries failed progress at 693.036 / 1,454.948 guest
seconds respectively. Their minima were 107,724 / 34,928 B internal free and
65,524 / 37,712 B largest block. Those failures remain retained; the former
predates the target branch's derivation fixes, and the latter predates the
larger edge buffer/common format masks. Superseded partial combined runs were
stopped when the normal flash-budget failure was discovered. They are diagnostic
samples, not acceptance evidence. Final acceptance runs use the corrected build
and run serially to keep synthetic server load comparable.

## Final-candidate storage and compatibility checks

C3 generation 4 shards keyed objects into at most 128 directories per type.
The file names are strict 8.3: a bijective 64-bit mixer chooses the bucket and
11 base-37 digits encode the remaining 57 bits. This avoids large flat FAT
directories and long-name directory entries without collisions. The checked
head still reads generation-3 prototypes; a fresh refresh writes generation 4
into the other generation and publishes only after all derivation succeeds.
Recursive scans retain directory cursors and yield every 16 entries. The
383-query native replay checks the physical names and one commit per series
name/alias, as well as ordering and content.

A direct read-only API probe against the synthetic server accepted 100 book
rows and rejected sizes 200, 500 and 1,000 with HTTP 400. Deployed W9/1
checkpoints retain their original ten-row pages; widening an unfinished queue
would skip rows. A 201-row legacy-queue regression checks every detail.

CI on 6d00dc43 passed all three firmware simulator jobs. Its Android emulator
leave/return scenario exposed a nested cached-only navigation lease being
cleared by Home's first paint. That wrapper now restores the caller's previous
value; a regression checks both ordinary and nested paint. The failure is
retained and is not retried unchanged.
