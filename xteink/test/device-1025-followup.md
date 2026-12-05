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
23,468/4,080/9,716 bytes, with over 7 MB external RAM available. The prebuilt S3
SDK selects **static** TX (8 buffers), as well as 8 static RX buffers. The old
wrapper left S3 buffer counts at their defaults and only had a dynamic-TX cap:
that does not constrain a static-TX pool. These DMA buffers require internal
RAM. MicroLink's separate S3 task stacks reserve 8+14+12+8 KiB; the refresh
reserves another 14 KiB and its network supervisor 6 KiB. Stacks must remain
internal because these tasks can access flash. These are material internal
consumers even though software packet/crypto data is external.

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
  its separate existing residual guard.
- S3 static RX/TX are capped at 4/4. Dynamic RX/TX, if selected, are capped at
  16/16. AMPDU RX's window follows the existing cap. C3 keeps its prior tiers.
  Software SD wrappers and mbedTLS data use strict PSRAM on S3, with no silent
  internal fallback; DMA buffers and task stacks stay internal.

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
- `wifi_driver_budget_test.py` compiles the production tier and initializer.
  Old source fails to cap static TX. Fixed source produces 4/4 static RX/TX,
  handles dynamic TX, preserves the C3 policy and rejects a low-memory start.
  At 1,600 bytes/buffer, the buffer-only model saves 12,800 internal bytes.
  Replaying that saving against the recorded totals gives free/min
  **36,268/16,880 bytes**, a counterfactual estimate, not a new device or simulator
  measurement. Fragmentation/largest-block improvement is not predicted.
- `tls_memory_test.py` compiles the actual allocator. With 3,500 internal bytes,
  its 2,048-byte allocation leaves internal RAM unchanged. On external exhaustion
  the old source consumes internal RAM; the fixed source returns failure.
- The host suite passes. The real simulator catalog test advances the 200-row /
  108 KiB page at the recorded connected heap, and an injected blocked write still
  stops at 30 seconds with its checkpoint intact. The HTTPS residual-memory test
  advances at post-TLS 7,924/2,292 and 5,552/2,292 free/largest and explicitly pauses
  at 3,500 bytes. These are scripted host capability budgets, not hardware peaks.

## Credential and boot status

See `credentials/README.md` on #312 for the Wi-Fi-specific findings and failing/
passing tests using the actual 1010 writer. The two builds have identical codecs
and key derivation: the log cannot establish that flashing damaged a credential.
No re-entry is needed for an intact saved record or the working Wi-Fi profile.
Already damaged/deleted bytes cannot be reconstructed from this log; unreadable
records are now retained across unrelated saves instead of silently discarded.

The boot message `Paused: refresh interrupted. Press Retry to continue` is
intended. A durable request/checkpoint survives reboot, but ordinary boot does
not authorize restarting network work. Explicit Retry/Full refresh resumes it;
the bounded early-reservation restart is a separate durable intent. See
`RefreshRunner.cpp` restoration and `refresh_admission_test.py`'s interrupted-boot
case. No change to that behavior is needed.

## Later 0.12 port

In the separate `dev-0.12-device` firmware checkout, the shared hardware fixes
map to `tailnet/shim/TailnetWifiMem.c`, `tailnet/tailnet_build.py`,
`tailnet/shim/TailnetTlsMem.c` and `lib/hal/HalStorage.cpp`. Its TLS hook already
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
