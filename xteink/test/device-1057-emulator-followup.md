# 1057 emulator follow-up

Status: validation in progress; no replacement build is qualified yet.

The unmodified eink-qemu runner rejected CI build 1057 on the copied signed-in
X4 Pro state: internal minimum 23,708 B, largest block 29,684 B, progress stuck
at 15%, no terminal success. Its report is
`emu/reports/20261205-014351-235000-x4pro-full-refresh` outside the repository.
The earlier isolated-driver counterfactual of 36,396/17,008 B is superseded.
It did not model all concurrent lifetimes and did not establish acceptance.

## Memory

The diagnostic firmware measured the actual S3 system stack reservations and
first-HTTPS high-water use:

| Task | Requested B | Used B | New reservation B |
|---|---:|---:|---:|
| ESP timer | 8,704 | 976 | 3,072 |
| TCP/IP | 4,608 | 1,680 | 3,584 |
| System events | 4,608 | 1,924 | 3,072 |
| Timer service | 3,120 | 744 | 1,536 |

These save 9,776 internal bytes. Dictionary task storage, bidi scratch and font
scan scratch become demand allocations on S3, as already on C3. The dictionary
task still gets an internal FreeRTOS stack. CPU-owned TLS, JSON, journal, packet
and HalFile storage retain their existing external allocation policies.

The internal heap total measured 263,132 B with diagnostics, versus 254,852 B
in 1057: demand storage and linked instrumentation affect the available total.
Font prewarming remains a live foreground transient, so its entire BSS saving
cannot be credited at the minimum. The accounting regression starts from the
observed 1057 trough and includes that transient, alignment and table overhead;
it estimates 38,092 B, without predicting fragmentation. Old configuration
fails that regression at 23,708 B. Full firmware measurements remain decisive.

New S3 inventory requires 32 KiB free and a 16 KiB block, before directory IO.
At the recorded low heap it fails immediately rather than waiting for storage
memory held by the same operation. The existing prepaid cleanup path retains
its smaller bounded working set. The production guard regression fails on
1057's source and passes with the new admission policy.

## Catalog throughput and progress

The catalog JSON adapter called HalFile once per byte, acquiring the SD mutex
each time. Parsing now reuses Full refresh's existing 2 KiB PSRAM transfer
reserve. A representative 84,301-byte manifest needs 42 SD reads, versus 84,301
before; the regression also covers short reads, EOF and unsigned bytes.

The first buffered diagnostic candidate reached the end of the 10,020-book
manifest at guest 178.358 s, versus 296.984 s in 1057. Its measured minimum was
39,052 B and largest block 31,732 B, but it still failed the progress gate at
15%. That candidate is not qualified.

Metadata previously held 15% until all twelve metadata lists finished. Book
progress then counted those twelve lists again, jumping to approximately 42%
before the first large book list had completed. Equal weighting gave a tiny
percentage interval to a potentially enormous list.

The corrected plan loads the existing dashboard/entry documents first, uses
their browse counts for metadata progress, and counts committed book rows plus
the additional work of first hydration. Replayed durable pages contribute to
the same plan. No synthetic timer advances or deadline extensions are used.
Host tests reject the old frozen-metadata/jump behavior and pass the new plan.

## Bounded persistence

At 10,000 books, replacing the full manifest index after every 200 rows and
rewriting all hydrated IDs after every 100 rows produces quadratic SD work.
The second diagnostic reached 31% with 9,000 hydrated rows but failed the
60-second progress deadline. It is not qualified. Incomplete manifest indexes
and hydrated IDs now append bounded page records. Completing the manifest
publishes the legacy offline index once. Resume reads both the older full
records and the new append records; interruption regressions exercise both.

PageJournal consolidation previously read values in logical-key order, reopening
the same SD segments repeatedly. It now copies in physical segment/offset order,
with prefix tombstones first so replay preserves surviving children. A host
fixture reduces 81 source opens to four. Concurrent journal changes still defer
publication and retain the existing atomic generation switch.

Global rank requests ask for jump buckets on the first page only. The pinned
server recomputes buckets across the entire filtered library for each request
(`server/src/modules/koreader/koreader-catalog.service.ts:468-474`, pinned
`c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7`). Later pages never consumed those
buckets. Removing the unused request avoids that repeated server work.

## Further persistence regressions

A source-library, collection or smart-scope list previously rewrote its growing
membership vector for every book. For 10,020 rows that is 401,641,680 bytes,
versus 80,160 bytes when the completed list is written once. Compact durable
pages reconstruct the vector on resume; an incomplete list is not published.
The interruption fixture fails before at 345 writes / 321,080 bytes and passes
after at one write / 1,960 bytes for 245 members.

Metadata previews were duplicated in both section rows and completed-page
checkpoints. Checkpoints now retain IDs and a format flag, while the complete
section rows preserve previews. Resume restores primary-order rows from those
records; older complete checkpoints remain readable. The regression rejects
the duplicate checkpoint and verifies preview preservation after resume.

First hydration now uses a bounded 128 KiB PSRAM read-ahead window over the
manifest. Eight neighboring books require one physical read, versus eight;
the unchanged offline browser remains separately bounded.

Physical journal segments formerly occupied one growing FAT directory. New
segments use two bounded numeric directory levels. A third head field records
the legacy flat prefix, preserving one-field and two-field heads, mixed append,
restart and consolidation. New segments use a separate `segments/` namespace,
so an installed numeric flat file cannot become a directory parent. A FAT
file-versus-directory regression fails before (eight failures) and passes
after. The 1,500-segment fixture fails the new bound before
(max directory 1,500, modeled lookup work 1,125,749) and passes after (64 and
69,555). Atomic head publication and interrupted-write tests remain in place.

Candidate 27, containing these fixes together, still failed signed-in Full
refresh: internal minimum 48,856 B and largest block 31,732 B pass memory, but
an observed percentage gap was 62.894 guest seconds and transport later failed.
The matching synthetic run also failed the progress gate. These are diagnostic
measurements, not qualification. Further timing diagnostics persist only fixed
phase labels, numeric errors and timestamps; their extended observation window
cannot qualify a build, and the verdict still rejects gaps over 60 seconds.

## Heap-query work at allocation boundaries

The catalog called the largest-free-block API for each appended rank row and
for tiny membership vectors. ESP-IDF implements that query through
`heap_caps_get_info`, which walks every block in each matching heap; free-size
queries use the maintained byte counter. Walking a growing PSRAM catalog for
every row adds another size-dependent cost. Rank, state, series-sort and browse
vectors now perform their admission check when their capacity must grow.
Tiny storage admissions retain the 1 MiB reserve without requesting a full heap
walk; the checked PSRAM allocator still rejects fragmentation without internal
fallback. Larger allocations retain the largest-block check. Internal storage
and transfer guards are unchanged.

The actual catalog regression fails before at 6,860 checks across fourteen
245-row ranks and their resume pass, and passes after at 168. The extracted
production storage predicate fails before and passes after for 10,020 tiny
admissions with zero largest-block queries, while testing low-reserve and
large-fragmented-allocation refusal.

Full-owned book-list parsing now retains the fields used for rank, first
hydration, read state and contextual series. It does not allocate copies of
unused descriptions or preview trees on those list replies. Descending
metadata lists retain IDs; their complete primary rows and previews remain
durable. The manifest and primary metadata use the complete response. The
projection fixture fails against the earlier unfiltered selector (17 failures)
and passes after, checking every consumed field and preservation boundaries.

Candidate 34 contains these changes; its local program is 6,519,641 bytes,
1,191 bytes inside the flash guard. Qualification remains in progress.

## Qualification state and corrected transport diagnosis

Fresh original snapshot copies intermittently failed transport before catalog
work, on both local candidates and unchanged CI 1057. A disposable diagnostic
with cached peer topology removed reached 4,000 manifest rows. That probe was
later found to be confounded by a concurrently running scratch VM with the same
saved Tailscale identity (see isolation below). It does not establish a
persistent cache defect: the pinned full-map code sweeps stale cached peers in
`ml_wg_mgr.c:1259-1269`. The proposed cache-preload change and its incomplete
startup model were withdrawn; existing peer-cache behavior is retained.

The copied signed-in X3 state boots and retains readable credentials, but its
Full refresh remained at Waiting for network without catalog work. Operational
sign-in transfer was not established. Per the overnight instruction, required
qualification returns to signed-in X4 Pro; a usable real X3 session remains
unqualified. No feature was disabled. X3 retains its separate streamed small
catalog implementation; Pro's PSRAM index algorithm is not silently used there.
The isolated synthetic library contains 10,020 books.

## Harness and privacy

Only disposable state copies are used. The canonical state, signed-in snapshot,
physical devices and runner worktree are untouched. Diagnostics admit only
fixed labels and numeric measurements. Full refresh and upgrade qualification
use the unmodified runner and unchanged thresholds.

The documented settings script emits five `bookorbit-auth-exit` marks, but the
emulator makes repeated names unique (`-2` through `-5`). The runner recognized
only the first, then rejected four intended resets. The external settings-only
wrapper accepts exactly that suffix range, retaining Back-touch validation,
reset consumption, heap/error checks and every threshold. The accompanying
report patch is not applied to the runner worktree. Its regression fails at
one of five on the original and passes five of five with the narrow fix, while
rejecting unrelated marks and unsuccessful touches. Settings tests use a fresh
synthetic card, intentionally wrong test password, and Tailscale disabled.

## Follow-up progress and index replay

Candidate 8 reached metadata but failed at 18%: internal minimum 47,548 B,
largest block 31,732 B; report
`emu/reports/20261205-042051-141000-x4pro-full-refresh`. Catalog work continued;
its 2,725 author and 1,480 series entries exposed an undersized seven-point
metadata interval. The latency replay reproduces a 102,750 ms gap with that
plan and a 37,750 ms maximum with the replacement. Progress follows processed
rows and completed writes, never a timer.

The replacement reserves 0–10% for discovery, 10–30% for metadata, 30–70% for
server lists, 70–80% for derived memberships, 80–89% for first indexes, 90–94%
for contextual series, 94–97% for affected series indexes and 97–99% for actual
journal copying. Terminal success alone reaches 100%.

Count ranks previously re-read the same section document for each field, then
repeated the whole job after contextual series. One numeric PSRAM table now
serves all count ranks; the later rebuild touches only affected series ranks.
An actual Files-seam regression rejects the repeated author reads on the old
source and passes one read per author with the change. Ranking calculations
also report completed row work, so a large series cannot hide an active scan.
The latest local program size is 6,519,153 bytes, 1,679 bytes inside the flash guard.

## Bounded external reply buffer

Candidate 12 paused on a transport failure at 8,000 manifest rows, with internal
minimum 44,968 B and largest block 31,732 B. It did not pass. Report:
`emu/reports/20261205-043824-903000-x4pro-full-refresh`.

Full refresh still wrote every raw HTTP response to a temporary SD file before
parsing it. The S3 full-owned fetch now uses a 512 KiB PSRAM response buffer only
when at least another 2 MiB remains free. Oversized responses spill the prefix
exactly once and stream the remainder to the existing SD path. Allocation failure
also keeps the existing SD path; there is no internal-heap fallback. C3 and
ordinary cached replies retain their existing route. The response reader copies
JSON strings into the document before its temporary storage is released.
Tests cover zero SD writes for an 84,301-byte reply, exact oversized spills,
failed writes, empty chunks, EOF and JSON ownership after buffer reuse.

The shared downloader previously used a global retained-client scope installed
only by downloadToFile. Its streamUrl API ignored the client in DownloadOptions,
so the first streaming diagnostic opened a new TLS connection for every request.
The selector now reads the current request's options directly, for both APIs.
The actual selector regression fails before and passes after, including session
fallback and protection against another request's global client.

## Emulator identity isolation

Two unrelated scratch VMs were still running during later diagnostics. An
in-memory comparison established that one had exactly the same saved machine
and WireGuard public keys as the signed-in snapshot copies. No identity value
or key was printed or retained. Concurrent instances compete for one remote
WireGuard peer, so those transport failures cannot qualify firmware networking.

Signed-in qualification temporarily suspends only the matching QEMU process
whose flash belongs under disposable `emu-runs`, then restores that exact
process incarnation in a finally block. A separate bounded watchdog restores it
if the wrapper is terminated. The canonical state and snapshots are neither
changed nor suspended. The other scratch VM, with a different identity, remains
running. The test uses a fresh copied state and unchanged gate thresholds.
This is an environment-isolation correction, not a transport retry policy.

## Local settings evidence and remaining qualification

Candidate 7 passed the documented synthetic settings stress using the narrow
external runner fix: internal minimum 94,764 B, largest block 61,428 B, 20 cycle
heap walks, five recognized Auth exits, completion marker present; elapsed
2,141.278 host / 727.474 guest seconds. Report:
`emu/reports/20261205-034652-713000-x4pro-settings-stress`.

Host tests pass, including 103,121 bulk assertions, 2,355 journal assertions and
the retained HTTP-client regression. Fixed literal scope tables and comparisons
avoid temporary owned containers; physical-order consolidation uses the C sort
entry point to avoid large template instantiations in the tight app slot.


Pending: complete signed-in local catalog gate; CI and artifact verification;
all three required gates repeated on the CI image. Diagnostic attempts and
native throughput estimates are not acceptance evidence.

## 0.12 port map

Use `tailnet/tailnet_build.py` and the system stack hooks for system reservations.
The request-owned HTTP selector maps to `src/network/HttpDownloader.cpp`;
0.12 server-adapter reply buffering belongs behind `LiveSync*.cpp`.
Demand graphics/dictionary storage must follow 0.12's upstream patch equivalents.
The owned catalog equivalents are `src/booksync/server/bookorbit/LiveSync*.cpp`,
`src/booksync/storage/ProjectionStore.*`, `PageJournal.*`, `SourceFile.*`, `RefreshControl.*` and
`src/booksync/system/Memory.*`; port bounded buffered parsing and committed-work
progress at those boundaries, rather than copying the retired 0.11 catalog UI.
Credential equivalents remain `lib/Serialization/ObfuscationUtils.*`,
`src/WifiCredentialStore.*` and `src/booksync/import/Credentials.cpp`; preserve
0.12's scoped-token and import ownership boundaries. No 0.12 changes made here.
