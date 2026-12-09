# Firmware emulator loop

Maintainer-requested developer tooling, 2026-12-04. Run `tools/emu-loop run full-refresh` and
`tools/emu-loop run upgrade` for **every firmware change before requesting a device test**.
A failing scenario is evidence to investigate, never something to retry into green.
This does not replace device release sign-off. Agents never use physical devices or
serial ports. Firmware defects found here are reported separately.

`tools/emu-loop` is one standard-library Python script. It runs unmodified app
bytes in an external GPL emulator, never included in the firmware or repository.
The platform scope is X4 Pro and X3. X4 Classic needs a separately verified board
profile; Android retains the existing stage-3 AVD release tests. No shipped
feature/setting changes, so the shipped feature matrix is unchanged.

## Installation and source

External checkout: `~/booksync-review/toolchains/eink-qemu`.
Reviewed emulator commit: `08ab82fc6a74e6dbde3aac9cd118f7191b543261`.
The runner refuses another HEAD during setup; it does not move an existing checkout.

On macOS, upstream's build dependencies are GLib, pixman, Ninja, pkg-config,
Python, libgcrypt, libpng, libslirp, SDL2, dosfstools and mtools. The Rust CLI
additionally needs Cargo/Rust. Install missing packages, then:

```sh
tools/emu-loop setup
```

Setup clones the reviewed revision if absent, configures both
`xtensa-softmmu,riscv32-softmmu`, builds both QEMU binaries and the Rust CLI,
and creates both readers' flash/SD images without overwriting existing state.
The SD image is 2050 MiB FAT32 with 32 KiB clusters; copies may consume its full size.
The first configure/Cargo build needs network access. No `esptool` or serial
library is required by this runner.

Source references, all at the reviewed emulator commit:

- [README.md](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/README.md),
  “Run it on your computer”, and
  [EINK-QEMU.md:67](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/EINK-QEMU.md#L67): build flags/dependencies.
- [run.sh:16](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/eink-qemu/run.sh#L16) and
  [drive.py:37](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/eink-qemu/drive.py#L37): both copy flash; the Python driver supplies
  QOM key presses and panel `screendump`. Neither is the persistent-state owner.
- [mkflash.py:273](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/eink-qemu/mkflash.py#L273): app/merged/dump handling; the runner calls its
  validated composition/partition helpers and requires the build's `.parttable`.
- [mksd.py:26](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/eink-qemu/mksd.py#L26): reproducible FAT32 geometry and creation.
- [Rust CLI guide](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/eink-qemu/desktop/cli/README.md): sessions, touch/key coordinates,
  wait-log, guest time, heap snapshots, script syntax and their limits.
- [core/session.rs:857](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/eink-qemu/desktop/core/src/session.rs#L857): the CLI also creates a temporary flash copy.
  A temporary symlink to this script acts as its QEMU launcher, replacing only
  the mtd drive path with the persistent flash path. It forwards console input
  through a private Unix socket to QEMU stdin; it opens no host serial device.
- [core/heap.rs:243](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/eink-qemu/desktop/core/src/heap.rs#L243): heap discovery/walking; snapshot
  `INTERNAL` capability selects internal heaps and excludes PSRAM. We sum their
  `infoMinFree`, and take their maximum `largest`; minima of different heaps need
  not have occurred simultaneously. Firmware `maxAlloc` is slightly smaller due
  to allocator overhead. Retain both independent measurements.
- X4 Pro runs also sum `SPIRAM` heaps into `psramMin`/`psramLargest` and fail
  `psram-floor` below `--min-psram` (default 1.5 MiB). Firmware catalog work stops
  at 1 MiB free PSRAM; the extra 512 KiB is device-only headroom. Build 1142
  passed internal floors at 1.26 MB PSRAM in a first Full refresh, then paused for
  memory on a real X4 Pro.
- `run full-refresh-repeat firmware.bin` runs Full refresh twice on the same
  state, so the second refreshes over the catalog the first published, as a
  device does. The signed-in snapshot has no catalog, so `full-refresh` alone
  never covers that path; build 1142 fails it ("Insufficient memory" at 2%).

## Persistent state and baseline

The default state is `~/booksync-review/emu/{x4pro,x3}/{flash.bin,sd.img}`.
Only the first composition initializes bootloader/table/data. Thereafter the
runner checks the partition table is identical, updates the default app slot,
and erases OTA selection so that slot boots. **NVS, filesystem partitions,
bootloader, partition table and SD contents survive**. A layout change fails;
create a separate state root to test a migration. This models our USB app-only
sideload, including its OTA selection reset, rather than the OTA updater.

A per-reader advisory lock excludes overlapping runner operations. Snapshot and
restore copy both complete images while holding it. Snapshots have unique names;
existing snapshots cannot be overwritten. Disk interruption between copying the
two images is not a transactional restore; repeat restore before booting.

```sh
tools/emu-loop interactive firmware.bin
# Human signs in once in the SDL window, then closes it.
tools/emu-loop snapshot signed-in
tools/emu-loop restore signed-in
tools/emu-loop run full-refresh firmware.bin
tools/emu-loop restore signed-in
tools/emu-loop run upgrade old.bin new.bin
# Every command also accepts --device x3 and --state PATH.
```

Keep matching `.parttable` files beside each app, or pass `--partitions`.
X4 Pro's modeled USB SOF traffic causes a cable-insertion cold boot to sleep;
the headless sequence waits five guest seconds, then presses Power to wake it.
The first two ROM reset banners must be POWERON then DSLEEP. X3 boots directly.
This follows pinned CrossInk's USB/power route, rather than changing firmware:
`upstream/crossink-v2.0/lib/hal/HalGPIO.cpp:464` and
`src/main.cpp:1890` at `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`.

Interactive mode uses SDL, automatically wakes the initial X4 Pro USB-triggered
sleep with a fresh Power press, and prints `press P to wake` on later sleep. It
creates no report or screenshots. A sanitized diagnostic console and decoded
summary are retained only in `~/booksync-review/emu/private/` (directory mode
0700, new files 0600). Their contents are never printed verbatim or copied into
reports; exit prints only reconstructed panic/reset/sign-in reason-code fields
and decoded frames with host paths removed. Login URLs, hosts, addresses and
usernames are discarded at ingress. `--elf` selects a matching ELF (an adjacent
`.elf`/`.elf.gz` is discovered automatically), and `--addr2line` selects an existing
PlatformIO-compatible decoder. The app descriptor SHA must match before decoding. The user performs Tailscale QR authorization in the live window.
The coordinator may show the live screen, but must not save a QR code or copy the
login URL into chat/logs. Interactive mode invalidates the test-only capture marker.
After a successful user login, snapshot that baseline and run the Tailscale case.
A saved emulator login belongs to the emulator's synthetic identity, never a real
reader's copied credential files.

## Scenarios and assertions

```sh
tools/emu-loop boot firmware.bin
tools/emu-loop run boot firmware.bin
tools/emu-loop run full-refresh firmware.bin
tools/emu-loop run upgrade old.bin new.bin
tools/emu-loop run screens firmware.bin
# Other layouts: append --steps /path/to/verified-screens.txt
```

Ordinary release builds use the UI. Full refresh finds the Home sync tile's
rectangle in the firmware log and holds its center for 1200 guest ms, then waits
for the terminal log. The runner searches Home pages using newly emitted tile
geometry and requires the explicit Full refresh request log after the hold;
a mere repaint does not prove a refresh started. Other themes/X3 can supply a
verified `--steps` file. For a signed-in Lyra baseline, use `--bookorbit-home`
**only on a disposable state copy**, as below.
The default screen tour targets the X4 Pro BookOrbit Home after one Home sync
has saved its Library snapshot. It captures Home, Library and Settings, then
opens the catalog and a book action menu as `book-detail.png`; the report labels
this target `book-action-menu`. These builds do not have a separate metadata
detail screen (`BookOrbitCatalogBrowserActivity.cpp:1107` and `:1199` at the
pinned CrossInk commit). Shelf taps download directly. A missing Library snapshot
fails rather than silently capturing another page. Other layouts/X3 accept CLI
steps and must produce explicit `shot:library`, `shot:settings` and
`shot:book-detail` (Home is already captured). Inspect the Home shot before
recording a path. A script must assert each screen's activity with `wait-log` or
`expect-log`, rather than treating a delivered touch as a navigation success.
Do not put sign-in text or credentials in scripts.

For a `BOOKSYNC_DEVICE_TEST` build, add `--control test`. The runner waits for
startup, injects `test boot` / `test full-refresh` over the emulated console,
and requires the single `[TEST] RESULT` via the other worker's parser. It imports
only `Parser` and `redact` from `tools/device-loop`, never its flashing/serial
functions. Until that branch lands, pass `--parser /path/to/device-loop/tools/device-loop`.
The runner deliberately does not carry a second copy of that parser.

Defaults: minimum internal heap 32768 B, largest internal free block 16384 B,
percentage advance within 60 guest seconds, terminal success, no unexpected
`[ERR]`, credential/unreadable/re-enter errors, panic, watchdog or reset. A missing
heap measurement fails. Full-refresh UI runs sample heaps every five guest seconds;
firmware `[MEM]` watermarks also count. Wall-clock timeouts protect stuck emulators;
reports distinguish host elapsed time and measured scenario guest time. Headless
runs use accurate peripherals with `sleep=on`, **not Turbo**. The live NAT server uses host time; accelerated idle clocks can otherwise manufacture a guest-time network/progress timeout. Host pacing can
change wall time substantially. A process group and explicit reap prevent a
failed/startup-timed-out session retaining the SD lock or writing state later.

Narrow allowlist (counts are retained in results):

- Initial POWERON; on X4 Pro only, the scripted initial DSLEEP wake.
- One RTC software reset after the logged UI request for Full refresh, which is
  CrossInk/BookSync's intentional clean network boot. Other resets still fail.
- Exactly `[ERR] [GYR] SDK IMU not found` on X4 Pro. The board model attaches
  touch/RTC/gauge, but no IMU (`hw/xtensa/esp32s3.c:1239` at the emulator pin).
  The line remains visible as a redacted error label. No network, authentication,
  storage, allocation or credential error is allowlisted.

Exit status is 0/1 with one verdict line. The launch shim sanitizes console
output **before** the CLI receives it: structural activity/tile/progress records
are reconstructed from audited names/numbers, and other text goes through the
shared parser's redactor. Unknown payloads never reach a log file. An unattended
Tailscale login URL terminates the run with a fixed authentication-required error.
`--no-frames` disables automatic screen recording; at the pinned CLI revision,
the five automatic failure-bundle files are redirected to the null sink, including
its screenshot and heap/register dump. Explicit shots are disabled entirely for
real-account baselines. Reports contain only audited telemetry and numerical
heap totals, hashes and verdicts;
unknown payloads are suppressed, not pattern-redacted. Thus unlabelled usernames,
SSIDs, server URLs, tailnet hosts, addresses and device IDs cannot leak through
new log messages. No CLI report HTML/JSONL is exported. The controls follow
`desktop/cli/src/main.rs:283` (`--no-frames`) and
`desktop/core/src/script/mod.rs:1616` (failure-bundle files) at the emulator pin. Explicit screenshot
export requires `--test-only-captures` and either no configured account or a
provisioned synthetic test-only baseline. Never export automatic frames or login
screens. Persistent images/snapshots necessarily contain saved settings and must
stay outside git; treat them as private.

## Local e2e server and large library

Use a separate state root so the local test account cannot replace a human login:

```sh
python3 tools/e2e/kit.py up
python3 tools/e2e/bofault.py  # separate terminal, no raw request-log file
tools/emu-loop setup --state ~/booksync-review/emu/e2e
tools/emu-loop seed-e2e --state ~/booksync-review/emu/e2e --books 10000
tools/emu-loop boot firmware.bin --state ~/booksync-review/emu/e2e
tools/emu-loop snapshot e2e-signed-in --state ~/booksync-review/emu/e2e
tools/emu-loop restore e2e-signed-in --state ~/booksync-review/emu/e2e
tools/emu-loop run full-refresh firmware.bin --state ~/booksync-review/emu/e2e
```

`seed-e2e` refuses the default interactive state root and an existing account. It
uses only `tools/e2e/e2e.env` test values, the emulator's open AP and slirp host
alias, and writes firmware JSON settings to the virtual SD. Its CPV1 envelope
follows `lib/Serialization/ObfuscationUtils.cpp:19` at the pinned CrossInk commit,
using the emulator's default synthetic NIC/eFuse (emulator
`hw/xtensa/esp32s3.c:1022`). Firmware subsequently owns and saves the settings.
This tests saved credential decoding; it does not exercise typing into sign-in UI.
Never copy the user's real account or a physical reader's credentials into it.

The kit seeds 59 books by default. `seed-e2e --books 10000` uses a copy of the
kit's spec, increases `standalones`, generates one chapter/paragraph without
covers, uploads through `kit.Admin.upload`, and verifies exactly 10,000 books.
It preserves the original role books and does not change the committed fixture.
The proof run uses the real pinned server behind `bofault.py`, not a catalog
mock. Missing synthetic covers return 404 if a separate Home refresh asks for
them; this is retained as a failing error, not broadly allowlisted. The server
is HTTP without Tailscale; it does not reproduce TLS/tailnet allocations.

## Fidelity and interpretation

The emulator models S3 dual core, 8 MiB octal PSRAM, SDMMC, UC8279 revision 0x68,
GT911 touch and slirp Wi-Fi. X3 uses C3, no PSRAM, SPI SD and its own panel/keys.
See upstream [calibration and limits](https://github.com/serialx/eink-qemu/blob/08ab82fc6a74e6dbde3aac9cd118f7191b543261/eink-qemu/desktop/cli/README.md#what-stays-on-the-device):
X3 SD timing is fitted within 3%, CPU roughly 8%; X4 Pro PSRAM paths can be 60–90%
too fast. These are effective instruction/peripheral costs, not cache/pipeline
simulation. Real Wi-Fi RF, roaming, interference, throughput, USB OTG/composite
CDC/MSC, charger STAT, frontlight, physical SD failure behavior, optics and exact
deep-sleep latency are not release-tested here. Ghosting/animation are disabled
for captures; panel busy timing remains modeled. Firmware heap allocation shape
is valuable evidence, but timing/concurrency and allocation peaks can differ on
hardware. An emulator pass does not prove absence of the device's failure.

Tailscale can use native slirp UDP/TCP networking after the user's one-time QR
login, but an authenticated NAT traversal/DERP/TLS Full refresh still has to be
run and measured. Do not claim a direct HTTP test covered it. Emulation cannot
guarantee that **every** device failure is found first; this gate is a minimum
repeatable regression check, with those limits recorded beside its evidence.

Runner-only checks:

```sh
python3 tools/test/test-emu-loop.py
# Before the parser lands: EMU_LOOP_PARSER=/path/to/tools/device-loop ...
```

## Proof on 2026-12-04

The emulator was built locally from the reviewed commit above. No physical reader,
USB device or serial port was opened. Artifacts came from CI runs `47274962777`
(1010, commit `d07cff9afc35c2fc3ef9f585f90171ad4f0d3295`) and `47418582403`
(1025, commit `343ed712862835601ba7c593fae0c77cb9c1797e`). Both are app-only
binaries with their matching published partition tables. Run 1010 was found via
Actions and downloaded; no firmware rebuild was necessary.

| Check | Result | Internal min / largest block, bytes | Evidence under `~/booksync-review/` |
|---|---|---|---|
| X4 Pro 1010 to Home | PASS; screenshot inspected | 158940 / 122868 | `captures/emu/20261204-205134-29000-x4pro-boot/home.png` |
| X3 1010 to Home | PASS; screenshot inspected | 140148 / 114676 | `captures/emu/20261204-205136-416000-x3-boot/home.png` |
| Fresh 1010 → 1025 app-only upgrade | PASS; no credential errors | old 163052 / 122868; new 161428 / 118772 | `captures/emu/20261204-205314-193000-x4pro-boot/home.png` |
| Saved e2e credential, 1010 → 1025 | PASS; no OBF/unreadable/re-enter error | old 158188 / 118772; new 159468 / 118772 | `captures/emu/20261204-205526-515000-x4pro-boot/home.png` |
| 1025, 10000 books, real e2e server + fault proxy, HTTP, no Tailscale | **FAIL: progress stayed at 42% for more than 60 guest seconds; no terminal success** | firmware 77376 / 42996; independent snapshots 77416 / 43000 | `emu/reports/20261204-210959-920000-x4pro-full-refresh/`; `captures/emu/20261204-210959-920000-x4pro-full-refresh/stalled.png` |

The failing Full refresh ran for 626.156 host seconds (295.751 recorded guest
seconds including startup), retaining 87 heap snapshots as numeric summaries.
The screen reads “Saving lists”, 12 of 30 lists, 10000 books saved, 42%.
`progress.json` records the advances: last advance to 42% at firmware 233.133 s;
subsequent 42% paints do not reset the deadline. There was no unexpected ERR or
panic in this run. The only exclusions were two startup reset banners, three
missing-IMU lines, and the one requested network restart. Neither memory floor
was breached. No firmware change or repeat of this corrected failing scenario
was made.

This finds a progress-gate failure, **not** the physical reader's 4080-byte low,
0% “Catalog storage timed out”, or unreadable saved credential. The credential
check uses a valid synthetic CPV1 credential and the same emulated identity;
it cannot establish what happened to an older real reader's saved bytes. The
Tailscale + TLS allocation path remains untested pending the user's one-time QR
login in `interactive` and a baseline snapshot. Do not claim either original
failure has been reproduced.

Harness-development failures are retained under `emu/reports/` too. The initial
headless cold boot slept before Home; a hold alone was insufficient, and a timed
Power wake fixed the harness. An exploratory Full refresh was interrupted while
adding continuous heap sampling and recognizing the deliberate network reboot.
Two progress-gate development runs incorrectly included frontlight percentages;
the parser was corrected to accept only Full refresh/TEST progress lines and a
regression check was added. One used accelerated idle time, which is unsuitable
for comparing live host-network time to guest deadlines. These are not passing
firmware evidence and are not represented as firmware regressions.

The seven runner-only tests pass with the other worker's parser supplied through
`EMU_LOOP_PARSER`. They cover app/NVS/data preservation and layout refusal,
snapshot/restore, guest-time deadline and terminal handling, ignoring unrelated
percentages, private-account capture refusal, redacted internal-only heap
reporting, and console redaction before any log write. No untouched Android, firmware or e2e-kit tests were run.

Packages installed: Ninja 1.13.2, libgcrypt 1.12.4, libslirp 4.9.8, dosfstools 4.2,
mtools 4.0.50 and Rust 1.100.1. New dependencies: libgpg-error 1.62, OpenSSL 4.1.1,
libgit2 1.9.7_3, Z3 5.4.2 and LLVM 23.1.7. Homebrew also upgraded GLib to 2.90.2,
ca-certificates to 2026-12-03, libssh2 to 1.11.1_7, llhttp to 9.5.0, zstd to 1.6.0,
pkgconf to 3.0.11, readline to 8.3.6 and sqlite to 3.54.1. QEMU configure installed
its Meson/pycotap/QMP Python build requirements in its external build environment.

The final default X4 Pro screen tour also passed (117.115 host seconds, internal
minimum 122124 B, largest block 114676 B). All four explicit images were inspected
in `captures/emu/20261204-212413-955000-x4pro-screens/`: `home.png`, `library.png`,
`settings.png`, `book-detail.png`. The last is the **book action menu**, explicitly
recorded as `detailTarget: book-action-menu`, not a nonexistent metadata page.
Its prepared test-only baseline includes a prior Home sync and cached catalog
page; it did not retry the failing Full refresh. The preparation's missing-cover
404s and Wi-Fi reset warning were observed separately, not added to the gate's
allowlist. A separate clean screen-tour boot produced no unexpected errors.

Commands used (paths abbreviated; each app has its matching `.parttable`):

```sh
# External checkout build, performed by setup:
# configure: xtensa-softmmu,riscv32-softmmu; gcrypt/slirp/SDL/PNG enabled
# ninja qemu-system-xtensa qemu-system-riscv32; cargo build -p eink-qemu-cli
tools/emu-loop setup
tools/emu-loop boot OLD_1010.bin --test-only-captures --parser DEVICE_LOOP
tools/emu-loop boot X3_1010.bin --device x3 --test-only-captures --parser DEVICE_LOOP
tools/emu-loop run upgrade OLD_1010.bin NEW_1025.bin --test-only-captures --parser DEVICE_LOOP
python3 tools/e2e/kit.py up
python3 tools/e2e/bofault.py
tools/emu-loop setup --state E2E_STATE
tools/emu-loop seed-e2e --state E2E_STATE --books 10000
# Proof library generation originally used kit.generate/Admin.upload directly;
# seed-e2e now incorporates the same procedure.
tools/emu-loop run upgrade OLD_1010.bin NEW_1025.bin --state E2E_STATE --test-only-captures --parser DEVICE_LOOP
tools/emu-loop snapshot e2e-signed-in --state E2E_STATE
tools/emu-loop restore e2e-signed-in --state E2E_STATE
tools/emu-loop run full-refresh NEW_1025.bin --state E2E_STATE --timeout 7200 --test-only-captures --parser DEVICE_LOOP
tools/emu-loop run screens NEW_1025.bin --state SCREEN_STATE --timeout 180 --test-only-captures --parser DEVICE_LOOP
EMU_LOOP_PARSER=DEVICE_LOOP python3 tools/test/test-emu-loop.py
```

The final privacy pass additionally checks that no raw console line reaches the
CLI, suppresses automatic frames/failure dumps, and withholds explicit screenshots
from real-account baselines. The original proof used only fresh or synthetic
accounts and never requested a Tailscale authentication URL. An additional boot
check validates the recording controls without repeating the failing refresh.


## Interactive feedback and reboot diagnostics

The interactive wake/private-console follow-up keeps firmware unchanged. A real
SDL check reached Home through POWERON → USB sleep → DSLEEP wake and returned
`autoPowerWake: true`. Headless boot also passed after the local emulator change.
A replay of the preexisting private console produced six panic records, eleven
reset records and 38 decoded frames with a matching 1025 ELF. Decoded low-level
frames include `insert_free_block`, `multi_heap_free_impl`, `multi_heap_free`,
`heap_caps_free` and `free`. The private console itself was not printed or copied.

Both transports watch for a non-cold software reset that does not reach a new
firmware boot within 30 host seconds. The monitor must report a running VM with
CPU 0 still in ROM; debugger pauses and genuine sleep do not count. Headless
failure contains exactly `emulator reboot hang` and records separate
`failureDomains.firmwarePanic` / `failureDomains.emulatorRebootHang` booleans.
A failed firmware step drains its reboot outcome before stopping the VM, so an
immediate panic assertion cannot hide the secondary emulator failure. Interactive
summary retains only numeric ROM PCs/stall/control registers for this diagnosis.
The runner never resets a failed VM to manufacture success.

A **demonstrated missing fallback** in the base emulator was fixed locally:
S3 RTC watchdog CONFIG0–4, FEED and WPROTECT writes were ignored and reads returned
zero. ESP-IDF v5.5.5 arms this watchdog during `esp_restart_noos()` to reset the
system/RTC when software restart cannot finish. Sources: installed
`framework-espidf` package 3.50505,
`components/esp_system/port/soc/esp32s3/system_internal.c:72`,
`components/soc/esp32s3/register/soc/rtc_cntl_reg.h:1988`, and
`components/hal/esp32s3/include/hal/rwdt_ll.h:119`. The 1025 app descriptor also
identifies v5.5.5. The base emulator omission is visible in
`hw/misc/esp32s3_rtc_cntl.c:294` at the reviewed commit.

Local artifacts, deliberately outside this repository and never pushed upstream:

- `~/booksync-review/toolchains/eink-qemu-rwdt-reset-fallback.patch`
- `~/booksync-review/toolchains/eink-qemu-rwdt-reset-fallback.txt` (source details, limits and commands)
- `~/booksync-review/toolchains/test-reboot-watchdog.py`

Patch SHA-256:
`7b9d785bbe4b23b1af3a6d28d41a04b651ab7f3caee3794417b8c40f84132e15`.
`setup` now requires both reviewed local patches (watchdog and Wi-Fi MAC,
see below), verifies each file digest, applies any missing whole patch, checks
the combined tracked diff and rebuilds. It refuses unreviewed tracked changes
or missing/tampered patch files. Boot/run/interactive also require the reviewed
base and combined patch diff. Copy the reviewed external artifacts before setup
on another machine. Results identify the base and combined local diff hash.

Four focused local watchdog checks pass: protected readback/system reset, feed
and write protection, recovery from a stalled CPU-only reset, and second-stage
RTC reset with correct scratch retention across the first digital reset. The
first two failed before the patch because CONFIG0 always read as zero. Four
existing CPU-reset checks also passed during the investigation. The ten updated
runner checks pass, including privacy/modes, ELF mismatch rejection, stripped
source paths, paused-VM exclusion and firmware/emulator failure separation.

**Remaining uncertainty:** the initiating cause of the user's final ROM-only
banner has not been reproduced or proven. Eight controlled Core 1 fault/reset
trials and simultaneous-core faults rebooted on the base emulator; a patched
single-fault trial also rebooted. A saved-baseline gesture probe did not reach
Settings and is not evidence that the separate Settings crash was fixed. The
watchdog patch corrects the missing hardware recovery path; it must not be
presented as proof of the original ROM stall's initiating race. Non-default
watchdog eFuse delays, pause-in-sleep, full RTC reset fidelity, interrupt wiring
and migration remain unvalidated. The coordinator can now retain the actual
hang's ROM diagnostics privately if the original failure recurs.

No Homebrew install or upgrade ran in this follow-up. The earlier llhttp upgrade
broke the existing Node binary's dylib dependency; this work used Python and the
existing native toolchains and did not repair or further alter that dependency.


## Signed-in real-server run

A signed-in snapshot can retain Lyra (`uiTheme: 1`), which has no BookOrbit
Home sync tile. Signing in does not select the BookOrbit theme. The old runner
failed before starting a refresh because it expected the tile at startup.
`--bookorbit-home` explicitly selects the existing firmware's BookOrbit theme
(`uiTheme: 8`) in the copied SD settings import, preserving other settings. It
refuses the canonical `emu/` tree. It does not change firmware or sign-in data.
Without this option the runner preserves the theme and searches Home pages;
custom themes still require an appropriate `--steps` script.

Copy both images from `emu/snapshots/x4pro/signed-in/` into a new private
`emu-runs/<timestamp>/x4pro/` directory before running. Never run a real-server
experiment on the original state or snapshot. This command reads the library
through the firmware's ordinary Full refresh flow; do not invoke seeding or
fault injection against the real server:

```sh
tools/emu-loop run full-refresh FIRMWARE_1025.bin \
  --state ~/booksync-review/emu-runs/TIMESTAMP --bookorbit-home \
  --parser ~/booksync-review/wt/device-loop/tools/device-loop --timeout 3600
```

Do not enable screenshots for a real account. Console text passes the ingress
allowlist before the CLI can record it. Reports retain audited navigation and
terminal markers, numeric heaps, reset codes, panic kinds and decoded frames;
unknown terminal prose is replaced by `other`. Debug source directories and
all unknown console payloads are suppressed. No real server URLs, hosts,
usernames, addresses, device IDs or login URLs belong in reports or chat.
Headless runs now preserve safe panic/reset diagnostics before removing their
private temporary sessions, with the same matching-ELF check as interactive.
`refreshStarted`, `terminalResults`, `catalogStorageTimedOut`, `homeAdaptation`
and `diagnostics` distinguish navigation failure from an actual firmware test.


Signed-in 1025 evidence (2026-12-04):

- Disposable copy: `~/booksync-review/emu-runs/20261204-230505/`; only this
  copy's theme changed from Lyra to BookOrbit. The two `signed-in` snapshot
  image SHA-256 values were verified unchanged afterward. No firmware changed.
- Report: `~/booksync-review/emu/reports/20261204-230807-316000-x4pro-full-refresh/`.
  `refreshStarted: true`; Full refresh reached 0%, then a terminal failure.
  The original ingress filter called the terminal `other`; an offline read of
  **the copied SD's** `/.crosspoint/orbify/refresh.status` matched the firmware's
  fixed `Can't reach your server: the connection failed` message. The report
  records `persistedTerminalResult: Connection failed` and that provenance.
  No retry was run. Future recordings classify that fixed message directly.
- Elapsed: **64.606 host seconds / 11.536 guest scenario seconds**.
  Aggregate internal minimum **145612 B**, smallest observed largest block
  **98292 B**. Firmware `[MEM]` minima: **147280 / 98292 B**; seven independent
  heap walks: **145612 / 102008 B**. These measure different instants; the
  aggregate takes the worse value from each source.
- Neither `Catalog storage timed out` nor the physical device's 4080 B low
  reproduced. This connection failure occurred before catalog retrieval, so it
  does **not** validate the Tailscale + TLS + catalog load that failed on device.
- Resets: `0x1` cold boot, `0x5` USB-sleep wake, `0xc` explicitly requested
  network restart. **Zero panics, zero decoded frames, no emulator reboot hang**.
  The only ERR allowlist use was the modeled board's known missing IMU (three
  boots); no network/storage errors were allowlisted.

Navigation sources: the pinned CrossInk source declares `UI_THEME::BOOKORBIT=8`
in `src/CrossPointSettings.h:390`; BookSync patch
`0038e-orbify-home-tile-touch.patch:35` emits current-page tile rectangles and
`:64` emits the explicit full-refresh request marker. Terminal categories follow
`xteink/orbify/RefreshNetwork.cpp:43` and `RefreshRunner.cpp:71`; no server response
prose is recorded. The Rust CLI guide's “Actions and waits” section documents
that `wait-log` is scoped to the last action, unlike a global stale-log search.

Validation: thirteen runner checks pass, including copied-state-only theme
adaptation, preservation of other settings, page geometry and request-marker
navigation, terminal failure detection and credential suppression. No new
packages or Homebrew changes were needed.


## Headless network diagnosis and emulator AP provisioning

The generic 0% failure was **not a successful network test**. A controlled fresh
copy with current RTC reproduced it, and the raw console (examined before
redaction) emitted this fixed sequence:

1. Wi-Fi up requested for refresh.
2. `No saved network to join in the background`.
3. `Refresh stopped: reason=0 automaticRetries=0` and the generic connection
   failure. No Tailscale start occurred.

The signed-in snapshot has the synthetic emulator AP as its last SSID but an
empty `credentials` array. Interactive connection and background reconnection
are different paths. At the pinned CrossInk commit
`0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`,
`src/activities/network/WifiSelectionActivity.cpp:814` saves the last SSID;
`:819` offers credential saving only for a nonempty entered password. An open
network completes without adding a saved credential. In
`src/network/SavedWifiConnect.cpp:119`, background join immediately returns false
when the saved-credential count is zero. BookSync's
`xteink/orbify/RefreshRunner.cpp:298` uses this background join;
`:169` maps a failure with no network enum set (`reason=0`) to the generic
connection message. This firmware behavior remains unchanged and is a finding.

For catalog-load testing, `--emulator-wifi` explicitly adds the **known synthetic
open emulator AP**, with an empty obfuscated password, to a disposable copied
SD's saved credentials. It preserves all other credentials and refuses the
canonical `emu/` tree. This is emulator configuration provisioning, not a
firmware fix or proof that an unmodified open-AP snapshot reconnects correctly.
The original snapshot and canonical reader state are never written.

A second launch mismatch also existed: the Rust CLI defaults its RTC to
`2026-01-01T09:00:00`, whereas interactive QEMU uses current host date. Network
runs now pass `--rtc now` explicitly. Source:
`eink-qemu/desktop/cli/src/main.rs:271` and `cli/src/launch.rs:387` at the reviewed
emulator commit. A current-RTC-only trial still failed with the same zero-saved-
network condition, ruling time out as this failure's cause. Accurate peripheral
mode and `--sleep on` remain unchanged; no Turbo or timeout inflation is used.

Run on a **fresh copy** of both snapshot images, with no screenshots:

```sh
tools/emu-loop run full-refresh FIRMWARE_1025.bin \
  --state ~/booksync-review/emu-runs/TIMESTAMP \
  --bookorbit-home --emulator-wifi \
  --parser ~/booksync-review/wt/device-loop/tools/device-loop --timeout 3600
```

Existing raw interactive console files were inspected in place without printing
or copying their content. New headless raw stdout is inspected in memory before
the ordinary ingress filter. Only fixed protocol milestones and numeric
errno/TLS/reason codes are persisted under `emu/private/` (0700 directory, 0600
files). Unknown payloads and all endpoint/login/account text are discarded.
Reports may contain these audited `networkEvents`, never the raw console.
This provides evidence for Wi-Fi join, Tailscale registration, WireGuard and TLS
without retaining a server address, SSID, username or login URL.


1025 signed-in catalog run after provisioning (2026-12-04):

| Measurement | Evidence |
|---|---|
| Isolated state | `~/booksync-review/emu-runs/20261204-231853/` |
| Report | `~/booksync-review/emu/reports/20261204-231854-34000-x4pro-full-refresh/` |
| Setup changes | Current RTC, copied SD theme 1 → 8, synthetic open AP saved in copied SD; sign-in data unchanged |
| Network | Wi-Fi joined; Tailscale registered; WireGuard ready; server TLS handshake observed; catalog progressed to 15% |
| Result | **FAIL**, progress stalled beyond 60 guest seconds at 15%; internal heap and largest-block floors also failed |
| Firmware terminal | **None**. Copied SD `refresh.status` was still the fixed word `Running` after the runner stopped. No retry was run. |
| Elapsed | **695.937 host seconds / 339.376 guest scenario seconds** |
| Firmware `[MEM]` minimum / smallest largest block | **12548 / 9716 B** |
| Independent heap snapshots | **12588 / 10176 B**, 104 snapshots |
| Aggregate gate watermarks | **12548 / 9716 B** |
| Storage timeout | **Not observed before the progress gate stopped the run** |
| Device's 4080 B minimum | **Not reproduced**; the device's **9716 B largest block did reproduce** |
| Resets | `0x1` cold, `0x5` wake, `0xc` requested network restart; no unexpected restart |
| Panics / decoded frames / reboot hangs | **0 / 0 / 0** |

The manifest-to-index boundary is 15% in
`xteink/orbify/core/BulkCatalog.cpp:254`. Advancing through the manifest is
successful server-data retrieval, unlike the earlier pre-network failure.
The cause of the later stall remains unproven: this evidence establishes a
catalog-phase progress failure and insufficient internal heap, not a diagnosed
firmware deadlock. Guest pauses for heap walks, network host timing and emulated
SD timing remain fidelity limits. The original storage-timeout/4080 B combination
was not observed in this run; it cannot be ruled out later because the required
60-second progress assertion stopped the run first.

Firmware SHA-256 remained
`81fcca8aa35ceb87fb7de40cc6dc854b775853e8e63eed154fecbf22454b7e61`.
Both signed-in snapshot image hashes were verified unchanged after the run.
No screenshots were requested or saved. The report audit found zero endpoint/IP
patterns and zero exact private account values. No firmware, server data,
Homebrew dependencies or external emulator code changed in this follow-up.
The emulator remains the reviewed base plus the previously documented local
watchdog patch. Fifteen focused runner checks pass, including synthetic AP
provisioning without overwriting other credentials, refusal of canonical state,
private trace modes, login-query suppression and numeric catalog milestones.


## Wi-Fi MAC RX lifetime and software-reset fidelity

At the reviewed emulator commit the Wi-Fi MAC model (`hw/misc/esp32s3_wifi.c`) delivers every
received frame (the fake AP's beacons, and slirp traffic while it believes the station is
associated) by DMA into the last RX descriptor ring the driver programmed (`DMA_INLINK`,
`Esp32_sendFrame`), checking only that a ring address was ever set. Nothing turns that off:

- `esp_wifi_stop()`/`esp_wifi_deinit()` free the ring's descriptors and buffers back to the heap;
  the model neither sees the MAC's clock gate nor any stop register, so it keeps writing there.
- A software CPU reset (`esp_restart()`, a panic, the sign-in's silent restart, `rst:0xc`)
  resets only the CPU (`hw/xtensa/esp32s3.c`, `esp32s3_cpu_reset`); the model is reset only by a
  QEMU system reset. `SYSTEM_CORE_RST_EN`'s `WIFIMAC_RST`, which `esp_restart_noos()` sets on the
  chip, is not modelled. After the reboot the new firmware's heap owns that memory and the MAC
  keeps writing 120-660 byte frames into it until the firmware starts Wi-Fi again.

On the device the MAC stops with its clock and is reset by `esp_restart()`, so this cannot happen
there. In the emulator it corrupts the heap at random: crashes then surface wherever the
allocator next walks or frees the damaged blocks, typically in whatever screen opens next.
Build 1025's four emulator restarts (`Settings`, `BookOrbitSettings`, `KeyboardEntry`) are this:
each came after Wi-Fi was turned off or after the sign-in's restart, before Wi-Fi started again,
and their stacks are the allocator detecting damage in unrelated code (`tlsf_free` from
`DictionaryRegistry::clear()` in `SettingsActivity::onExit()`, `tlsf_walk_pool` from
`logMemoryStats()`, a call through a destroyed `std::function` in `~SettingInfo()`).
Reproduced on 2026-12-04 with this branch's firmware: a wrong-password sign-in, its restart, then
Settings: `CORRUPT HEAP: Bad head ... Expected 0xabba1234 got 0x49500d00` in
`~SettingsActivity()`. The word that replaced the heap canary is the bytes `00 0d 'P' 'I'`: the
SSID element (id 0, length 13) of the emulator's fake access point `PICSimLabWifi`, i.e. a
beacon frame written by the MAC model. An instrumented emulator logged those 128-byte RX DMA
writes continuing after `rst:0xc` into the previous boot's ring, before the new boot set one.

Treat a heap-corruption crash after a Wi-Fi teardown or a software restart in the emulator as
this gap unless it reproduces with the gap closed (local emulator patch below) or on a device.

Local emulator patch that closes it (not in the reviewed commit): deliver RX frames only while
the driver has `DMA_IN_STATUS` (MAC offset 0x84) bit 31 set (it sets it while RX runs and writes
0 when Wi-Fi stops), and reset the MAC model when CPU 0 takes a software reset, as
`esp_restart_noos()`'s `WIFIMAC_RST` does on the chip.

Results on 2026-12-04 (X4 Pro, scratch seed-e2e state with a wrong password, e2e kit):

| Firmware | Emulator | settings-stress | Failed sign-in, then 3 Settings cycles (x3) |
|---|---|---|---|
| build 1025 | reviewed commit | panic in the `after-wifi-scan` block (`reset-or-panic`, 4th Wi-Fi scan cycle) | not run |
| this branch | reviewed commit | panic in the `after-wifi-scan` block (`reset-or-panic`, plus an emulator reboot hang) | 2 of 3 crashed (Guru `LoadProhibited`; one `CORRUPT HEAP` in `~SettingsActivity()`) |
| this branch | local Wi-Fi patch | all 20 cycles: no panic, no corrupt heap in 21 heap walks; reported `reset` only for the 5 intentional sign-in restarts (`rst:0xc`) | 3 of 3 clean |



The fidelity analysis above is imported from `fix/011-settings-crash`
(`d09338b0`) into the runner's design document; its code and fixtures were not
merged. The source patch contained diagnostic printf calls and an environment
switch disabling the fix. The reviewed local version keeps both functional
corrections, removes that instrumentation/bypass, and puts the reset function
prototype in the existing header. It is stored outside this repository:

- `~/booksync-review/toolchains/eink-qemu-wifi-rx-reset.patch`
- `~/booksync-review/toolchains/eink-qemu-wifi-rx-reset.txt`
- Original worker diff retained as `eink-qemu-wifi-rx-worker-original.diff` there.

Wi-Fi patch SHA-256:
`fa4cfa4d9d9189784086c84443dc96487c954340ff86d2792e2b58bc0f91986c`.
Combined tracked diff with the watchdog patch:
`ac90924a3fdef9c0561ca8f63a3ea690201b3dd0318448097129c306655837e7`.
Setup was run against the main checkout and verified/rebuilt this combination.
No patch or emulator change is pushed upstream or embedded in firmware.
CPU0 reset approximates WIFIMAC_RST; the full MAC clock/reset register matrix
remains unmodeled. Hardware retains separate validation requirements.

## Settings stress scenario and narrow exception handling

`tools/emu-loop run settings-stress firmware.bin --state SYNTHETIC_STATE`
runs the crash worker's `xteink/test/emu/settings-stress.steps`: five cycles
each with Wi-Fi never started, after scan, connected, and after a failed sign-in.
It requires a `test-only` state targeting the synthetic local NAT server, never
the user's account. Provision with `seed-e2e`, set a deliberately wrong test
password on the copied card, and run a dedicated fault proxy against the test
kit. Tailscale remains off. The runner requires all 20 named cycle heap walks,
the completion marker and five authorized Auth-exit resets, as well as the
usual heap/corruption/panic/error assertions. Coordinates in this supplied step
file are specific to this firmware's English X4 Pro Settings layout; waits check
screen/log markers after transitions. Other screen layouts need a revised
verified scenario; step delivery alone is not success.

BookOrbit Auth exits intentionally call `silentRestart()` if Wi-Fi was started
(pinned `src/activities/settings/BookOrbitAuthActivity.cpp:85`). The debug-only
`Exiting activity: BookOrbitAuth` line is absent from release binaries. Release
runs therefore require the INFO-level Auth screen marker plus either an actual
recorded Auth Back action (the supplied script's `bookorbit-auth-exit` mark followed
by a successful Back touch), or the next boot's specific `silentReboot=1
silentTarget=0` Home marker. The initial runs used the original worker script;
its successful Back touch immediately followed by `timeout:180` is retained as
an equivalent legacy intent marker. The debug exit marker remains supported
when present. Authorization is consumed once; another activity or panic clears
it. A bare `rst:0xc` still fails. Full refresh restart authorization is separate.

The worker's patched stress report retained nine non-IMU ERR lines only as generic
`[ERR]`, so their original payloads cannot be reconstructed from that report.
Related private sign-in recordings identify the exact warning
`WiFi reset before begin failed; continuing with explicit begin`. Its source is
pinned `WifiSelectionActivity.cpp:710`: it calls `WiFi.disconnect(true,true)`
before an explicit begin and continues if that reset fails. Installed Arduino
`libraries/WiFi/src/STA.cpp:537` returns false for a failed disconnect or an
already-stopped station/config clear. That warning alone does not establish
failed connectivity. The new recorder retains this exact static warning and a
credential-free `station-connected` marker to review the full new stress run.
Only `settings-stress` can allowlist it, and only if the same attempt then
connects; another attempt/reset or end of scenario without recovery fails.
Every other ERR remains a failure. Negative authentication responses themselves
are expected in this wrong-password test; network/server failures are not
allowlisted. The source's noisy ERR severity remains unchanged in firmware.


Patched-emulator 1025 Full refresh, fresh signed-in copy:

| Measurement | Result |
|---|---|
| State | `~/booksync-review/emu-runs/wifi-fixed-20261204-234700/` |
| Report | `~/booksync-review/emu/reports/20261204-234701-79000-x4pro-full-refresh/` |
| Verdict | **FAIL: progress stalled at 15%**, plus both internal heap floors |
| Catalog phases observed | 0 (manifest), 1 (manifest index), 2 (lists) |
| Firmware terminal | None; saved state still `Running` when the 60-guest-second progress gate stopped it |
| Elapsed | **759.083 host seconds / 350.101 guest scenario seconds** |
| Firmware `[MEM]` minimum / smallest largest block | **3820 / 7156 B** |
| Independent heap walks | **3860 / 2540 B**, 108 walks, no detected corrupt heap |
| Aggregate minimum / smallest largest block | **3820 / 2540 B** |
| Storage timeout | Not observed before the progress gate stopped the run |
| Physical comparison | The 15% stall persists; heap fell **below** both 4080 B and 9716 B. The exact historical 9716 B largest-block value was not sampled in this run. |
| Panics / decoded frames / emulator reboot hangs | **0 / 0 / 0** |
| Resets | Cold boot, USB-sleep wake and explicitly requested network restart only |

This run used the same 1025 binary, copied signed-in baseline, synthetic AP
provisioning, BookOrbit Home adaptation, current RTC and accurate non-Turbo
peripherals. The MAC patch closes the documented stale-RX-ring corruption path;
the low internal heap and catalog-phase progress failure remain with it closed.
The precise cause of the catalog stall is still unproven, and these results do
not establish why the physical device hit its SD-storage deadline. No firmware
was edited, no failing catalog run was retried into green, and both snapshot
image hashes verified unchanged after the run. No screenshots were captured.


Settings-stress evidence on the same patched native build (completed 2026-12-05):

| Binary | Verdict | Internal min / largest | Host / guest seconds | Cycles / heap walks / Auth resets |
|---|---|---|---|---|
| `dl/crash011/firmware-x4-pro-crash011.bin` | **PASS** | **75504 / 42996 B** | **1882.114 / 709.449** | **20 / 21 / 5** |
| 1025 | **PASS** | **70744 / 38900 B** | **1901.681 / 712.052** | **20 / 21 / 5** |

Reports under `~/booksync-review/emu/reports/`:

- `20261204-234915-506000-x4pro-settings-stress/` (crash011)
- `20261204-234916-625000-x4pro-settings-stress/` (1025)

Both used independent fresh synthetic cards under
`emu-runs/settings-stress-20261204-234850/`, an isolated fault proxy and the local
e2e server. The proxy recorded exactly ten auth responses, all HTTP 401, across
the ten attempted wrong-password sign-ins. Both runs have zero panics, zero
corrupt-heap findings, zero reboot hangs and no unexpected reset. All seven boot
IMU errors per run are the already documented missing modeled sensor.

Each replay recorded **eight** non-IMU ERRs, all the exact reset-before-begin
warning; each has later positive Wi-Fi connection evidence. No other error was
excused. The worker's historical nine generic ERR payloads remain unavailable:
these new runs establish the recovered warning class, rather than retroactively
allowlisting arbitrary historical ERRs. Their count can vary with driver state.
A reset warning without subsequent recovery remains a failure.

The first classifier verdicts from these two runs were FAIL because the
recorder had selected a debug-only Auth-exit marker and had discarded the Wi-Fi
connection prose. **No firmware test was retried.** During the same emulation,
the actual action timeline, sanitized console and numeric-only projections of
all heap walks were retained in each private `<binary>-evidence/` directory.
The pre-redaction private trace had also retained all ten Wi-Fi status polls per
run with code 3 (`WL_CONNECTED`). Matching those polls to their exact firmware
timestamps recovers connection evidence without a server/SSID/account string.
The current parser re-evaluated that same evidence, required the five actual
Auth Back actions and all twenty cycle walks, and produced PASS. Both original
classifier results are preserved as `pre-recorder-review-result.json`, and the
corrected result records this provenance. These are recorder corrections, not
retries of firmware failures into green.

Future captures preserve the specific Wi-Fi poll marker directly and version
the private trace. Generic `status=3` is accepted only from legacy stress traces;
new traces must explicitly identify a Wi-Fi connection event. The Auth step file
now marks the Back action explicitly. Tests cover wrong/missing silent-boot
markers, bare resets, recorded Back actions, unresolved Wi-Fi warnings, timestamp
matching, patch idempotence/tampering and refusal to stress a real-server state.
Twenty focused runner checks and four focused local watchdog checks pass.
No new dependencies or Homebrew changes were needed. No firmware code changed.
X3 Wi-Fi/software-reset stress is not covered by this X4 Pro scenario.


## Independent signed-in clones

`tools/emu-loop clone 1` creates `~/booksync-review/emu-runs/clone-1/x4pro/`
from the immutable `emu/snapshots/x4pro/signed-in/{flash.bin,sd.img}` pair.
The X4 Pro snapshot is the only supplied signed-in baseline; the provisioning
firmware code also builds for X4 Classic and X3. Android is unchanged because
this is emulator test tooling, not an account setting or sign-in UI.

Create a Tailscale auth key in the admin console: **Reusable**, **Ephemeral**,
**Pre-approved**, **no tag**. Save only the key in
`~/booksync-review/emu/private/ts-authkey`, owned by your account and mode 0600.
Use a private editor; do not put the key in a shell command, argument or history.
The runner opens it without following symlinks and checks the opened file's
owner, exact permissions and regular-file type before reading it. Missing or
unsafe files fail before any state is copied. The credential travels only in
memory into the intended copied flash, never a sidecar or subprocess argument.

The NVS v2 editor preserves positions and unrelated bytes. It scrubs only
`microlink/{machine_pri,machine_pub,wg_private,wg_public}`, leaving discovery
keys and other NVS data intact. It provisions `tailnet/auth_key`,
`tailnet/device_name` (the clone number) and a fresh `tailnet/reader_id`.
The SD image is copied verbatim: BookSync sign-in stays intact. Reader identity
uses the NVS override rather than changing eFuse, which would break decoding of
the copied credentials. Firmware without the provisioning support must not be
used for clone runs.

Firmware passes the optional key and name to MicroLink; absent values keep the
normal interactive behavior. On CONNECTED it erases and commits `auth_key` from
NVS, retrying a failed erase/commit. MicroLink retains the runtime buffer for
renewal until reboot. ESP-IDF NVS erase is logical deletion; flash wear leveling
does not promise forensic erasure of stale cells. The copied images are private
credentials and must stay under the private emulator-run directory.

Create distinct numbered clones, then run them concurrently with matching
provisioning-enabled firmware and its partition table:

```sh
for n in 1 2 3; do tools/emu-loop clone "$n"; done
for n in 1 2 3; do
  tools/emu-loop run full-refresh firmware.bin \
    --state "$HOME/booksync-review/emu-runs/clone-$n" \
    --emulator-wifi --bookorbit-home --parser ../device-loop/tools/device-loop &
done
wait
```

An existing clone is never overwritten. A per-state lock prevents simultaneous
writes; shared private identity locks also exclude copied states with the same
node credentials or reader override. Distinct clones can proceed together.
Original signed-in copies remain exclusive even when stored in different state
directories. Locks never print identity material or their hashes.

Local tests cover absent/unsafe key refusal, synthetic clone creation, credential
preservation, exact unaffected NVS bytes, changed reader identity, wiped keys,
and same-identity exclusion versus distinct-clone concurrency. They do not prove
real tailnet registration or live server behavior. Headscale conformance must
use already-installed images only; never pull images for that optional check.
