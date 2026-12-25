# Build 1010: Full refresh performance repair

Approved scope: repair the existing 0.11 firmware refresh, retain saved pages,
keep UI controls responsive, and never restart Tailscale for memory recovery.
Android retains its companion worker. S3 uses the PSRAM-backed page journal;
C3 retains its early reservation, bounded streaming pages and static busy frame.

## Causes

The manifest observer always published 1%, while `booksSaved` counted only rich
hydration. The UI's five-second visible-change gate consequently had nothing new
to paint. At the end, the engine probed one rich-marker file per manifest book.
The numeric device timings show the last page at 598.841 seconds and the final
manifest message at 742.826 seconds. This loop explains the unreported 144-second
interval; it was neither a network wait nor a lost wakeup.

List hydration wrote a book and marker per row, rewrote growing membership
indexes, and ran shared-cache/FAT usage scans for each physical write. JSON was
also read one byte at a time. Page downloads therefore finished quickly while
storage remained busy for tens of seconds. The SDK's refresh-specific patch
had disabled its normal stale kept-connection retry. Separately, the per-chunk
cancellation predicate treated a transient internal heap dip as admission failure,
even though the body and TLS storage had already been reserved.

## Repair and durability

`BulkCatalog` publishes durable manifest rows, actual totals and named phases:
manifest download, manifest index, lists, local index and finishing. The progress
key includes those visible values; automatic partial paints still require a
visible change and are spaced at least five seconds apart. A phase-local EWMA
uses completed work since the last sample. An idle heartbeat cannot inflate it;
phase/total changes reset it and upward estimate changes are bounded.

`PageJournal` maps logical records to immutable page segments in PSRAM. A page's
rows, indexes and resume cursor enter one segment, followed by an atomic head
publication using the existing temp/sync/rename storage primitive. No cursor
advances before its data is durable. Other threads see the committed table only.
A failed head publication leaves the old head readable; an orphan segment is
replaced on replay. Old individual files remain readable as a migration fallback.
Prefix tombstones hide retired generations without scanning each old file.

Rich hydration uses one durable ID index instead of per-book marker probes.
Derived memberships accumulate in PSRAM and publish once per facet. Missing-ID
hydration and reused series contexts also commit in bounded 100-row batches. Physical
budget scans run once at the start and at most once per thirty seconds; tracked
byte deltas still enforce storage limits before each write. Indexed logical-value
reads use short-lived PSRAM scratch and reuse an open SD file within a page.
The handle is released before networking; JSON copies strings before scratch
is freed. Final collection copies live records to an alternate
segment epoch, then atomically switches its head before retiring old segments.
It reports progress and numeric elapsed time. Cancellation or failed publication
leaves the preceding head valid; concurrent changes defer collection safely.
Published logical generations remain available until their replacement commits.

The SDK reopens a reused connection once only when no response byte arrived.
Fresh-connection failures and partial responses are never replayed. A live body
read encountering insufficient internal headroom stops draining TCP (back-pressure)
without discarding the reserved transfer. It logs the reason once, polls with
cooperative cancellation and resumes the same body. A persistent shortage stops
after thirty seconds with memory wording. Read deadlines exclude this bounded
pause. No path tears down Tailscale.

Retained SDK request-header values also use the existing packet allocator.
The public string API and wire order stay unchanged. The caller reserves exactly
the required header count and releases its temporary table after the synchronous
download, before SD parsing. Connected allocation scenarios retain their 9,728-byte
minimum guard plus an extra 4 KiB burst; the measured host minimum is 9,812 bytes.

Start over retains a valid same-owner stage. A regression interrupts at durable
row 7,600 and asserts that the next manifest cursor is 7,600, not zero.

## Evidence and limits

`catalog_10k_benchmark.cpp` drives the production engine with 10,020 books and the
full 29-list inventory. The deterministic SD model charges 20 ms per durable
publication, 2 ms per file open, 512 KiB/s transfer throughput and 300 ms per old
usage scan, consistent with the observed minute-scale page stalls. Network
fixtures are immediate. The same driver builds against the pre-repair core.

| Measurement | Before | After |
| --- | ---: | ---: |
| Modelled SD seconds | 18,158.994 | 225.466 |
| Physical publications | 31,967 | 3,444 |
| Budget scans | 31,967 | 8 |
| Bytes written | 819,902,587 | 38,146,925 |
| Peak tracked JSON/index/journal bytes | 801,056 | 4,099,869 |

The 600-second regression budget fails against the old core and passes against
the repair. The repaired engine additionally checks offline page retrieval after
collection and reopen, monotone progress, live manifest samples and a 6 MiB
tracked allocator ceiling. CPU wall time is reported separately from SD modelling.

The actual x4-pro simulator uses the patched SDK, real catalog adapter and real
SD files, with a 20 ms delay at every durable publication. Its final measured
result is **183.050 seconds** for 10,020 books and 1,581 requests. Fault scenarios assert exactly one
stale-socket recovery, no fresh/partial replay, and a live-body dip to 4,044 free /
2,292 largest bytes at byte 62,012 followed by recovery on the same transfer.
Journal tests cover page atomicity, failed head publication, reopen, foreign-reader
visibility, tombstone ordering and failed collection. Existing authentication,
privacy, storage deadline, early reservation and UI suites remain required.

These are host measurements, not X4 Pro SD or tailnet performance acceptance.
The server caps sorted book pages at 100; fourteen full-library orderings alone
require about 1,414 requests. At 0.6 seconds each, networking alone can exceed ten
minutes. This repair removes the firmware's per-row storage stalls; it cannot
promise a physical ten-minute completion for every server and connection.


Local checks: 101,862 catalog assertions; 734 journal/rate assertions; old-core
progress and 600-second budget regressions both fail before the repair. All host
suites pass, including allocator patch idempotence/drift and private-log guards.
The SDK fault runs pass stale, fresh, partial-response and transient-dip cases.
Pro and Classic plus the no-PSRAM default firmware build locally. C3 reservation
scenarios retain the 2,292/7,156-byte largest-block cases, one-restart breaker and
immediate preparation cancellation. The 401 sign-in/no-retry regression remains
intact. No device, tag, release or merge is involved in this validation.
