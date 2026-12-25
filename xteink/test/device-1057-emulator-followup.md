# 1057 emulator follow-up

This records source changes and local evidence. Final CI artifact qualification
must be reported alongside the downloaded firmware; native tests and memory
models alone do not qualify an image.

## Root causes and fixes

The supplied 1025 device log and CI 1057 emulator failure are different points
in the same insufficient memory budget. The original storage inventory reopened
each directory entry by its full path, making large FAT directories quadratic.
Its watchdog covered the whole inventory without completed-IO checkpoints;
allocation/iteration errors could also look like normal directory EOF. It was
slow IO under low memory, not evidence that malloc permanently deadlocked.

Inventory now uses the already-open child, reports completed IO, distinguishes
errors, and runs before Wi-Fi/Tailscale/client construction. Initial S3 admission
requires 32 KiB internal free and a 16 KiB block; the recorded 23,468/9,716 B
condition fails before IO. One blocked storage call still times out. Prepaid
cleanup retains its smaller bounded working set and atomic budget publication.

Arduino's active Wi-Fi initializer uses dynamic TX: its four static RX buffers
and 32/32 dynamic RX/TX defaults differ from the alternate SDK static defaults.
The device log measures a 26,336 B internal drop at Wi-Fi initialization.
S3 uses two static RX buffers, sixteen dynamic software RX slots and four
static TX DMA buffers. DMA storage and task
stacks stay internal. MicroLink's combined DERP/WireGuard layout reserves
33,280 B instead of 43,008 B in its tasks; direct UDP remains enabled.

The catalog-session log was client construction, before the first TLS handshake:
logged wolfSSL PSRAM live/peak were zero. TLS/body buffers, parsed JSON, journal
and index storage are external. The SDMMC mount's 4 KiB DMA bounce buffer is
reused; HalFile wrappers and CPU-owned packet/header copies now use PSRAM without
silent internal fallback. Exact live attribution cannot be recovered from
periodic heap totals.

The actual S3 system-stack measurements supplied a further correction:

| Task | Requested B | Observed used B | New reservation B |
|---|---:|---:|---:|
| ESP timer | 8,704 | 976 | 3,072 |
| TCP/IP | 4,608 | 1,680 | 3,584 |
| System events | 4,608 | 1,924 | 3,072 |
| Timer service | 3,120 | 744 | 1,536 |

These save 9,776 internal bytes. Dictionary stack, bidi and font-scan storage
become demand allocations on S3, as already on C3; dictionary task stacks still
use internal memory. The model starts from 1057's measured 23,708 B minimum,
credits changed reservations conservatively, charges foreground font work and
alignment/table overhead, and deducts the 64 B WireGuard recovery table. It
previously estimated 38,028 B. CI 1073 disproved that as a full-run prediction:
its internal minimum reached 23,488 B during metadata while the largest block
remained 31,732 B. Both that prediction and the older isolated-driver
36,396/17,008 estimate are withdrawn. ESP-IDF accumulates minima separately
for each heap region, so a scalar idle reservation model cannot predict the
lifetime minimum or fragmentation. Complete firmware measurements decide.

The numeric allocation trace distinguishes two Wi-Fi allocation paths: fixed
2,216-byte internal allocations through the coex/internal wrapper, and
2,312-byte software copies through `wifi_malloc` → default malloc. Eight of
the latter were simultaneously retained at the traced peak (18,496 B).
The framework's 4 KiB default internal preference kept these and ordinary C++
strings internal, despite abundant PSRAM. The trace also sees bounded
1,600-byte AES DMA scratch allocations; those must remain internal.

S3 boot now lowers the SDK's default internal preference to 512 B after checking
PSRAM exists. Explicit INTERNAL/DMA allocations and task stacks keep their
original domain. The Wi-Fi wrapper selects four static internal TX buffers,
as ESP-IDF requires when Wi-Fi software copies prefer PSRAM; dynamic RX keeps
sixteen slots. This removes the variable software-copy load from internal RAM
without relying on undersized receive queues. Source references in the installed
ESP-IDF are `components/heap/heap_caps.c` (default malloc/realloc preference),
`components/esp_wifi/esp32s3/esp_adapter.c` (`wifi_malloc`) and
`components/esp_wifi/Kconfig` (static-TX requirement with external Wi-Fi storage).

The compiled boot-policy regression uses a controlled 60,000 B internal fixture,
sixteen traced-size software copies, 6,400 B TX DMA and 3,200 B crypto scratch.
The prior boot path fails the 32 KiB reserve at 13,408 B; the new policy places
36,992 B externally and retains 50,400 B internal. The actual Wi-Fi initializer
regression also fails on the former dynamic-TX caller and passes with bounded
static TX. These are component seams, not full-run predictions.

A 4/4 dynamic-queue candidate was explicitly rejected after two signed-in
transport failures despite passing memory floors. Its diagnostic shows all
three TCP connections retransmitting while authenticated WireGuard reception
stops, rather than TLS OOM. CI 1075 was cancelled before qualification. The
new arrangement must independently pass the complete CI firmware gate. No
feature or direct/relay transport is disabled.

## Catalog persistence and progress

Several independent size-dependent costs remained after the first memory fix:

- JSON called HalFile once per byte. A borrowed 2 KiB PSRAM reader reduces an
  84,301 B fixture from 84,301 SD calls to 42. Full-owned responses use a bounded
  512 KiB PSRAM buffer only with another 2 MiB free; larger replies spill the
  prefix exactly once and continue on SD. Allocation failure retains the SD
  route, with no internal fallback.
- Incomplete manifest indexes and hydration IDs were rewritten in full after
  every page. They now append bounded durable records, publishing the legacy
  offline index once complete. Old and new interrupted states remain readable.
- A scoped list rewrote its growing member vector for every book. At 10,020
  rows that copies 401,641,680 B instead of 80,160 B. Completed pages reconstruct
  the vector on resume; the complete list is written once.
- Metadata previews were duplicated in section rows and page checkpoints.
  Checkpoints now retain IDs and a format flag; complete primary rows preserve
  previews and restore them on resume. Book-list parsing retains the rank,
  hydration, state and series-order fields it consumes. The complete manifest
  and primary metadata remain intact; descending metadata only needs IDs.
- First hydration uses a bounded 128 KiB PSRAM manifest window. Count indexes
  use one numeric table rather than rereading each section for every sort.
  The later rebuild touches affected series indexes only.
- Tiny allocations and already-capacious vectors repeatedly queried the largest
  PSRAM block. ESP-IDF implements that query by walking heap blocks. Admission
  now runs at vector growth, and tiny checked allocations keep the free-byte
  reserve without a full heap walk. Larger allocations retain their block check;
  the nullable allocator still fails safely on fragmentation.
- Physical journal files occupied one growing FAT directory. New segments use
  two bounded numeric levels under a separate `segments/` namespace. The head
  records the old flat prefix, preserving one/two-field legacy heads, mixed
  append, restart and consolidation. The separate namespace avoids a legacy
  numeric file becoming a new directory parent.
- Consolidation copies values in physical segment/offset order, with prefix
  tombstones first. It preserves concurrent-write detection and atomic epoch
  publication rather than reopening source segments in logical-key order.

Global rank requests ask for unused jump buckets only on the first page.
The pinned server otherwise recomputes the filtered library for every request:
`server/src/modules/koreader/koreader-catalog.service.ts:468-474` at
`c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7`.

Progress follows processed rows and completed writes: discovery 0–4%, metadata
4–18%, sources 18–72%, memberships 72–75%, first indexes 75–85%, publication 85%,
contextual series 85–94%, affected indexes 94–98%, actual journal copying to 99%.
Only terminal success reaches 100%. No timer advances a percentage.

CI 1064 exposed an obsolete hydration weight after the IO improvements: its
5,013-row first hydration took about 61 guest seconds, but the planner still
credited eight times a rank row. CI 1066 reduced that weight and passed the
memory floors (41,156 B minimum, 31,732 B largest), but still failed Full refresh:
a 62.847-second source advancement gap, then a first-index stall at 81%. Its
upgrade and settings gates passed; it is explicitly rejected as a final image.

The refined source model distinguishes persisted read-state rereads from ranks.
In half-row units, ordinary rows cost two, first hydration adds one, and state
rereads add one. Fourteen ranks plus disjoint states, hydration and scoped
memberships determine the total. Its calibrated replay fails with CI 1066's
production constants at 63.000 s and passes at 43.460 s with the new constants.
Metadata retains enough range for its existing latency regression (51.000 s).

Indexing formerly assumed every book had two series memberships, hiding real
completed work when many books were standalone. The denominator now uses actual
section rows and membership contributions, including shared-name aliases and
secondary replacements. Derivation counts those contributions using cached file
sizes; no extra full metadata read pass or library-sized allocation is added.
A 10,020-book/1,480-empty-series regression at 80 ms per metadata read fails on
the prior code at 118.400 s and passes at 11.840 s. The later series phases also
receive range previously overallocated to the much faster membership derivation.
A read-only aggregate probe of the failed disposable journal found 4,223 section
rows, 8,141 ID memberships and 8,126 name memberships: 20,490 actual first-index
units versus the old 24,263 estimate. No record content or identifiers are retained.
None of its 1,480 series needs secondary ID hydration. The old final index pass
nevertheless reread all 16,267 memberships and rewrote unchanged ranks. It now
uses explicit affected-key markers and rebuilds only changed memberships or
contexts. Derivation resets those markers and named reconciliation checkpoints
on resume so current primary memberships are reconciled again. The sparse-series
regression fails on the prior code's unchanged rewrites and passes with none;
existing contextual-series and crash/resume checks retain their ordering checks.
These timing models support the tests; only the complete CI emulator gate can
qualify the final image.

The full native CI suite also found two stale assertions for the former 15%
manifest endpoint; the actual new endpoint is 10%. Their page advancement,
blocked-IO deadline and memory/privacy checks are retained. The memory/SD reply
selector also evaluated the simulated transport-failure hook twice on its
failure branch. It now selects one attempt result before choosing the sink;
the existing no-replay assertion remains unchanged.

## Transport recovery

After persistence improved, signed-in tests exposed a separate live-path
failure: a responder rekey succeeded, traffic resumed, then receive age grew
while keys remained valid and no new handshake was pending. A fresh TCP attempt
also failed. Internal memory remained above both floors; no TLS credential or
allocation error was recorded. Longer read time alone did not repair the path.

The pinned fork lacks WireGuard's unanswered-data recovery timer, documented in
[the reference timers.c](https://git.zx2c4.com/wireguard-linux/tree/drivers/net/wireguard/timers.c).
A build-local overlay now arms a bounded per-peer timer for nonempty transport
data. Repeated sends do not postpone it. Fresh authenticated reception or a
completed handshake clears it; keepalives do not arm it. Expiry after fifteen
seconds plus bounded jitter preserves keys and starts recovery through DERP.
Verified DISCO can restore direct UDP. Recovery retries use the existing
five-second interval and attempt cap. Removal/reuse clears the slot. S3's
sixteen slots cost 64 internal bytes; C3 follows its smaller peer limit.
The normal 120/180-second key lifetimes remain unchanged.

Connected read idle time is separated from connection admission: Full refresh
allows a 30 s connected read gap, while HTTP and HTTPS connects retain their
5 s budget. Cancellation still polls within the read loops. The actual SDK
parser fixture handles a twelve-second gap on one request, cancels within
51 simulated milliseconds, and still fails at the idle deadline. Ordinary
non-refresh policy and request retry counts are unchanged.

The memory reply route also exposed a retained-client defect: streamUrl ignored
the client in DownloadOptions because a global scope was installed only by
downloadToFile. Both APIs now select the current request's client directly,
including session fallback, without a cross-request global.

## Regression evidence

| Seam | Failing before | Passing after |
|---|---|---|
| Storage admission | recorded low budget admitted | 23,468/9,716 B rejected before IO |
| Slow inventory | repeated opens / premature timeout | modeled 101 s scan; errors/cancel distinguished |
| TLS allocation | internal fallback at external exhaustion | 2,048 B external at 3,500 B internal; strict failure |
| JSON filesystem calls | 84,301 | 42; memory reply has zero SD writes |
| Scoped memberships, interrupted 245 books | 345 writes / 321,080 B | one write / 1,960 B |
| Neighboring manifest hydration | eight reads for eight books | one read |
| Metadata checkpoints | duplicate previews / oversized checkpoint | IDs checkpoint; complete previews survive resume |
| Journal FAT, 1,500 segments | fanout 1,500 / lookup model 1,125,749 | fanout 64 / model 69,555 |
| Legacy journal append | eight FAT parent-file failures | both legacy heads append/restart/consolidate |
| Consolidation | 81 source opens | four for 81 values |
| Rank allocation checks, 245 books plus resume | 6,860 (then 168 at growth only) | 26 with known-cardinality reservation |
| Tiny allocation admission | full heap walk per row | zero walks for 10,020 tiny admissions |
| List projection | 17 fixture failures | 131 checks; every consumed field retained |
| Retained HTTP client | stream selector assertion | request ownership and fallback pass |
| Connected receive gap | five-second selector fails | twelve-second gap, one request, bounded cancel |
| Valid stalled responder session | no recovery handshake | timed recovery, retry cap, RX clear, wrap pass |
| Source timing including rank IO and setup | CI 1071 policy: 64.950 s | revised phase budget: 54.800 s |
| Sparse-series index timing | 118.400 s | 11.840 s |

Host suites also cover the 10,020-book external arena cap and interruption,
2355 journal assertions, and 103117 bulk assertions. Five current native Pro
scenarios pass: connected refresh, Home percentages, cancel, failure/retry/cancel,
and checkpoint IO versus crash accounting. These are supporting evidence.

## Local emulator evidence and harness

CI 1057 failed the supplied signed-in Pro gate: minimum 23,708 B, largest block
29,684 B, stalled at 15%, no terminal success. Earlier local attempts are not
qualified. Candidate 34's signed-in run passed memory/progress until a transport
failure at 24%: minimum 44,960 B, largest block 31,732 B, maximum advance gap
27.145 guest seconds.

Candidate 34 passed synthetic Full refresh with 10,020 books, Tailscale disabled:
minimum 101,280 B, largest block 69,620 B, maximum advance gap 40.669 guest seconds,
terminal success, 3,547.316 host seconds. Exact image:
`dl/local-r11-candidate34/firmware.bin`; report
`emu/reports/20261205-070817-2000-x4pro-full-refresh`. This does not replace the
required signed-in gate. Candidate 42 reached 37% before another transport
failure (47,280/31,732 B minimum/largest); it did not contain the bounded
recovery retry path added next. Candidate 43 contains bounded recovery retries and
uses 6,519,837 program bytes, 995 B below the flash guard.

Full/upgrade acceptance functions and thresholds match the original runner.
An external copy adds only closed numeric NetworkTrace events; AST comparison
checks every other function/class unchanged. The runner worktree is untouched.
Settings stress additionally needs the reported narrow Auth-exit fix: repeated
marks become `-2` through `-5`, but the original recognized only the first.
The external settings wrapper accepts exactly that range, retaining Back-touch,
reset consumption, error/heap checks and all thresholds. Its before/after
regression rejects one-of-five and accepts five-of-five. See
`emu-loop-settings-repeat.patch` and `emu_loop_repeat_test.py`.

Disposable VMs sharing either saved public identity are temporarily isolated,
including their specific launcher/shim to prevent respawn. Comparison is in
memory; no values or hashes are retained. Finally blocks and a separate watchdog
restore exact process incarnations. This does not establish that all transport
failures were identity collisions. A speculative cached-peer-preload change was
withdrawn: the pinned full-map code already sweeps stale cached peers in
`ml_wg_mgr.c:1259-1269`. Protocol caches retain their original behavior.

Only fresh copies under `emu-runs` are changed. Canonical state, snapshots,
physical devices and private server/account values are never modified or logged.
Settings uses a synthetic wrong-password card. The copied X3 state booted with
readable credentials but did not establish a usable network session; operational
transfer remains unqualified. Per the overnight instruction, the required gate
therefore uses signed-in Pro. No X3 feature was disabled; its streamed small
catalog path remains separate from S3's PSRAM implementation.

## Credentials, interrupted boot, and 0.12

The credential defect and exact 1010-writer regressions are documented in
`credentials/README.md` on the integration branch. The warning is from saved
Wi-Fi loading. Builds 1010 and 1025 use the same codec/key derivation; the log
does not prove flashing changed the format or identify the damaged profile.
The Wi-Fi reader now accepts valid legacy password octets while account text
validation stays strict. Unreadable encoded records survive unrelated saves.
Intact saved credentials and the working Wi-Fi profile do not need re-entry.

The leftover interrupted-refresh screen is the intended idle durable-checkpoint
state. Boot/status reopening does not authorize network work. Its copy now
names the actual Start over control. See `device-1025-followup.md`.

The read-only 0.12 checkout equivalents are:

- `tailnet/tailnet_build.py`, `tailnet/shim/TailnetWifiMem.c`, `TailnetTlsMem.c`,
  `TailnetPacketMemory.*`, `Tailnet.cpp`, and the fetched WireGuard build boundary.
- `src/network/HttpDownloader.cpp` for request-owned transport and separate
  connected-read/connect budgets.
- `src/booksync/system/Memory.*`, `src/booksync/server/bookorbit/LiveSync*.cpp`,
  `src/booksync/storage/ProjectionStore.*`, `PageJournal.*`, `SourceFile.*`,
  `RefreshControl.*` for bounded IO, admission, compatibility and actual-work
  progress behind the owned adapter, rather than the retired 0.11 UI.
- `lib/Serialization/ObfuscationUtils.*`, `src/WifiCredentialStore.*`, and
  `src/booksync/import/Credentials.cpp` for credential preservation, retaining
  0.12's scoped-token/import ownership.

No 0.12 source changes are made here. Final CI run/build, immutable image SHA-256,
exact image that passes each required gate, and final heap/progress measurements
belong in the artifact report after qualification.

CI 1067 was stopped after its host suite exposed an assertion still using the
former 90% base-publication point. The current base-publication point is 85%;
the test still verifies that base lists are readable before contextual requests.
The assertion is corrected and the source rerun locally before the next build.
No 1067 image is qualified or handed back.

CI 1069 is rejected at the Pro flash-reserve check: 6,521,173 program bytes,
341 B over the 99.5% limit of 6,520,832 B. Physical slot fit alone was insufficient.
Sharing encoded-key path construction at 36 call sites preserves paths and
removes repeated string temporaries/code. The local Pro build drops from
6,521,501 to 6,517,909 program bytes (3,592 B saved), passing the same reserve
check by 2,923 B. Full host tests pass; the next CI image still needs every gate.

CI 1071 built green for all readers and its full native CI passed. Its exact Pro
image passed upgrade and settings (20 cycles/five Auth exits), but is rejected:
a 62.159 guest-second 37–38% interval exceeded the source advancement limit.
The run was stopped after observing that failure, so its retained JSON explicitly
records an aborted observation, not a completed runner result. Memory remained
48,944 B minimum /31,732 B largest. The previously assumed 1.06 s rank-page cost
was too small: 321 rank HTTP samples had 592 ms median,1,202 ms p90 and5,556 ms
maximum, with durable SD work in addition.

The revised timing replay uses1.45 s durable rank pages and a5.5 s first-page
cost: the1071 policy fails at64.950 s; the new policy passes at54.800 s. Manifest retains four points for measured startup/first-page latency;
derivation retains three points; metadata keeps fourteen points.
Source work receives18–72%, and first indexing uses the idle point before base
publication while keeping that publication at85%. The metadata latency regression
still passes at51.000 s. Two native SDK checks now expect the4% manifest endpoint.
All criteria retain the original60 guest-second limit and100% terminal requirement.

Rank and per-series vectors also reserve their known cardinality before IO.
Fourteen245-row ranks now need26 heap-admission checks instead of168; the previous
implementation fails the tightened regression. This removes repeated PSRAM
largest-block walks and allocation/copy growth during catalog saving. Series-key
vectors receive the same reservation; no records, ranks or features are omitted.

The final four-point manifest allocation also covers measured startup latency:
a14.513 s pre-HTTP interval plus2.5 s per200-row manifest page predicts47.013 s
maximum advancement at10,020books, retaining startup margin. The source replay
still passes at54.800 s with54source points. Both use completed work only.
