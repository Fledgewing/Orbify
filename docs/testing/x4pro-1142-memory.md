# X4 Pro build 1142: Full-refresh memory and silent USB diagnostics

## Evidence and limits

The redacted device log shows a successful normal refresh, then an explicit
Home Full-refresh request. Its pre-reboot reserve succeeded (65,536-byte PSRAM
TLS pool, 2,048-byte body buffer, 14,336-byte internal task stack). The next
software reset was requested, not an observed panic. Only ROM boot output is
available afterward. No failing heap measurement, allocation size, phase, or
exact screen text was captured. A specific device OOM instruction cannot be
identified from this trace. The reported second attempt has no firmware trace.

The supplied build-1142 QEMU result completed in 805.7 guest seconds with
56,084 bytes minimum internal free memory and a 31,732-byte largest block.
This rules out a deterministic failure on that emulator route/state, not
hardware-dependent pressure or a different TLS allocation sequence.

## Findings and changes

* **Two late-refresh RAM windows left little PSRAM headroom.** The local
  real-catalog control completed, but its PSRAM minimum-free metadata reached
  1,261,708 bytes, only 213,132 bytes (about 208 KiB) above the 1 MiB floor.
  Reusing the consolidation page alone still completed with a minimum of
  1,260,608 bytes. This rules out treating consolidation as the only peak.
  Full refresh also retained an optional 512 KiB HTTP response window while
  constructing JSON beside the growing catalog index. It now uses at most
  128 KiB, retaining the **same 2.5 MiB admission threshold** so heaps below the original
  threshold still allocate no optional window. Replies
  larger than the window use the existing exact-prefix SD spill path. This
  returns 384 KiB to JSON/index growth whenever that optional window is used.

  Separately, `core/PageJournal.cpp::commit` clears the append page's length
  but retains its 512 KiB capacity. `consolidate` formerly allocated a second
  512 KiB output page and charged admission for it. It now takes the idle page
  under its lock and charges only genuinely new allocations. Both vectors
  retain the PSRAM allocator; a later/concurrent writer gets its own correctly
  charged page and the existing revision check protects publication. The
  borrowed page is released on exit, including failure/cancellation. A
  12,000-record regression permits only pointer-index/read-ahead growth and
  rejects the former second page, retaining interruption, tombstone, reopen
  and concurrent-write coverage. Segment sizes and memory floors do not change.

  These avoidable overlaps are the strongest software memory-pressure
  mechanisms found for a device-only pause despite an emulator pass. The
  missing physical trace prevents attributing its exact failing allocation.

* **Logging is enabled on the refresh boot.** The notice being suppressed is
  the screen popup, not serial output (patch 0042, `restartWithSilentToken`).
  Setup always initializes serial; there is no refresh-specific log-level
  change. At upstream CrossInk pin `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`,
  `src/main.cpp:1745-1762` initializes RX/TX buffers and serial with a 1 ms TX
  timeout. BookSync's `Logging.cpp` used the Arduino HWCDC queue on S3, whereas
  ROM boot output bypasses it. Queue/interrupt/host-session recovery after the
  warm reset is the leading explanation for lost app output, not proof of
  which USB state failed. The S3 build now selects the SDK ROM
  transport globally. This also enables the existing periodic `[MEM]` guard
  when Arduino Serial reports disconnected, in addition to routing errors,
  reserve and TLS messages through the ROM console.
  Redaction and RTC retention still run; no new heap buffer is introduced.
  Actual host USB reconnection still needs device confirmation.

* **The reserved TLS pool was also an unintended S3 allocation ceiling.**
  Patch 0100's `TlsArena.cpp::take/resize` treated every externally supplied
  pool as strict, including the 64 KiB S3 pool. An allocation that did not fit
  returned null and set transport failure 9 (Memory), even with available
  PSRAM. Normal refresh does not bind its TLS allocations to the Full-refresh
  task's pool. This is another concrete Full-only failure mechanism and a candidate
  for the reported OOM, not a measured attribution. Patch 0129 permits S3
  overflow through the previous allocator, installed by
  `HeapFloor.cpp::installTlsPsram` before `initBootHooks`; it remains strictly
  PSRAM-backed. C3 keeps its strict internal arena. Failed spills return null;
  arena-pointer realloc preserves bytes and normal deferred release still
  waits for live arena allocations. Spill sizes are logged.

* **Retry could immediately redisplay a terminal admission failure.**
  `RefreshRunner.cpp::resumeRequested` cleared runner flags, but left admission
  `bad/want/shown` latched. `RefreshAdmission.cpp::begin` returned immediately
  when `want` was already set. Explicit Retry now resets failed admission,
  preserving the durable spent-reboot marker and any successful early reserve.
  It can try allocation again without receiving another automatic reboot.

* **Start over during worker teardown could wait forever in Preparing.**
  `newRequest` deliberately cannot reserve while `workerLive` is true. The old
  `begin` never revisited that skipped reservation after reaping. It now reserves
  after the old worker is reaped and requires a new presentation barrier.
  These two reproducible lifecycle bugs explain possible pause/stall paths on
  a second attempt; the device trace cannot distinguish which was encountered.

## Root cause: the second Full refresh (saved catalog)

Every emulator gate started from a snapshot with no saved catalog, so it only
ever ran a *first* Full refresh. The user's X4 Pro already had a published
catalog (a normal refresh had just succeeded). Reproducing that, a Full
refresh over a saved 10,020-book catalog stops at about row 9,600 with:

    [ERR] [MEM] Refresh memory stop: catalog scratch allocation/floor internal=67920 largest=31732 psram=2196680 psramLargest=1933300

which the runner shows as `Paused: not enough working memory. Start over to
retry` (`RefreshRunner.cpp` `MEMORY_PAUSE`). A retry repeats it, matching the
second attempt that "just paused".

Why: `core/PageJournal` keeps one in-memory index entry for every committed
key (about 100-140 bytes of PSRAM each on the device). `Catalog::refresh`
(`core/BulkCatalog.cpp`) writes the new generation (a/b flip) while the
published generation stays live until publication erases it, so both
generations' indexes are resident at once. A saved real-size catalog's
generation is not 10k keys but about 36k: books 10,020, members 7,196,
series-ranks 5,920, sections 4,223, section-pos 4,223, pages 1,785, named
1,481, rich.pages 102, plus about 150 manifest and rank keys (counted from a
journal dump of the emulator's saved catalog). The manifest `room()` check
(`orbify/BulkCatalog.cpp`, 1 MiB PSRAM floor plus index scratch) then fails
part-way through the second refresh.

Fix: Full refresh sets `Catalog::shelvePrevious`, which calls
`PageJournal::shelve()` on the previous generation's `books/`, `members/`,
`named/`, `sections/`, `section-pos/`, `section-ranks/`, `series-ranks/`,
`pages/` and `rich.pages/`. Shelved paths read as absent and their index
entries are freed. The manifest, `entries/` and `secondary/` stay resident
because refresh reads them; `book()` already falls back to the manifest row
when a record is absent. Trade-off: series reuse (`named/` + `members/`) now
misses, so those series are fetched again, as on a first refresh. A stopped
refresh calls `unshelve()`, which replays only the shelved prefixes, so the
published catalog is intact; `consolidate()` unshelves first; after
publication the shelf is erased with the old generation. No floor is lowered.
Covered by `page_journal` tests and a `bulk_refresh_test` block (publish drops
the shelf; a stopped refresh restores the published catalog).

Host benchmark (`catalog_10k_benchmark 10020 second`, now in
`run-host-tests.sh`): second-refresh peak 5,252,758 bytes before, 3,726,523
after (first refresh 3,119,549); the test fails if a second refresh needs
1 MiB more than the first.

## Why the emulator missed it, and the gap closed

Every emulator gate started from a snapshot with no saved catalog, so it only
ran a first Full refresh, and the gate checked only internal RAM, never the
PSRAM low-water mark. Closed in `tools/emu-loop` (PR #327): a PSRAM floor
check (`--min-psram`, default 1536 KiB on x4pro) and a `full-refresh-repeat`
scenario that runs Full refresh twice on the real-size catalog; the console
audit keeps the named memory-stop line. On 1142 it now fails: pass 1 fails the
1536 KiB floor (psramMin 1,260,732), and a second refresh over its saved catalog ends
`Insufficient memory` with the stop line above.

Emulator, fixed build (X4 Pro, real-size catalog, `--min-psram 1`):
pass 1 psramMin 1,260,832, internalMin 56,100; pass 2 psramMin 1,240,108,
internalMin 55,316, internalLargest 31,732; both Done. Pass 1 is unchanged by
this fix and sits about 208 KiB above the firmware's 1 MiB floor, below the
gate's 1536 KiB default: the first-refresh margin remains open.

## Memory accounting and screen text

`TailnetPacketMemory.c::requestedBytes` only increments successful allocation
sizes; freeing does not decrement it. “software PSRAM requested” at 1.3 MB is
cumulative allocation traffic, not 1.3 MB retained or evidence of a leak.
Periodic free/minimum PSRAM measures the live heap. TLS PSRAM live/peak counts
heap-backed allocations; arena-owned blocks appear in TLS reserve live/peak.

The “TLS floor” line belongs to the normal BookOrbit sync client's new-session
admission (12 KiB free and a 4 KiB block on S3), not the bulk catalog's TLS pool.
Full refresh reserves its task/TLS/body buffers before networking. Its initial
storage inventory requires 32/16 KiB internal free/largest; prepaid transfers
require 4/2 KiB. Reads tolerate a transient dip for at most 30 seconds. Catalog
scratch also retains a 1 MiB PSRAM floor and checks nullable allocations.
None of these floors is lowered by this repair.

There are two relevant memory messages:

* `Not enough working memory to refresh. Start over to retry` is the English
  `STR_ORBIFY_REFRESH_MEMORY`, selected for transport `Failure::Memory` (9),
  including the strict TLS-pool refusal. It is an explicit-retry terminal state.
* `Paused: not enough working memory. Start over to retry` is the runner's
  `MEMORY_PAUSE`, selected for failed reserves/task creation, timed-out memory
  admission, or a bulk allocator/floor failure. The request/checkpoint survives.

The log is insufficient to choose between those messages. The separate catalog
message, `Not enough memory to connect. Close the catalog and try again.`, is a
foreground catalog connection guard, not Full refresh's worker result.

A software reset does not carry a book's heap objects across boots. The minimal
network route skips reader resource restoration; do not infer a retained book
or sleep-screen allocation from the prior Home view. Real USB CDC buffers,
radio RX/DMA allocations, display buffers, Tailscale routing and scheduling can
still differ from emulator behavior. PSRAM free space cannot satisfy an internal
DMA/stack allocation. Device measurements are required to rank those remaining
possibilities. New first-failure diagnostics report the named floor/allocation,
internal free/largest and PSRAM free/largest; failed initial reservation reports
which of TLS/stack/body was missing.

## Device confirmation requested

The maintainer, not an agent, should capture one uninterrupted USB log from
before the Home Full-refresh hold, through the software reset, terminal result,
Back to Home, and a second Full-refresh/Retry attempt. Use a logger that reopens
if USB re-enumerates. Include the exact screen wording and the selected action
(Retry versus Start over); do not collect credentials or server addresses.

Keep these redacted lines with timestamps:

* `[BOOT]`, the ROM reset reason, `[MEM] Boot` and periodic `[MEM]` lines;
* `Refresh reserve ready` / `Refresh reserve failed`, pending-flag consumption,
  clean-heap restart and explicit-resume lines;
* `TLS reserve`, `Refresh TLS reserve spill`, TLS live/peak and catalog task
  stack remaining;
* `Catalog phase`, progress, `Heap before/after bulk HTTP`, read pause/resume;
* `[ERR] [MEM] Refresh memory stop` (named reason and both heap domains),
  `Refresh stopped: reason=`, and the terminal result.

A spill followed by completion supports the pool-ceiling hypothesis. A named
floor or failed PSRAM allocation instead identifies the remaining constraint.
Continued missing application output after the ROM banner means the physical
USB path needs further investigation; an emulator pass cannot verify it.
