# Complete SD catalog on X4 (W9)

Approved scope: the user's W9 implementation brief and explicit rulings on SD storage,
Android Wi-Fi parity and continuing a Full refresh while navigating Home/catalog/reader.
X4 Pro and X4 Classic have PSRAM and ship this path. X3 retains its existing catalog;
`CROSSINK_TAILNET_ORBIFY_MIRROR` and `CROSSINK_TAILNET_ORBIFY_CACHE` remain off there.
No OTA verifier, TLS trust or BookSync position sync decisions change.

## Work and memory

The main loop schedules `RefreshRunner` on a FreeRTOS task with its flash-safe
stack (14 KiB on S3, 16 KiB on C3) in internal RAM. The main task reaps the suspended worker with the matching capability-aware API. It never draws, changes an
activity or takes input. Navigation observes a small mutex-protected snapshot. A catalog
activity's `Walk` attaches to that snapshot; exiting it cannot stop the worker. An active user-requested walk defers automatic sleep without pretending there was user input.
Manual sleep cancels and joins the worker before SD shutdown, retaining its checkpoint for wake.

A new explicit run renames its previous journal generation in constant time; old
markers are removed afterward, one file at a time with cancellation checks. Sleep
never waits for a whole-directory delete. Account edits quiesce the worker before
shared credentials change and discard the previous account's pending inventory. Three append journals on SD contain enumeration, remaining book pages and deduplicated
book details. The walker reads one bounded record and one response page at a time; it
never builds a library-sized vector. Dedup markers and cached replies use sharded SD
directories. Every catalog response streams through the existing downloader to CacheStore.
Filtered catalog JSON documents use the existing X4 PSRAM allocator; author/series
requests use 20-row pages rather than the server's 60-row default. This keeps the
transient strings and vectors small. Large cache-hashing documents use PSRAM too and every worker request checks
OrbifyHeap's internal-heap floor. Saved foreground reads bypass the network mutex and have
per-task cache modes, so the worker's Full mode cannot turn a foreground hit into a fetch.
Network requests and connection creation/destruction are serialized around the existing
client's shared temporary path and kept connection.

Enumeration reads the root, every facet page, and the first page of each linked book list.
Each book scope includes all five X4 sorts, both directions and all four read-status
choices, including the author list's default spelling; shelves keep their fixed server order.
The first page supplies totals and page size; every subsequent page is queued. All-books
supplies the distinct detail count before the data phase. Data pages queue book IDs once,
across lists and resumes, without changing the denominator. Enumeration displays 0%; the
data phase uses the fixed denominator and a persisted high-water percentage. A server-side
library mutation during a run can change how many IDs actually exist; errors are retained
and never retried indefinitely. A subsequent explicit Full refresh starts a new inventory.

Pinned source: BookOrbit `c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7`,
`server/src/modules/koreader/koreader-catalog.service.ts:461` (book paging), `:490`
(total/size response), `:968` and `:1005` (author/series totals and pages), `:1050`
(facet page envelope), `:730` (details). CrossInk
`87e2e1984481e8a3d996f12b34b50a383f9013b8`,
`src/network/BookOrbitCatalogClient.cpp:522` (facet browser request) and `:463`
(book browser request). These are source lines before applying BookSync's overlay.

## Storage and final state

The schema is the source of choices and defaults: `storage_limit_mb` defaults to 250 MB
and includes 100/250/500 MB, 1/2.5/5/10 GB and No limit. PlatformIO generates the C++
choice table from `shared/settings/schema.json`; byte arithmetic is 64-bit. Settings ›
BookOrbit has Storage limit, Wi-Fi and Off after idle rows beside the catalog settings.
Books themselves do not count. Cached JSON, SD metadata/journals and Home/sleep cover files count toward the
budget; a 16 MiB card safety reserve applies even with No limit.

The old 150-request, 20-facet-row, 30-detail, 200-cache-entry and 2 MB eviction limits no
longer constrain a Full refresh. Per-reply CRC sidecars live on SD; the previous small
index migrates once. Successful cached reads neither evict nor revalidate saved pages.
Storage exhaustion keeps all successfully stored replies, persists a terminal result and
removes the request marker. It cannot restart at sleep, wake or the next main-loop tick.
The final message is `Stopped at storage limit: N of M saved — raise it in Settings`;
SD exhaustion instead names the SD card. A stop during the 0% enumeration phase
labels the inventory incomplete: the final discovered count is a lower bound, not
a claim that every list has already been counted. Settings retains that result, and the refresh
screen wraps it. An explicit Full refresh after changing storage starts a new inventory.

The incremental path follows main: an already-connected sleep sync fetches the
recently_updated head. SD reverse references locate only affected saved pages; changed
metadata is merged locally and only details whose updatedAt changed are fetched. It never schedules
a Full refresh or fetches every saved list merely because a cache is old.

## Wi-Fi and verification

The policy follows Android `logic/wifi_plan.lua`, `ko/wifi.lua` and `ko/net.lua` on main.
All three modes permit requested open/wake/sleep, reading and genuine miss flows. A saved
page never connects. `always_on` restores a previously-off radio after its flow;
`off_reading` also turns it off while reading and restores its pre-book state on closing;
`jit` also turns it off after the chosen 1/2/5/10 idle minutes (default 2). Holds defer off
until every owner releases, with Android's three-second grace. Off work runs on a worker,
so the Wi-Fi driver's delays cannot block main-loop input. The hidden sleep sync
releases its last hold and turns the radio off before local cover decoding and SD shutdown. BookSync position sync moments and decisions
are unchanged. Lua and C++ read `shared/fixtures/wifi/policy.json` for connection decisions.

Host tests cover paging beyond the former cap, detail deduplication, fixed progress,
checkpoint restore, 64-bit budgets, unlimited storage and the card reserve. Simulator tests
exercise the real server, a refresh started on Home, offline last-page reads, and a forced
SD-full terminal result. `run.py --proxy-port 0` gives parallel workers separate proxy
listeners. A simulator's scripted free-space report changes no real disk.

Logs report pages saved, saved work/total, SD bytes, elapsed time and actual HTTP requests
per second. The final estimate for 10,300 books scales the measured run by its all-books
count. This includes the measured library's facet/list overhead; a different distribution
of authors, series and collections changes the estimate. Simulator throughput measures
local HTTP and host storage; device TLS, SD and Tailscale performance still need the user's
test build check before release.

## Tailscale startup handoff (build 967 repair)

Maintainer-requested repair on the 0.11 line: MicroLink startup has priority over
catalog work on X4 Pro and X4 Classic. The tailnet worker requests cancellation,
then polls without blocking its event loop until the catalog's request buffers,
TLS session and journal frames unwind and the main loop reaps its internal stack.
The same admission lock prevents a replacement catalog task from starting during
this handoff. Keep startup priority through sign-in until connected (release it
on disable or failure). No UI thread waits for this drain.

A CGNAT server address (100.64.0.0/10) without a connected tailnet pauses before
allocating HTTP state. A transport failure without an HTTP response also pauses
when Tailscale is enabled but disconnected, without retrying inside the retained
request. The saved SD generation and cursor remain resumable; connection clears
the wait. Signed-out wording is “Paused: sign in to Tailscale to reach your server”;
a previously joined reader says “Paused: waiting for Tailscale to reach your server”.
X3 shares the handoff but retains its parked-display constraints; Android uses its
companion worker and is unaffected.

The build-967 `connect … .0:443` diagnostic formats the actual socket target in
host byte order; it does not mask off host bits. A `.0` suffix alone does not
establish a network address without its prefix. No captured DNS reply or subnet
mask establishes its origin in that log, so do not rewrite or reject such addresses
based on the suffix. Route preflight now requires Arduino's exact lookup success
value (`1`), rather than accepting its negative DNS error codes as success.
Source: CrossInk `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`,
`platformio.ini:17` pins PioArduino 55.03.311; its Arduino 3.3.11
`libraries/Network/src/NetworkManager.cpp:47` initializes the output address and
`:138` returns the lookup error. The pinned FreeInk SDK submodule
`f7fa9b6871192ea27d8aa37a03beaa749462c3ab`,
`libs/network/SecureNet/src/SecureClient.cpp:304` already requires the same exact
success value in `hostResolves`.

Simulator acceptance uses both X4 profile allocation budgets. A retained catalog
transport holds 12 KiB internal memory plus the existing PSRAM TLS peak; a scripted
sign-in needs 12 KiB of temporary internal startup memory. It must reclaim the
catalog before starting, then resume without replaying its saved manifest. Separate
cases cover a known missing route and a real dropped HTTP connection. This is
host allocation evidence, not a measurement of MicroLink's device heap usage.

## Connected tailnet reserve (build 967, round 2)

The new device log shows a different failure after sign-in: successful TLS 1.3
handshakes followed by an 8 KiB transfer-reserve rejection. Before bulk HTTP the
stable samples reach 16,936 B internal free / 7,156 B largest, with about 7.56 MB
PSRAM free. Typical reserve checks have 5,160–8,040 B free / 3,572–4,596 B largest.
The full log also has 17,060 → 4,596 B (12,464 B consumed) and 2,292 B largest.
The historic minimum of 368 B spans earlier activity too; these aggregate
logs cannot identify a separate byte count for every allocator or prove a new
device minimum without a subsequent device run.

The wolfSSL hook is working (31,972 B PSRAM peak). It does not own socket RX,
lwIP software pbuf/TCP allocations, or the tunnel's queue/crypto copies:

- Pinned MicroLink `ca6ea5c02dfabe47404b95fa1a7a5abe3bb334d4`,
  `components/microlink/src/ml_net_io.c:169` copies received UDP data with malloc;
  `src/ml_wg_mgr.c:2181` then allocates another owned PBUF_RAM before releasing
  that copy; `src/ml_derp.c:1004` copies received relay payloads. The paths are
  below `components/microlink/`. WireGuard's
  `components/wireguard_lwip/src/wireguardif.c:384` allocates its transport pbuf
  through lwIP as well. These buffers can overlap the TCP receive window.
- The Arduino 3.3.11 `Network/src/NetworkClient.cpp` used by the pinned platform
  `libraries/Network/src/NetworkClient.cpp:67` allocates the CPU RX buffer with
  malloc in `fillBuffer`; `:93` defaults its size to 1,436 B.
- The pinned platform's ESP32-S3 lwIP config has MSS 1,436 / receive window
  5,760. Its `lwip/port/include/lwipopts.h:1708` already supports the PSRAM-first
  software allocation domain when configured. Inspection of its actual
  `liblwip.a(mem.c.obj)` confirms the installed binary instead calls malloc and
  calloc; mem_free calls free and mem_trim is a no-op.

On S3, BookSync wraps mem_malloc/mem_calloc with strict PSRAM allocation and
builds local copies of the three MicroLink sources with their CPU malloc calls
redirected to the same policy. A build-local NetworkClient copy moves only the
RX buffer allocation; the shared installed framework is never edited. The SDK
request/response header vector tables and the retained catalog client control
object also use PSRAM (the object has a matching placement destructor/caps free),
and transient request/status/header/chunk-line text use the same allocator.
Public string values, request bytes, framing and API remain unchanged. Every SDK consumer uses the same table type; the
linked allocation policy chooses S3 PSRAM versus C3 internal storage, avoiding
inconsistent inline class definitions in library/simulator builds. Free and
pointer ABI stay unchanged. Exhausted PSRAM returns failure without borrowing
internal RAM. Wi-Fi DMA allocations, stacks, and nonrelocated HTTP/control nodes
remain internal. X3 keeps its original allocation domain. No server lookup,
resolver, connect expression, TLS verification, or transfer floor changes.
Build setup also repairs copied PlatformIO relative-SDK dependency cache roots
to this checkout before patching; an old checkout must not silently supply the
unpatched headers. The patch tests cover that repair and its idempotence.
Three diagnostic probes report before TCP / after TCP / after TLS internal free,
largest block and cumulative successful software PSRAM allocation bytes. That
counter is requested bytes, not live retained memory.

The previous 21 KiB / 10 KiB simulator input came from #304's build-942 range
(18–23 KiB free / 7–10 KiB largest), documented in XTEINK-BUILD-NOTES. It did not
charge the post-handshake software network envelope. Both S3 tailnet contexts
use the new measured low starting pair, 16,936 / 7,156 B. Classic uses the
Pro observation conservatively; no new Classic device measurement is claimed.
The connected fixture charges three or four 1,536 B software pbuf slots, two
1,344 B tunnel copies, the native 1,436 B RX buffer, and a retained internal
HTTP/control allowance. The total envelope is 8,896 B for the 8,040 B trough,
or 12,464 B for the worst observed delta (conservatively applied to 16,936 B,
which produces a 4,472 B baseline trough). This is an allocation model fitted to
the aggregate log, not an exact per-category device heap trace.

The fixture calls the actual hardware allocation policy. Its largest-block caps
are 4,596 / 2,292 B even after relocation; an additional 4,096 B internal burst is
held through each real host HTTP transfer. In the standalone worst-case policy
test, 10,268 B of software storage uses PSRAM, leaving 14,740 B after handshake
and 10,644 B with the extra burst: 2,452 B above the unchanged 8,192 B floor.
A further 1 KiB allocate/free probe verifies that the counter remembers the
9,620 B transient minimum rather than just the later free snapshot.
Full firmware scenarios also charge their real HTTP/auth allocations and record
the minimum after every internal allocation during the network phase; they must
stay above that floor through completion. Host minima are regression evidence,
not a claim of physical device acceptance or an exact device minimum.

Round-2 final connected scenarios complete on both profiles. Recorded minima are
10,436 / 8,236 B on Pro (typical/worst) and 10,452 / 8,420 B on Classic, with
the extra 4 KiB still held. The worst-case clearance above the floor is only
44 B / 228 B respectively; these results retain approximately 8 KiB internal
headroom, but do not establish additional physical-device margin. The same
connected scenario on main's unchanged refresh worker enters Waiting for memory
on both profiles (reserve checks below 3 KiB), rather than completing.

## CI regressions and stack reserve (round 3)

Run 46340168970 exposed a calibration-context regression: round 2 applied the
connected-tailnet sample to every Wi-Fi-only Home, sleep-sync and reader run.
It was not evidence of PSRAM allocation failure. The artifacts show:

- Ordinary Home refresh read the catalog root, then `roomToFetch` rejected the
  snapshot below its unchanged 20 KiB new-session gate. The missing snapshot
  removes the catalog tile and causes the downstream offline/partial/cache
  scenarios to fail before their own refresh/navigation step. Classic's sync-tile
  refresh has the same cause.
- Copy sleep sync reached the match request with 11,878 B; its unchanged
  12,000 B sync guard returned error 8. Both profiles therefore skipped the
  replacement, producing no older-copy message.
- Pro's first page turn retained additional reader state while the refresh was
  at 74%. The adjacent 8,000 B scratch diagnostic alone does not attribute the
  modeled allocation delta (the host Memory helper uses untracked malloc). The transfer guard observed 6,318 B,
  cancelled, and the worker could not restart at 8,765 B free. The remaining
  retries were memory waits, not a failed tailnet or HTTP response.

Wi-Fi-only runs retain #304's 21,504 / 10,240 B input. The round-1 Pro log
before Tailscale was started had 86,704 B free / 45,044 B largest before bulk
HTTP, so retaining that smaller existing default is conservative for this
Wi-Fi-only fixture; it is not a new Classic measurement. Tailnet-connected and
sign-in-admission fixtures retain build 967's 16,936 / 7,156 B pair. Explicit
scripted heap/failure schedules still override the context and receive no stack
credit: they specify the exact free heap for their failure condition. Allocation tests
cover both contexts. The delayed heap-wait scenario now holds the connected
software load as well, rather than obtaining its low budget accidentally.
No scenario assertion or Home/copy/transfer guard was relaxed.

Build 967 also reports a minimum catalog-stack high-water mark of 8,200 B unused
from its 16,384 B internal stack. S3 now reserves 14,336 B, saving 2,048 B while
retaining 6,152 B against that observed stack peak; C3 keeps 16,384 B. The new
external body/text buffers reduce stack demand too, but are not assigned extra
credit. This remains a measured-path bound, not proof of the worst stack use
on every future server response. The existing high-water diagnostics remain.
Host threads do not model their FreeRTOS stack, so the heap model credits exactly
the difference between the measured and actual firmware stack constants while
the worker runs, removing it before another worker can start. It does not alter
the measured input or largest-block cap. The connected scenario's per-allocation
minimum requirement increases from 8,192 B to 9,728 B with the same extra 4 KiB
burst. Round-2 minima above predate this stack reduction.

With the 14 KiB stack, round-3 connected runs on both profiles record
12,500 B typical / 10,468 B worst internal minima. The connected delayed
heap-wait/resume run also records 10,468 B on each profile. The worst margin
is 2,276 B above the unchanged 8,192 B transfer floor, with the same extra
4 KiB burst held. These are host allocation results, not new device minima.

Local validation: all 13 Pro / two Classic failures from CI run 46340168970
plus nine tailnet/heap scenarios per profile pass (22/22 Pro, 11/11 Classic).
Touched allocation/budget tests, both simulator builds and the x4-pro firmware
build pass. No scenario assertions or deadlines were relaxed, and no device
was touched.
