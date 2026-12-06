# Firmware catalog refresh performance

Maintainer-requested repair, 2026-12-05. Targets: 10,020 books in at most 900
guest seconds on X4 Pro and 1,800 on X3. A 1,000-fold improvement is an
ambition, not a correctness or timing gate. X4 shares the Pro implementation;
Android retains the companion worker. No new UI or settings are introduced.
No server change, device access, release or tag is part of this work.

## Measurement boundaries

The reference is `c3717caa`. Numeric-only `BOOKSYNC_REFRESH_PROFILE` telemetry
records phase elapsed time, HTTP elapsed time, received response bodies, and
catalog-backend file IO calls/bytes/open attempts. HTTP time includes transport
and HTTP parsing, not just blocked socket time. The remainder after HTTP and
storage is **CPU plus scheduling/uninstrumented work**, not a task CPU counter.
File IO counters are API operations, not SD sectors or FAT metadata writes.
The first count request and manifest page precede the initial phase observer;
aggregate setup and manifest when comparing the reference with a candidate.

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

Final measured Pro candidate (before subsequent C3-only work): **458.511 guest
seconds**, 1,306.816 host seconds; minimum free internal **109,108 B**, minimum
largest block **68,884 B**. Reference: **1,123.049 guest seconds**, 3,495.526 host
seconds; 109,176 B and 65,524 B. This is a 2.45-fold improvement on the synthetic
catalog. The private build-1077 failure is a different workload, not a valid
before/after pair.

| Phase | Before guest s | After guest s | Requests before/after | Received bytes before/after | Read calls before/after | Write calls before/after | Bytes written before/after | Opens before/after |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Setup + manifest | 77.236 | 63.446 | 52 / 52 | 4,969,933 / 473,475 | 0 / 0 | 112 / 112 | 5,540,945 / 5,540,945 | 685 / 685 |
| Transition | 0.010 | 0.010 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Sources | 869.711 | 311.521 | 1,630 / 1,630 | 59,884,895 / 3,316,066 | 10,161 / 440 | 3,314 / 846 | 11,440,359 / 11,420,954 | 20,178 / 6,427 |
| Local indexes | 101.781 | 24.063 | 0 / 0 | 0 / 0 | 11,905 / 337 | 244 / 6 | 8,286,298 / 165,791 | 1,819 / 1,181 |
| Publish | 0.289 | 0.140 | 0 / 0 | 0 / 0 | 0 / 0 | 4 / 2 | 83 / 177 | 24 / 12 |
| Consolidate/reopen | 60.653 | 44.891 | 0 / 0 | 0 / 0 | 11,973 / 731 | 36 / 36 | 16,786,341 / 16,786,271 | 1,931 / 2,681 |

| Phase | HTTP s before/after | Storage s before/after | Residual s before/after | Read bytes before/after |
|---|---:|---:|---:|---:|
| Setup + manifest | 19.135 / 4.633 | 13.409 / 13.605 | 44.692 / 45.208 | 0 / 0 |
| Sources | 330.905 / 66.844 | 252.771 / 74.686 | 286.035 / 169.991 | 13,597,337 / 15,183,120 |
| Local indexes | 0 / 0 | 44.633 / 10.154 | 57.148 / 13.909 | 16,125,696 / 8,013,453 |
| Publish | 0 / 0 | 0.271 / 0.131 | 0.018 / 0.009 | 0 / 0 |
| Consolidate/reopen | 0 / 0 | 58.501 / 38.879 | 2.153 / 6.012 | 16,368,784 / 18,826,825 |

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

The final host replay performs 963 writes, 965 reads and 26,175,391 written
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

The baseline manifest delivered 4.87 MB in 18.70 seconds of HTTP time,
approximately 260 kB/s. Final response bodies total 3,789,541 bytes; roughly
1.92 MB of response headers remain at 1,140 bytes per request. At that measured
rate, response transmission alone costs about **22 seconds**. The final journal
consolidation writes 16.79 MB in 38.88 storage seconds, about 432 kB/s. That
unavoidable final output adds approximately **39 seconds**. Their sum is a
**61-second optimistic lower-bound model**; 458.5 seconds is about **7.5 times**
that model. It is not a measured link saturation or SD sector benchmark: request
bytes, RTT, TCP/TLS work, FAT metadata and staging writes raise the attainable
floor. The model excludes those terms explicitly rather than inventing a
physical throughput measurement. The current baseline has no guest task-CPU
split. The next instrumented candidate adds the pinned FreeRTOS task runtime
counter (microseconds from ESP timer), with no stack walk, plus separate HTTP
CPU time. HTTP elapsed minus worker HTTP CPU also includes time scheduled in
other tasks; it is not a packet-level network latency measurement. A dedicated
4 MiB sequential read/write probe runs only when a disposable emulator SD copy
contains `/.crosspoint/profile-sd.request`; normal refreshes do not write probe
data. Its numeric-only `RCAL` output will calibrate the SD part of the model.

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

The named `dev-0.12-device` directory was absent during inspection. The read-only
0.12 source inspected instead is `95f94635174c0696328ce5fb2079b3cd80eb3768`,
with `xteink/firmware/src/booksync/storage/ProjectionStore.*`. No 0.12 files
are changed here.

1. Put gzip negotiation/validation and buffered HTTP framing in the
   BookOrbit adapter's `DeviceHttp`/`HttpPort` transport, below `ServerAdapter`.
   Preserve transport cancellation, delivery tickets and capability gating.
   `Catalog::openPage()` already requests 200 inventory or 100 metadata rows
   (`server/bookorbit/Catalog.cpp:91`). Recompute the wire-byte floor for these
   two feeds; do not import fourteen legacy rank downloads.
2. Keep the existing single publication pointer. `ProjectionStore::commit()`
   syncs and closes records before `index_.commit()` publishes the common
   manifest (`storage/ProjectionStore.cpp:220`). Do not add 0.11 generation,
   rank-checkpoint or page-journal files beside it.
3. Apply sequential buffering to `rowCodec`/index append, not per-record syncs.
   `ProjectionStore.cpp:14` defines **9,643 bytes per catalog record**: 10,020
   records require 96,622,860 bytes before headers/indexes. `LiveSync::catalog()`
   currently writes both inventory and metadata projections, doubling that
   record payload. The 0.11 SD floor and PSRAM peak cannot be reused.
4. Address the inventory/metadata join before calling the port fast.
   `CatalogFrame::files()` in `server/bookorbit/LiveSync.cpp:40` binary-searches
   by reading whole inventory records for each metadata row. A 10k run can read
   roughly fourteen full records per lookup. Use an adapter-private compact
   alias-to-record locator, buffered on SD for C3 and admitted in PSRAM on S3,
   then read only the matched record. Keep scope/provenance checks and exact
   alias comparison; neither titles nor hashes become identity.
5. Keep 0.12 native query rows and delivery tickets instead of importing the
   C3 legacy page-reference hint log or ten-row JSON window slicer. The wider
   transfer/retained-small-window principle applies at the native row codec.
   Build query/search keys during the existing row stream. Reuse the bounded
   collection principle where secondary memberships are needed; do not port
   0.11 rank-file rebuilding or its compact queue format into ProjectionStore.
   Existing native query semantics remain the authority.
6. Add cut-point tests for data sync, index sync and manifest publication;
   malformed/truncated gzip and cancellation must retain the previous valid
   projection. Repeat Pro/X3 guest-time, IO and memory measurements with 0.12's
   actual record sizes and matched server responses before setting its budget.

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
