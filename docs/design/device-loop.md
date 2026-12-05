# X4 Pro device loop (0.11, then 0.12)

Maintainer requested this harness on 2026-12-04. No firmware defect fixes are
included. This is a developer test facility, not a shipped reader feature or setting.
X4 Pro is the first profile; X4 Classic needs its own verified flash profile, X3
needs its own layout and memory thresholds, and Android retains its existing
emulator gate. Port the harness onto 0.12 after validating the 0.11 repairs;
this branch does not change the product version or release selection.

## Reuse and boundaries

- `tools/e2e/kit.py:178` provides the existing standard-library request primitive;
  `:282` seeds the synthetic library and `:362` runs its lifecycle. Reuse that kit
  when preparing an isolated server, rather than adding another server/seeder.
  The physical loop does **not** invoke seeding or mutate a real server.
- `tools/e2e/compose.yml:10` and `:34` already pin BookOrbit and Postgres by digest.
  `tools/e2e/bofault.py:6` documents request forwarding and fault controls at `:21`.
  Those remain the simulator/network-fault layer; this loop uses the device's
  saved server, Tailscale and credentials without rewriting them to a proxy.
- `xteink/test/e2e/run.py:212` exercises Full refresh and `:215` requires durable
  completion, not merely a request/progress badge. The same completion rule is
  reused here through `OrbifyMirror::Snapshot::complete` (`xteink/orbify/RefreshRunner.h:9`).
- `xteink/test/refresh_reservation_test.py:39` tests fragmented connected memory
  with simulator shims; it cannot measure physical internal heap fragmentation.
  `xteink/test/sim_heap_budget_test.cpp:10` tests modeled allocation pressure.
  Keep both: the new budget check supplements rather than replaces them.
- The command calls the existing `OrbifyMirror::freshRequest` and polls its
  snapshot (`xteink/orbify/RefreshRunner.cpp:588`); it acknowledges the preparation
  barrier in test code. No second catalog implementation or synthetic success.
- `docs/design/emulated-release-tests.md` §6.2 explicitly leaves real heap,
  fragmentation and TLS with Tailscale to hardware. This closes the automation
  gap around that measurement, without claiming a host simulator is hardware.

## Build without a device

```sh
xteink/scripts/apply.sh upstream/crossink-v2.0
cd upstream/crossink-v2.0
~/.platformio/penv/bin/pio run -e x4-pro-device-test
~/.platformio/penv/bin/pio run -e x4-pro
cd ../..
python3 tools/test/test-device-loop.py
python3 xteink/test/internal_heap_budget_test.py
python3 xteink/test/check-device-test-image.py upstream/crossink-v2.0/.pio/build/x4-pro-device-test/firmware.bin --test-build
python3 xteink/test/check-device-test-image.py upstream/crossink-v2.0/.pio/build/x4-pro/firmware.bin
```

Only `x4-pro-device-test` defines `BOOKSYNC_DEVICE_TEST`. Release CI checks actual
linked binaries for four protocol markers; adding the flag accidentally to a
publication env fails that job. The sampler, reader and strings are behind the
flag. The test env inherits the X4 Pro switches and size optimization policy.
The ordinary USB transfer service yields its input bytes in this env, so
fragmented test commands cannot be consumed by two readers. USB file transfer
is unavailable in this test image. It is not part of the publication matrix. Do not tag/publish this image.

## Coordinator-only physical commands

Agents build, parse and review evidence. **Only the coordinator opens the USB
port, resets or flashes a reader.** These commands are documentation, never an
instruction for an agent to run them.

Close serial monitors first. The coordinator confirms the reader is an X4 Pro,
its existing partition table matches the build's `partitions.bin`, its existing
bootloader is compatible, and it has saved Wi-Fi, Tailscale and BookOrbit sign-in.
The flash command never rewrites the partition table, bootloader or NVS. It writes
`boot_app0` at `0xe000` (selecting the app slot) and the app at `0x10000`.
The 8192-byte OTA-data area and `0x640000`-byte app slot come from pinned
CrossInk `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`,
`upstream/crossink-v2.0/partitions.csv:3` and `:4`; the harness rejects an
oversized/non-app image and a wrongly sized boot selector before opening a port.
Use `boot_app0.bin` from the matching PlatformIO framework; an ambiguous/missing
auto-discovery requires `--boot-app0 PATH`. This deliberately differs from the
existing sideload script, which discovers offsets from the attached device.

```sh
tools/device-loop flash ~/booksync-review/dl/device-loop/firmware.bin --port /dev/cu.usbmodem1101
tools/device-loop run boot --port /dev/cu.usbmodem1101 --log reports/boot.log --timeout 90
tools/device-loop run idle-wifi --port /dev/cu.usbmodem1101 --log reports/idle.log --timeout 180
tools/device-loop run full-refresh --port /dev/cu.usbmodem1101 --log reports/refresh.log --timeout 900
tools/device-loop upgrade OLD-TEST.bin NEW-TEST.bin --port /dev/cu.usbmodem1101 --log reports/upgrade --timeout 900
```

Both upgrade images must contain this protocol, built from their respective old
and new sources. A stock 1010 image has no test command and will fail closed on
READY timeout. Build a protocol-only baseline from 1010, retain the same settings
encoding, and save sign-in there before the upgrade test. Never inject credentials
through command-line arguments. Upgrade proves successful authentication by a
real completed Full refresh before and after flashing; a clean boot alone is
insufficient. Baseline failure stops the test and is not evidence about the new
image. This preserves settings but the Full refresh replaces local catalog data.
All server operations exercised by this command are ordinary catalog reads.

## Verdict and privacy

Defaults: internal lifetime minimum >=32768 B; sampled largest internal block
>=16384 B; Full refresh percent must strictly advance within each 60 seconds;
600-second host timeout. Override with `--min-internal`, `--min-block`,
`--progress-timeout`, `--timeout`. A timeout, missing telemetry, missing/mismatched
terminal PASS, progress below 100, `[ERR]`, credential-read error, storage timeout,
panic, watchdog or unexpected reset fails. There is no ERR allowlist: neither
credential nor storage errors are benign. The reset banner before READY is the
one expected reset. A two-second drain after RESULT catches late failures.
Elapsed wall time is printed and appended to the log even on scenario failure.
Saved lines receive a host monotonic timestamp for offline progress checks. Exit 0 passes, 1 fails.

The firmware samples at 10 ms on a 2048-byte test task; phase/percent samples
are emitted from the existing main-loop service on change or every second.
`internalMin` also uses ESP-IDF's lifetime minimum, catching shorter dips and
conservatively including boot. `internalLargest` is the smallest observed largest
block; transient fragmentation shorter than a sampler tick may be missed.
Phase samples carry cumulative minima, not independent per-phase floors.
The test task adds internal RAM overhead; no credit is given for that overhead.
Idle Wi-Fi holds a saved Wi-Fi connection for 60 seconds and checks it is still
connected; it does not claim to prove an idle Tailscale tunnel. Boot means the
main loop serviced the command; upgrade's refresh supplies the authentication proof.

Raw serial lines are evaluated only in memory. Saved logs use an audited telemetry
projection: numeric memory/progress fields, fixed scenario/status vocabulary and
fixed error labels. Every other payload is suppressed. This covers SSIDs, BSSIDs,
IPv4/IPv6, server URLs, tailnet hosts, usernames, device IDs and unlabelled future
private output. No raw esptool output or exception text is printed. Logs outside
`reports/` receive the same treatment. Diagnostic detail is intentionally lost.

## Calibrated budget: expected red on this branch

`xteink/test/internal_heap_budget_test.py` compiles the pinned MicroLink stack
expressions and BookSync catalog stack function. X4 Pro uses non-lite MicroLink
stacks (43008 B), the build table's Tailnet worker (6144 B), and catalog stack
(14336 B). The S3 TLS arena (65536 B), body/storage buffer (2048 B) and catalog
session are allocated with the existing external-memory policy; their guaranteed
internal charge is zero. Internal fallback, allocator overhead, Wi-Fi driver,
crypto/DMA, storage internals and session nodes still require measured allowance.
The test guards the modeled task topology and reserve allocation expressions;
a changed allocation policy requires recalibration rather than silent acceptance.

Calibration from the supplied redacted 1025 log, original line numbers:

- `:47`: 155876 B free before refresh reservation and network initialization.
- `:75`: `esp_wifi_init` 121848 -> 95512, a 26336 B driver delta. This is the
  approximately 26 KB initialization observed in this log; the line attributes
  it to Wi-Fi, not a separately measured MicroLink/WireGuard allocation.
- `:406`: lifetime minimum 4080 B and largest block 9716 B during refresh.
- `:426`: catalog storage times out at 30003 ms.

The measured unmodeled/transient residual is
`155876 - 4080 - 43008 - 6144 - 14336 - 26336 = 61972 B`.
It is fixed historical calibration, not recomputed from current constants.
Known current consumers plus that allowance leave 4080 B against the 32768 B
reserve: **expected FAIL (exit 1)** until the repair saves enough internal RAM.
TLS/driver/session internal costs cannot honestly be derived solely from source
constants; dynamic allocation and fragmentation depend on handshake and peers.
This model makes that empirical part explicit. It is a regression estimate, not
an exact RAM proof, and can remain red after fixes to dynamic allocation policy
until new coordinator evidence justifies updating the residual. Never reduce it
merely to turn a failing gate green. The later 3536 B minimum in the retained log
fixture is stricter still; parser tests require that fixture to fail both heap
and storage assertions, and a synthetic good log to pass.

No device result is claimed by parser/host tests or a successful build. The
coordinator's logs are the final physical evidence. This harness does not test
OTA rollback, e-ink drawing, battery, long-duration radio reliability, or every
possible server mutation/transport failure; keep the existing release gates.

## Local verification (2026-12-04)

Ten harness tests pass, including the captured failure, synthetic success,
progress stalls, terminal spoofing, privacy and a mocked USB handshake/reset.
Workflow supply-chain checks, release-input tests (18) and actionlint pass.
The calibrated heap gate deliberately exits 1 at 4080 B remaining.
Both pinned firmware envs build; compiled-image checks find the protocol only
in the test image. No physical device was accessed.

| Image | Linker flash used / slot | Linker reserve | Padded binary reserve |
|---|---|---|---|
| X4 Pro device test | 6514993 / 6553600 B | 38607 B | 33456 B |
| X4 Pro release reference | 6537061 / 6553600 B | 16539 B | 11392 B |

The test env removes ordinary USB transfer code, explaining its smaller flash
image. It still adds the sampler task. The release reference exceeds the repo's
99.5% publication gate by 16229 B; these successful builds do not imply release
readiness. No flash-budget repair is included in this harness change.
