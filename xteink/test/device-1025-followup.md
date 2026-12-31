# Build 1025 Full refresh follow-up (0.11)

No devices were accessed. Only the supplied redacted log and synthetic host/
simulator fixtures were used. The owning branches are #308
`fix/ts-memory-011` (storage/network memory) and #312
`fix/011-credential-garble` (Wi-Fi credential compatibility and retention).

## Storage stall and memory

The log shows catalog-session construction followed by a 30-second inventory
pause. The worker returns immediately after cancellation, logs its stack space
and closes that session. This is not evidence of a permanently deadlocked
allocator. The production inventory itself never waits for memory: it enumerates
SD directories, closes each child, and reopens it by full path to obtain its
size. On FAT, repeatedly reopening entries in a large directory repeats directory
searches (quadratic work). The watchdog treated the entire inventory as one
operation, without progress checkpoints; slow but successful work timed out.
It also treated allocation/iteration failure as the end of a directory and could
publish an incomplete storage total.

Internal memory was genuinely tight: recorded free/min/largest were
23,468/4,080/9,716 bytes, with over 7 MB external RAM available. Arduino's
`WiFiGeneric.cpp` changes `WIFI_INIT_CONFIG_DEFAULT()` to **dynamic** TX with
four static RX buffers, 32 dynamic RX and 32 dynamic TX. The SDK's static 8/8
defaults therefore do not describe this active caller. Native DMA buffers must
stay internal; the log measures a 26,336-byte internal drop during Wi-Fi init,
before the later Tailscale/driver burst demand.

MicroLink's separate S3 task stacks reserve 8+14+12+8 KiB, the refresh reserves
another 14 KiB and its supervisor 6 KiB. Task stacks cannot just be placed in
PSRAM because these tasks can access flash. The existing combined DERP/WireGuard
mode avoids paying for two deepest call paths concurrently. On S3 it now uses
a 16 KiB tunnel stack (larger than either original 14/8 KiB task), the fork's
4.5 KiB UDP-only stack, and the unchanged 12 KiB coordinator: **33,280 instead
of 43,008 bytes**. C3 keeps its existing configuration. Direct UDP remains
enabled on S3; mbedTLS and the peer/context capabilities are unchanged. The
combined loop drains startup peer updates and receive work in the same pass;
its queue sizing follows the fork's combined-task policy. Radio throughput and
real stack high-water marks still need the maintainer's next device test.

The catalog session's log means client construction, **not** a TLS handshake.
There was no first catalog HTTP page; wolfSSL's logged PSRAM live/peak were zero.
The refresh TLS arena (64 KiB), body buffer (2 KiB), parsed JSON and catalog
journal data are external. The native SDMMC driver reserves its 4 KiB DMA bounce
buffer at mount and reuses it; inventory does not allocate one per file. Small
HalFile wrappers formerly used default malloc and now explicitly use PSRAM.
A precise byte-by-byte live allocation attribution cannot be recovered from the
periodic heap totals; no invented allocator measurements are claimed here.

The fix:

- Inventory and initial storage-budget scans run before the radio/tunnel/client.
  Each entry uses its already-open handle. Completed entries update the storage
  watchdog; one blocked operation still times out. Cancellation, low memory,
  allocation errors, directory errors and excessive depth fail without publishing
  a partial accounting snapshot.
- Admission checks 12 KiB free internal RAM and a 2 KiB block before inventory
  and its work units. It fails with a memory reason instead of waiting for heap.
  Initial budget scans are prepaid before networking; streamed transfer retains
  its separate existing residual guard. Journal cleanup uses that prepaid guard
  too: requiring the initial 12 KiB again at publication incorrectly paused a
  successful transfer near completion. `storage_reserve_test.py` fails against
  that initial guard and passes with cleanup at 5,552/2,292 free/largest bytes.
- S3 static RX is capped at two (3,200 bytes below Arduino's active four-buffer
  caller), and dynamic RX/TX at 16/16. Static TX is capped at four defensively
  for callers selecting static mode; that is not credited as an active-path
  saving. AMPDU RX follows the existing window cap. MicroLink uses its combined
  task layout above. CPU-owned SD wrappers and mbedTLS data use strict PSRAM,
  without silent internal fallback. DMA buffers and task stacks stay internal.

The 1057 eink-qemu gate subsequently rejected this implementation. See
`device-1057-emulator-followup.md` for measured evidence and the continuing fix.
The isolated-driver replay below is historical and does not establish sufficient
internal headroom or firmware acceptance.

Regression evidence:

- `storage_inventory_test.py` compiles the production inventory with 23,468 free
  internal bytes and slow successful directory IO. Old source fails before
  accounting completes; fixed source completes a modeled 101-second scan without
  reopening children. A 3,500-byte condition fails before IO; iteration errors
  never yield a usable partial budget.
- `storage_preflight_test.py` compiles the worker preflight with a prior UI
  estimate and a shared-cache callback. The separate prepared flag prevents a
  UI estimate from skipping inventory; publishing its result before budget
  callbacks prevents an older usage marker from overwriting it. Both cases
  fail against the first preflight implementation and pass after the fix.
- `wifi_driver_budget_test.py` compiles the production initializer, actual
  pinned MicroLink task configuration macros and actual task-creation table.
  It tests Arduino's dynamic caller separately from the alternate SDK-static
  caller. The old policy fails; the fixed active policy uses two static RX
  buffers, 16 dynamic buffers and the 33,280-byte task layout. It preserves C3
  and rejects a low-memory S3 start. The conservative model saves **12,928
  internal bytes**: 9,728 stack bytes plus 3,200 static RX bytes, ignoring any
  smaller queue/TCB/burst savings. Replaying that against recorded totals gives
  free/min **36,396/17,008 bytes** (237,852 bytes used at peak out of 254,860).
  This is a counterfactual estimate, not a device or simulator measurement.
  Fragmentation/largest-block improvement is not predicted. An earlier draft
  incorrectly credited the SDK static defaults; the test now exercises the
  actual Arduino override and does not make that assumption.
- `tls_memory_test.py` compiles the actual allocator. With 3,500 internal bytes,
  its 2,048-byte allocation leaves internal RAM unchanged. On external exhaustion
  the old source consumes internal RAM; the fixed source returns failure.
- The host suite passes. The real simulator catalog test advances the 200-row /
  108 KiB page at the recorded connected heap, and an injected blocked write still
  stops at 30 seconds with its checkpoint intact. The HTTPS residual-memory test
  advances at post-TLS 7,924/2,292 and 5,552/2,292 free/largest and explicitly pauses
  at 3,500 bytes. These are scripted host capability budgets, not hardware peaks.

The release simulator gates also exposed stale expectations after the page
journal and explicit-resume changes. Catalog assertions now use a read-only
helper compiled from the production PageJournal/Catalog implementation, including
legacy fallback and quarantine, instead of assuming physical per-book JSON files.
The helper has its own precedence/tombstone/quarantine smoke test and performs no
writes. Network-count assertions include the size-one count probe but still
require full pages; override checks read the synthetic server state rather than
requiring private request bodies in logs. Input schedules follow actual restarts,
and reading tests explicitly authorize work before opening a book.

Two actual UI entry defects were also reproduced: a new Full refresh from the
catalog never presented the admission barrier, and normal Refresh repairing a
quarantined catalog opened networking before reserving. Both now enter the
existing Full refresh screen and admission path before network work. The latter
retains crash accounting on automatic resumes and only starts a new reservation
on an explicit repair. The catalog hold regression checks the shared screen’s
intermediate percentages, monotone progress, five-second repaint throttle, list
counts, terminal 100%/Done and rendered progress-frame ink. Home’s progress
assertion accepts the phase label without dropping its counts/Back/background
completion checks. The cache-miss scenario explicitly starts work before going
Back to browse, rather than expecting a retained marker to authorize itself.

Local isolated-server scenarios pass for C3 foreground pause/explicit resume;
URLs/count probes; cancel/retry; all three quarantine network entries; restart/
sleep; checkpoint IO; repair with retained/disabled catalogs; refresh while
reading; offline last pages/file information; private-log-free override; and
Loading during a background network wait. Each uses the pinned server and a
frozen native simulator executable, without touching devices.

## Credential and boot status

See `credentials/README.md` on #312 for the Wi-Fi-specific findings and failing/
passing tests using the actual 1010 writer. The two builds have identical codecs
and key derivation: the log cannot establish that flashing damaged a credential.
No re-entry is needed for an intact saved record or the working Wi-Fi profile.
Already damaged/deleted bytes cannot be reconstructed from this log; unreadable
records are now retained across unrelated saves instead of silently discarded.

The boot message `Paused: refresh interrupted. Press Retry to continue` is
intended as an idle state. A durable request/checkpoint survives reboot, but
ordinary boot or a status-only reopen does not authorize network work. The
current controls offer Start over, so the copy now names that action rather than
an absent Retry button. The X3 CI scenario incorrectly expected a status-only
reopen to restart work; it now proves that reopen stays idle and uses an actual
Right/Confirm Start over action before requiring successful completion. The
original failure was reproduced from the CI artifact and was not retried into green.
Explicit Start over authorizes a new refresh;
the bounded early-reservation restart is a separate durable intent. See
`RefreshRunner.cpp` restoration and `refresh_admission_test.py`'s interrupted-boot
case. The idle behavior is unchanged; the copy and stale test expectation are corrected.

## Later 0.12 port

In the separate `dev-0.12-device` firmware checkout, the shared hardware fixes
map to `tailnet/shim/TailnetWifiMem.c`, `tailnet/tailnet_build.py`,
`tailnet/shim/TailnetTlsMem.c` and `lib/hal/HalStorage.cpp`. Check the actual
Arduino caller and MicroLink task table at its own pins when porting the budget.
Its TLS hook already
has a guarded internal fallback: preserve or tighten that floor explicitly.
The owned refresh equivalents are `src/booksync/system/Memory.{h,cpp}`,
`src/booksync/server/bookorbit/LiveSync{,Phases}.cpp` and
`src/booksync/storage/{ProjectionStore,SourceFile,RefreshControl}.*`.
0.12's owned projection/source storage replaces the legacy `OrbifyBulk` tree:
port admission, bounded IO/progress and error propagation at those boundaries,
without transplanting the 0.11 directory scan or bypassing the library interface.
The Wi-Fi decoder/store port is described in the credential report. No 0.12
files were modified in this change. Android is unaffected by these native
firmware storage/driver/credential paths; both S3 readers receive the fix, and
X3 keeps its existing internal-memory and radio tiers.

## Release-harness process-death assertion

The final release gate captured an unrelated Android test race: ActivityManager
killed the original companion, then KOReader's live IPC started a replacement
before the next `pidof`. The old test reported “companion survived force-stop”
for that new process. Stage 3 now records the original process set and requires
all of it to disappear; a replacement is allowed. KOReader remains alive, and
the original checkpoint/resume/no-new-manifest checks remain mandatory. The
fake-shell regression rejects the unchanged original process, accepts absence
and accepts a different replacement; the old inline assertion fails the latter.
No ADB transport or device is used by these host regressions.

The remaining Pro catalog-stamp oracle also required a private URL in HTTP
diagnostics. It failed on the completed native refresh because the privacy hook
emits the neutral `request` endpoint. The corrected oracle pairs that safe log
with the fault proxy's actual catalog-root request, still requires the busy
paint before HTTP, and checks the final stamp's rendered ink. The original
scenario fails; the corrected isolated-server scenario passes (92.8 seconds).

## Complete Pro release gate

The 60-minute CI cap interrupted Pro after 50 of its 73 scenarios. Its saved logs
contained 48 passes and two failures, both reproduced and fixed:

- The 3,000-row `bulk_bench.py` caller wrote a request but used an ordinary boot.
  Explicit-resume policy correctly left it idle for its full 580-second deadline.
  The benchmark now uses the real Home refresh boot target. The native worker
  saves all 3,000 rows in 45.8 seconds, with 534 requests, 325,017 bytes peak
  catalog allocator use, and the required internal-stack flash-write assertion.
- The partial-card scenario exposed a real reason-mapping error: the adapter's
  `SdFull` was overwritten by generic `Io`. Generic IO is now recorded only when
  no specific storage cause exists. `storage_failure_test.py` compiles the actual
  mapping, fails before the change and passes after. The complete partial-card
  native scenario passes, including offline access to the previously saved page.

Pro's job budget is now 100 minutes; Classic/X3 retain 60. Individual scenario
and memory/IO deadlines are unchanged. Results are atomically checkpointed after
every completed scenario, so later job cancellation preserves those verdicts.
A scenario was never simply rerun in place of diagnosing its failure.

The combined branch's #311 sleep fix keeps `last.bmp` as a separate last-good
display snapshot. Its offline batch oracle incorrectly counted that file as a
fifth batch cover. The shared oracle now excludes only that reserved snapshot,
while keeping the exact batch count and drawn-cover existence checks. The
original combined scenario fails (four ready covers versus five BMPs); the
corrected scenario passes in 10.0 seconds. Sleep behavior is unchanged. Other
previously unreached Pro Tailscale/menu/update, picker/library/source and
position-sync scenarios were also exercised on the combined native build.
