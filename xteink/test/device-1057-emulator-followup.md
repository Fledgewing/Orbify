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

## Cached topology and qualification state

Later fresh original snapshot copies failed transport before catalog work, on
both candidate 7 and unchanged CI 1057. A disposable diagnostic copy with only
the persistent peer topology removed authenticated and reached 4,000 of the
real 10,020 manifest rows. Saved authentication was preserved.

MicroLink imports cached peers before a full map. Persisted records omit the
node identity (`ml_peer_nvs.c:287-300`); `add_peer` detects rotated node keys by
node identity (`ml_wg_mgr.c:905-914`). The stale key therefore survives alongside
the current key at the same address, and address lookup can select the stale
entry. The S3 build-local source edit skips this preload on its existing
full-map startup. It does not erase NVS or change authentication. C3 retains
its cached-start path. An executable startup-body regression reproduces the
duplicate before the edit and verifies a single current peer afterward.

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

## Local settings evidence and remaining qualification

Candidate 7 passed the documented synthetic settings stress using the narrow
external runner fix: internal minimum 94,764 B, largest block 61,428 B, 20 cycle
heap walks, five recognized Auth exits, completion marker present; elapsed
2,141.278 host / 727.474 guest seconds. Report:
`emu/reports/20261205-034652-713000-x4pro-settings-stress`.

Host tests pass, including 102,535 bulk assertions, 833 journal assertions and
the actual startup-body regression. Fixed literal scope tables and comparisons
avoid temporary owned containers; physical-order consolidation uses the C sort
entry point to avoid large template instantiations in the tight app slot.
The local link shrank from 6,522,273 to 6,519,425 program bytes, retaining
1,407 bytes below the repository's 99.5% flash guard.

Pending: complete signed-in local catalog gate; CI and artifact verification;
all three required gates repeated on the CI image. Diagnostic attempts and
native throughput estimates are not acceptance evidence.

## 0.12 port map

Use `tailnet/tailnet_build.py` and the system stack hooks for system reservations.
Demand graphics/dictionary storage must follow 0.12's upstream patch equivalents.
The owned catalog equivalents are `src/booksync/server/bookorbit/LiveSync*.cpp`,
`src/booksync/storage/ProjectionStore.*`, `PageJournal.*`, `SourceFile.*`, `RefreshControl.*` and
`src/booksync/system/Memory.*`; port bounded buffered parsing and committed-work
progress at those boundaries, rather than copying the retired 0.11 catalog UI.
Credential equivalents remain `lib/Serialization/ObfuscationUtils.*`,
`src/WifiCredentialStore.*` and `src/booksync/import/Credentials.cpp`; preserve
0.12's scoped-token and import ownership boundaries. No 0.12 changes made here.
