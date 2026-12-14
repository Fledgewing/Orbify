# Emulated release tests

Status: **stages 0-3 built**, following §7; stages 4-5 not started.
Stage 3 runs real Android processes on an emulator (2026-11-28). §8 says what was
built and where it differs from the plan. This is test infrastructure, not a feature, so it has no
ROADMAP row.

**Outcome.** Before each release, a CI stage runs the device scenarios that are tested by hand
today. It runs on both platforms and against a BookOrbit server with scripted faults. It leaves
real hardware with a short, named list of what only hardware can show. It is a release gate: it
runs on a release or on demand, never on every push. The push CI (`android.yml`, `xteink.yml`'s
host tests) stays as it is.

Pins used below: BookOrbit `v3.9.0` `c1dd6b4` (image `ghcr.io/bookorbit/bookorbit:3.9.0` exists);
CrossInk-Bookorbit `v2.0.0+bookorbit.1-rc3` `87e2e19`; KOReader `v2026.07.1` `9192014`
(`tools/upstreams.lock`).

## 1. What broke in hand testing, and where it lives

| # | Scenario | Platform | Where the bug or rule is |
|---|---|---|---|
| A1 | Home's first paint flashes Download, then Resume | Android | [write-through-cache](write-through-cache.md) "first paint" (l.116); PR #10 item 4 |
| A2 | Full refresh progress and the offline mirror: retry, resume, pages of 50 and 25 | Android | write-through-cache "No answer (v0.11.2)"; `cache/cases.json` `mirror.retry`, `mirror.small_pages` |
| A3 | Offline list paging (`Cache.slice`) | Android | write-through-cache "Pages" |
| A4 | Covers don't blank (no `evictCachedCovers`; ETag 304) | Android | write-through-cache "Refresh and Full refresh", "Cover version" |
| A5 | A changed copy is replaced only when the book isn't open | Android | [keep-copies-current](keep-copies-current.md) "When" |
| A6 | Nothing shows while reading (`reading()`, `bookorbitOverBook`) | Android | [reading-gate](reading-gate.md) "The gate"; PR #10 item 1 |
| A7 | Update flow: install-session states; KOReader restart rules | Android | `UpdateSession` (`Logic.kt:260`), `Installers.kt:126`; reading-gate "Restarts after an update" |
| A8 | Storage limit with LRU eviction | Android | write-through-cache "Storage limit (v0.11.2)"; `cases.json` `storage` |
| X1 | A power press wakes the reader during the sleep sync | Xteink | sleep-sync watcher (`core/SleepSyncDeadline.h`) |
| X2 | Sleep-sync time budget (240 s, then a forced sleep) | Xteink | sleep-sync budget, `core/SleepSyncDeadline.h` |
| X3 | Heap starvation: mirror + Tailscale + TLS | Xteink | session lending and `orbify/HeapFloor.h` |
| X4 | DNS `udp_remove` core-lock panic | Xteink | commit `9db15e3`, `tailnet/shim/TailnetLwipLock.c` |
| X5 | Mirror URL building (the `\x1f` separator turned into a space gave a 400) | Xteink | `core/Mirror` `Plan::add` |
| X6 | Copy refresh (match check `LOW_MEMORY`, replace in place, carry-over) | Xteink | `orbify/CopyRefresh`, session lending |
| X7 | End-of-Book page layout and gestures | Xteink | `orbify/EndPageActivity`, `core/EndPageLayout` |
| X8 | The catalog's ⟳ feedback | Xteink | patch 0035 M5-M7 |
| X9 | Cover fetch under a heap floor | Xteink | `orbify/HeapFloor.h`, Home cover floor |
| X10 | OTA download and boot | Xteink | patch 0030; `ota_release_pick_test.cpp` |

## 2. What already exists (reuse first)

- **Plugin flows on a fake KOReader.** `android/koreader/test/test_flows.lua` (4,294 lines) loads the
  whole plugin against stand-ins for KOReader, JNI and the BookOrbit plugin, on a fake clock. Its
  own header says it "proves nothing about the device" (l.1-4). It is the right layer for A2, A3,
  A6, A8 logic, and already covers each v0.11.2 fix (PR #10 "Tests").
- **Companion pure logic.** `UpdateSession` is pure and tested (`UpdateSessionTest`, `LogicTest`).
  The Android parts (`Updater.sessionAlive` → `packageInstaller.getSessionInfo`,
  `Installers.onSessionStatus`) have no test.
- **Xteink pure logic and a render path.** `xteink/test/run-host-tests.sh` builds `orbify/core`
  against ArduinoJson and runs the shared tables (`orbify_test …`, l.44-59). The End-of-Book PNGs come
  from `eob_render.cpp`, which draws `core/EndPageLayout`'s ops with FreeType from CrossInk's font
  sources and checks the touch rules (l.60-72). CI uploads them as `eob-page-*` (`xteink.yml:254`).
  `lwip_lock_test.c` checks the `dns_clear_cache` wrapper against stand-in lwIP headers (l.74-76).
- **Upstream already has a desktop simulator and an end-to-end harness against a real BookOrbit.**
  This is the main finding:
  - CrossInk-Bookorbit (a CrossPoint fork) builds `[env:simulator]`, `simulator-X3`,
    `x4-pro-simulator` and `x4-classic-simulator` at rc3 (`platformio.ini:381-445`). They link
    `uxjulia/crossink-simulator`, pinned at `e9879b6` (l.365), an SDL2 host build of the firmware.
  - **Input and screenshots.** The simulator has scripted input:
    `CROSSPOINT_SIM_INPUT_SCRIPT='900:DOWN;…;3000:QUIT'`, with buttons, `POWER`, `SLEEP`, `HOME`,
    X4 Pro `TAP`/`SWIPE`, and `…_AFTER_WAKE` / `…_AFTER_REBOOT` scripts for the processes it
    re-execs. Screenshots are BMPs (`CROSSPOINT_SIM_SCREENSHOTS`).
  - **Network.** Host-backed HTTP goes through `curl`, or with `CROSSPOINT_SIM_USE_SDK_HTTP=1`
    the SDK's real HTTP and resumable download run over OpenSSL. `CROSSINK_SIM_HTTP_MOCK_ROOT`
    serves fixtures.
  - **Stack checks.** A task stack-budget check is available (simulator README, "Automated QA and
    screenshots", "Notes", "Checking task stack budgets").
  - **The harness.** `test/integration/` runs that simulator against the official BookOrbit image
    plus Postgres in Docker Compose. `seed/seed.py` sets up the user, the KOReader credentials and
    the library, and plays a "synthetic device". `harness/run_scenarios.py` gives each scenario
    its own SD directory, runs the binary with `SDL_VIDEODRIVER=dummy`, and asserts on the SD
    tree and the server API. It has ~35 scenarios at rc3. Several are ours almost verbatim:
    - `sleep_sync_cancel`: "A Power press during the sleep sync cancels it and boots the device
      the way a power-button wake does";
    - `outdated_copy_holds_changes` and `book_update_offer`: the server writes metadata into the
      file;
    - `book_update_carries_state`;
    - `catalog_deep_listing`.
  - **Measured cost.** Upstream's `integration` job, on recent successful runs, took 22-24 min.
    Of that, the simulator build took 3 min 9 s, server start 29 s, seeding 26 s, and the
    scenarios 18 min 45 s (job steps of run 2026-11-22 21:58 UTC).
  - **Flakiness.** Of the last 20 `main` pushes, 11 failed. 5 of the 6 failures sampled failed in
    "Build the simulator", not in a scenario. The simulator was fetched unpinned at the time; the
    README says this is where "an upstream simulator change shows first". rc3 pins it.
- **The overlay already guards for the simulator, but doesn't build there.**
  - Patches 0004, 0020-0024, 0027 and 0036 carry `#ifdef SIMULATOR` blocks.
  - The BookSync switches are set only by `tailnet_build.py`, for `SWITCH_ENVS = ("default",
    "x4-pro", "x4-classic")` (l.63, l.213-230). `overlay/platformio.local.ini` hooks only those
    three envs, and the headers default every `CROSSINK_TAILNET_ORBIFY_*` to 0 (patches 0029,
    0035). So **a simulator build today has no BookSync features**.
  - `BookOrbitSyncClient::orbifyRequest` returns `-1` under `SIMULATOR` (patch 0027 l.113). That
    is the finish queue's writes, and only those: the mirror and the copy refresh use the catalog
    client's own fetches, which upstream's scenarios already run in the simulator.

## 3. Android: the options

### 3.1 Option A-E: Android emulator (AVD) in Actions, real KOReader APK + companion

- **Runner.** Standard Linux runners have KVM. Since 2024-04-02, 2-vCPU GitHub-hosted Linux runners
  get hardware-accelerated Android virtualization; enable it with a udev rule
  ([changelog](https://github.blog/changelog/2024-04-02-github-actions-hardware-accelerated-android-virtualization-now-available/)).
  `ReactiveCircus/android-emulator-runner` recommends `ubuntu-latest` over macOS and caches an AVD
  snapshot ([README](https://github.com/ReactiveCircus/android-emulator-runner)). BookSync is public,
  so standard-runner minutes cost nothing
  ([billing](https://docs.github.com/en/billing/managing-billing-for-your-products/managing-billing-for-github-actions/about-billing-for-github-actions)).
- **KOReader on x86.** KOReader v2026.07.1 ships `koreader-android-x86-…apk` beside arm and arm64
  (release assets; `InstallLogicTest` already picks it for an `x86_64, x86` ABI list). Use an
  API 30 `google_apis` x86_64 image: it runs 32-bit x86, and it can translate ARM in-process as a
  fallback ([Android Developers, 2020-03](https://android-developers.googleblog.com/2020/03/run-arm-apps-on-android-emulator.html)).
  The companion targets SDK 28 and installs as is.
- **Driving the UI.** KOReader draws its own widgets into one surface: UiAutomator sees no tree,
  only coordinates. So the driver lives inside KOReader: a test-only plugin, `orbit-e2e.koplugin`
  (never packaged), pushed with `adb push` next to `orbit.koplugin`. It:
  - reads a scenario script;
  - sends KOReader events (open BookOrbit Home, hold ⟳, open a book, close it, suspend);
  - writes one JSONL line per BookSync log event and per paint of an BookSync widget;
  - takes screenshots with KOReader's own `Screen:shot` (`frontend/ui/widget/screenshoter.lua:63`).

  `adb shell screencap` is the cross-check. System UI (the package installer's prompt) is
  accessible, so UiAutomator drives that.
- **What only the AVD shows.**
  - Real Android process rules. The `subprocess_no_result` bug (JNI called in a forked child,
    write-through-cache l.142) cannot happen off Android.
  - Real broadcasts between the plugin and the companion (`android/docs/INTERFACE.md`).
  - Real `PackageInstaller` sessions.
  - Lifecycle: screen off (`input keyevent KEYCODE_SLEEP`) and KOReader in the background, which
    the restart rules (A7) turn on.
  - Wi-Fi off (`svc wifi disable`) for the offline cases.
- **Flakiness.** Emulator boot is the known flaky step; snapshot caching and a boot-completed wait
  are standard. KOReader's first start asks for storage access. Grant it with `appops`, or pre-seed
  its settings before the first launch. That is a fixed setup step, not a per-test risk. Pixel
  diffs are flaky; JSONL assertions are not. So screenshots are artifacts for review and never
  compared.
- **Cost (estimate).**
  - Emulator start from a cached snapshot: 1-3 min.
  - APK installs: under 1 min.
  - 15-20 scenarios at 20-60 s each.
  - Job total: about 20-30 min, free on this public repo.

### 3.2 Option A-D: KOReader's Linux desktop build, headless

- **The build and its knobs.** KOReader publishes `koreader-linux-x86_64-….tar.xz` and an AppImage
  (release assets). Its SDL device reads emulation knobs: `EMULATE_READER_VIEWPORT`,
  `DISABLE_TOUCH`, `EMULATE_READER_FORCE_PORTRAIT` (`frontend/device/sdl/device.lua:173-184`).
  Under `xvfb-run` it is a normal process; the same `orbit-e2e.koplugin` drives it and calls
  `Screen:shot`.
- **The catch.** BookSync refuses to load off Android: `ko/base.lua:16` (`if not Device:isAndroid()
  then … INACTIVE`). A desktop run needs a test-only preload that:
  - reports Android;
  - supplies the `android` module and JNI from `test_flows.lua`'s fakes (wifi, foreground, screen,
    broadcasts).

  That is a moderate shim, and it makes the desktop run a mix: the real KOReader widget stack,
  catalog, BookOrbit plugin and cache, with fake Android.
- **What it shows that `test_flows.lua` can't.**
  - The real window stack. The A6 bug was `reading()` misreading what was on top: a BookOrbit
    pill or a KOReader message over Home.
  - The real BookOrbit plugin's catalog code paths: its child processes, `refreshCurrent`, the
    cover queue.
  - Real paging against a real server.
  - The real paint order (A1).
- **What it misses.** Everything in 3.1's "only the AVD" list.
- **Cost (estimate).** About 8-12 min: no emulator boot; KOReader starts in seconds.

### 3.3 Faking the companion's install-session states

Yes, at two levels.

1. **JVM, deterministic, every state.** Add Robolectric to the companion's unit tests.
   `ShadowPackageInstaller` creates sessions, answers `getSessionInfo`, and can fail one
   (`setSessionFails(int)`; Robolectric 4.x
   [javadoc](https://robolectric.org/javadoc/4.16/org/robolectric/shadows/ShadowPackageInstaller.html)).
   `onSessionStatus` takes a plain `Intent`, so a test sends it each status with its message:
   - `STATUS_PENDING_USER_ACTION`;
   - `STATUS_SUCCESS`;
   - `STATUS_FAILURE_ABORTED` (3) with `INSTALL_FAILED_ABORTED`;
   - a session that disappears;
   - a stale session (`STALE_MS`).

   This covers the M8C case: three taps while Play Protect held the first session. The tap → phase
   → status-line chain runs through `Updater` itself, not only `UpdateSession`. These tests run on
   every push with the rest of `testDebugUnitTest`. That is the cheapest place to catch A7's
   regressions.
2. **AVD, real installer, the happy and cancel paths.** The test serves a newer signed debug APK
   from the fake releases feed. The companion commits a session, and UiAutomator either
   confirms the system prompt (→ SUCCESS, KOReader restart rules) or cancels it (→ "Android
   cancelled the install; tap to try again"). The Play Protect hold-up itself can't be reproduced
   on an emulator; level 1 covers its effect.

### 3.4 Android: what each option catches

| | `test_flows` today | A-D desktop | A-E AVD | JVM Robolectric |
|---|---|---|---|---|
| A1 first-paint flash | logic | **yes** (paint log) | **yes** | - |
| A2 Full refresh, retry, resume, 50/25 | logic | **yes** (fault proxy) | **yes**, plus real network loss | - |
| A3 offline paging | logic | **yes** | **yes** (Wi-Fi really off) | - |
| A4 covers don't blank | partly | **yes** (real `refreshCurrent`, real files, 304s) | **yes** | - |
| A5 replace only when not open | logic | **yes** | **yes** | - |
| A6 reading gate | logic | **yes** (real stack) | **yes**, plus companion notifications | `ReadingGuardTest` |
| A7 install sessions | - | - | real prompt, confirm and cancel | **all states** |
| A7 restart rules | `RestartPlan` | in-KOReader parts | **yes** (screen off, background, relaunch) | `LogicTest` |
| A8 storage limit LRU | logic | **yes** (real files, small limit) | **yes** | - |
| JNI-in-child class (`subprocess_no_result`) | no | no | **yes** | - |

## 4. Xteink: the options

### 4.1 Option X-Q: Espressif's QEMU fork

Espressif's QEMU supports ESP32, **ESP32-S3** and **ESP32-C3**. From its feature table
([esp-toolchain-docs/qemu](https://github.com/espressif/esp-toolchain-docs/blob/main/qemu/README.md)):

| Feature | ESP32-S3 | ESP32-C3 |
|---|---|---|
| PSRAM (QPI/OPI) | yes | n/a |
| SD/MMC | no | n/a |
| Ethernet (OpenCores, emulation-only) | yes | yes |
| Wi-Fi | **no** | **no** |
| RGB framebuffer (emulation-only) | yes | yes |
| GP SPI | **no** | **no** |
| GPIO matrix / IOMUX | **no** | **no** |
| UART, timers, eFuse, flash encryption | yes | yes |

What follows for these readers:
- The X4/X3 e-paper panel and the SD card are on SPI. QEMU has no GP SPI, so neither works, and
  the real firmware would stall at display or card init.
- With no GPIO matrix, there are no buttons.
- With no Wi-Fi, the WiFi-tier and RX-buffer behaviour behind X3 slow OTA downloads (patch 0030
  O3) is absent. MicroLink's Wi-Fi bring-up is absent too.

So QEMU can't run the reader. It could run a **purpose-built ESP-IDF test app** on openeth: lwIP,
MicroLink, mbedTLS/wolfSSL, the `dns_clear_cache` wrapper and an HTTPS fetch loop. Built with
lwIP's core-locking assertions on, that app would be the only emulated place where a real lwIP
`udp_remove` called off `tcpip_thread` asserts (X4). It would also give real ESP-IDF heap numbers
for TLS plus a DERP session, minus the Wi-Fi driver's buffers, which on the device are what leaves
~30 KB free (the shared-heap analysis in XTEINK-BUILD-NOTES.md). That makes it a spike with a narrow payoff (stage 4, optional).

### 4.2 Option X-S: the upstream CrossInk/CrossPoint simulator

Section 2 described it. It is an SDL host build of the whole firmware: activities, renderer,
fonts, storage on a host directory, the BookOrbit sync and catalog clients over host HTTP, sleep
and wake as process re-exec, `ESP.restart()` as re-exec, and desktop threads for tasks.

To run BookSync in it:
1. Add simulator envs to `overlay/platformio.local.ini` (`x4-pro-simulator`,
   `x4-classic-simulator`, `simulator-X3`) with a `sim` mode in `tailnet_build.py`. That mode sets
   the BookSync switches from the matching reader column and builds no MicroLink. Tailscale is not
   in the simulator; the fake server is reachable directly.
2. Route `orbifyRequest` under `SIMULATOR` through the same host HTTP shim the sync client uses,
   instead of `return -1`.
3. Add a **scripted heap** to the simulator side of `orbify/HeapFloor`. Under `SIMULATOR`, free and
   largest-block values come from a timeline (`ORBIFY_SIM_HEAP="0:120000/60000;30000:20000/14000"`),
   so the floors' decisions run. These are the decisions: wait, stop a transfer, resume its
   `.part` next sleep, skip a cover decode without a 54 KB block.
4. Write BookSync scenarios into a copy of upstream's harness pattern, under `xteink/test/e2e/`. They
   reuse `seed.py`, the compose file and the runner by pinning upstream's files at the CrossInk pin;
   our scenarios live in our repo.

What it can and can't show:
- **Timing.** The simulator runs in real time. Scenarios that are about *a step that doesn't check
  for a press*, or *a budget that isn't enforced*, reproduce exactly: the fault proxy stalls a reply
  for 90 s and the input script presses `POWER` at 10 s. The sleep-sync wake/budget bug (one step blocked 82 s)
  is that shape.
- **Reader refresh work.** `full_refresh_while_reading` gates on three completed page
  renders and zero catalog transport operations outside the `orb_catalog` task. Simulator
  task receipts must match both the worker's operation count and the fault proxy's requests.
  SDL `millis()` uses the host steady clock ([simulator `src/Arduino.h:18–21` at
  `e9879b6`](https://github.com/uxjulia/crossink-simulator/blob/e9879b6d9c5f98f9db57c8c4c2dfee573f1585e8/src/Arduino.h#L18-L21)):
  page/loop spans remain diagnostic logs, not a
  100 ms ESP32 latency measurement. Device latency still needs device testing; this gate
  proves background-work ownership rather than a host scheduling deadline.
- **Heap.** The simulator can't show real heap or fragmentation: its README says neither the shims
  nor native TLS are "evidence of wolfSSL heap use or ESP32 certificate behavior".

### 4.3 Option X-H: host build of the overlay logic against a fake HAL, rendering to PNG

This exists: `orbify/core` and the host tests, plus `eob_render`. Two ways to extend it:
- **More renderers.** Render the catalog header ⟳ and stamp states, and the Full refresh progress
  line, to PNG the same way. That means pulling their layout into `core/` as `EndPageLayout` was.
- **More shared tables.** Every Mirror request kind through add, serialize, parse and decode, which
  the mirror URL fix already adds.

It is fast (seconds) and exact for logic and layout. It can't show flows across activities, the
real sync's ordering, input handling in the real activity (0032 P4: input falling through to page
turns), or anything on the network.

### 4.4 Xteink: what each option catches

| | X-H host (today + renders) | X-S simulator + fault proxy | X-Q QEMU test app | Only a device |
|---|---|---|---|---|
| X1 power press during sleep sync | `SleepSyncDeadline` rules | **yes**: stalled step + `POWER` | - | the watcher's real-task restart timing |
| X2 time budget | rules | **yes**: 240 s budget with proxy stalls (one slow scenario) | - | - |
| X3 heap starvation | floor rules | floor **decisions** (scripted heap) | partial: real TLS heap, no Wi-Fi | **the real numbers** (`esp-aes: Failed to allocate`) |
| X4 DNS / `udp_remove` lock | wrapper rule (`lwip_lock_test`) | no (no lwIP) | **yes**, with core-lock asserts | the race with real STUN timing |
| X5 mirror URL building | **yes** (round trip) | **yes**: the real server answers 400 to a bad query | - | - |
| X6 copy refresh | queue and hash rules | **yes**: the real server rewrites the file (upstream's `book_update_offer` pattern); `BookUpdateMigration` carry-over, which isn't host-tested today | - | `LOW_MEMORY` on a second TLS session |
| X7 EOB layout and gestures | layout and touch rules + PNGs | **yes**: real activity input (`TAP`, `SWIPE`, Home swipe, stale tap), screenshots, fonts registered by the End-of-Book activity | - | e-ink refresh and ghosting |
| X8 ⟳ feedback | stamp text | **yes**: tap, hold, offline "Couldn't connect", screenshots | - | - |
| X9 cover under heap floor | `planCover` | decision via scripted heap; 304/200 via the real server | - | a real 54 KB block |
| X10 OTA | release pick, retry | the check UI against a mocked feed (`CROSSINK_SIM_HTTP_MOCK_ROOT`); the simulator stubs the flash itself | - | **download, flash, boot, rollback** |

## 5. The BookOrbit side: a fake server or the real one

**Recommendation: the real BookOrbit 3.9.0 in Docker, seeded, behind a small scripted fault proxy.**
Recorded fixtures stay for the host tests (`shared/fixtures/`).

- **Real server.** Upstream's harness already does this (`ghcr.io/bookorbit/bookorbit` + `pgvector/pgvector:pg18`,
  `docker compose up --wait` in 29 s, seed in 26 s). We pin `:3.9.0` by digest, not `latest` as upstream
  does. Several of our bugs exist only because of real server behaviour that a replay would have to
  re-implement and would get wrong:
  - a metadata write changes the file hash ([server contract](../server-contract.md#a-metadata-write-changes-the-file-hash));
  - `match-check` records unknown hashes;
  - `generatedAt` and Discover change on every reply;
  - ETag/304 on thumbnails;
  - a query the server rejects with 400 (X5).

  A replay server would have passed X5.
- **Fault proxy** (`tools/e2e/bofault`, one small Go or Python file). It sits between the devices
  and the server, and a scenario file gives it rules matched on method, path and query:
  - `delay` (slow replies; X2 stalls);
  - `status` (400, 500);
  - `timeout` (accept, never answer: A2's retry, then pages of 50 and 25);
  - `drop` (offline mid-run);
  - `once`/`after N` counters.

  It logs every request as JSONL, so a scenario can assert, for example, "the second try asked
  `limit=50`". Offline as a whole is the device's own switch (`svc wifi disable`; for the
  simulator, the proxy refuses connections).
- **Changed hashes.** Use the server's own metadata write through its API, as upstream's
  `outdated_copy_holds_changes` does. That covers A5 and X6.
- **Both devices share it.** The AVD reaches the host at `10.0.2.2`; the desktop KOReader and the
  simulator reach `127.0.0.1`. The same seed and the same proxy serve every job.
- **Why not a pure replay.**
  - It is quicker to start (no Postgres), but every behaviour above must be hand-written and
    re-checked at each BookOrbit pin.
  - The weekly `plugin-compat.yml` already follows BookOrbit's plugin; a real server follows its
    API for free.
  - Recorded replies stay the input of host tests, where speed matters.

## 6. Recommendation

### 6.1 Stages

| Stage | What to build | Covers | Effort (AI speed) | CI time per run |
|---|---|---|---|---|
| **0. Server kit** | `tools/e2e/`: compose (BookOrbit 3.9.0 by digest + Postgres), seed adapted from upstream's `seed.py` (~100 generated EPUBs, covers on 9 in 10, two series, a want-to-read shelf), `bofault` proxy with JSONL log | shared by all | 2-3 h | ~1 min start + seed |
| **1. Xteink simulator** | sim envs in the overlay; `tailnet_build.py` sim mode; `orbifyRequest` over host HTTP; scripted heap in `HeapFloor`; `xteink/test/e2e/` runner and 12 scenarios (X1, X2, X5-X9, the X10 check UI), X4 Pro and X4 Classic profiles; screenshots uploaded | X1, X2, X5, X6, X7, X8, X10 (check), X3/X9 (decisions) | 5-7 h | ~3 min build per profile + ~8-12 min scenarios |
| **2. Companion JVM** | Robolectric; `Updater` and `Installers.onSessionStatus` tests for every session state | A7 (sessions), every push | 1-2 h | +1 min to `testDebugUnitTest` |
| **3. Android desktop** | `orbit-e2e.koplugin` driver (scenario script, JSONL, `Screen:shot`); Android preload shim reusing `test_flows.lua`'s fakes; KOReader linux-x86_64 v2026.07.1 + the BookOrbit plugin from the 3.9.0 pin; `xvfb-run`; 10 scenarios | A1-A6, A8 | 4-6 h | ~8-12 min |
| **4. Android AVD** | API 30 x86_64 AVD with a cached snapshot; KOReader x86 APK + debug companion; the same driver plugin; UiAutomator for the system installer; 8 scenarios focused on what only Android shows | A7 (real installer, restarts), A3/A6 with real Wi-Fi and lifecycle, the JNI-child class | 4-6 h | ~20-30 min |
| 5. (optional) QEMU network app | an ESP-IDF app on ESP32-S3 QEMU, openeth: MicroLink + lwIP core-lock asserts + TLS fetch loop | X4 class, TLS heap trend | 4-8 h, spike first | ~5 min |

Order: 0 → 1 and 2 in parallel → 3 → 4. Stage 1 first, because the Xteink list is longer and
its hand test is the slower one. Stage 3 before 4, because it covers most of the Android list at a
third of the CI time. Stage 4 then adds only the Android-only rows. Stage 5 waits until a second
lwIP-class bug shows up.

### 6.2 What still needs a real device

The device test becomes a short checklist that the stage's report prints, each with the serial or
logcat line to look for (the build notes' "Measurements needed on a device" already does this):

- **Xteink:**
  - real heap and fragmentation with Wi-Fi + Tailscale + TLS: X3, X9 numbers; no
    `esp-aes: Failed to allocate memory`;
  - the DNS lock race with real STUN timing (X4);
  - the Wi-Fi tier and download throughput (patch 0030);
  - **OTA flash, boot and rollback** (X10);
  - e-ink refresh, ghosting and touch feel (X7);
  - the power watcher's forced restart on real tasks (X1);
  - battery.
- **Android:**
  - vendor quirks (Meebook M8C launcher, Play Protect delays: A7);
  - e-ink refresh;
  - the real Tailscale app;
  - clicker buttons.

### 6.3 How it slots into releases

One reusable workflow, `.github/workflows/release-tests.yml` (`workflow_call` + `workflow_dispatch`,
input `platform: android | xteink | all`, `ref`, and optional simulator `profiles`):

From 0.12 the [source fingerprint policy](unified-version.md#selective-previews-and-promotion)
selects preview builds and allows matching passing receipts to satisfy this gate.
Component-test evidence alone never replaces the emulated gate. RC/stable always
rebuild with the new version, even when the gate is reused; cheap artifact checks
remain mandatory. Legacy releases and ordinary PR/push builds retain full checks.

- **Android** (`release.yml`): a `release-tests` job runs stages 3 and 4 on the tag, and
  `release` `needs` it.
  - A tag is never moved (AGENTS.md "Releases"), so a red after a tag push costs a version
    number. Therefore the cut runs `release-tests` by dispatch on the release commit first, then
    tags.
  - The gate on the tag stays as the backstop.
  - Stage 2 lives in `android.yml` with the other unit tests (every push), since it is seconds.
- **Xteink** (`xteink.yml`): the manual dispatch is how our own changes ship (README "When a release
  is made"). Add an `e2e` job after `build` that runs stage 1 against the same upstream tag and
  overlay, only when `needs.resolve.outputs.publish == 'true'`; `release` `needs` it.
  - The daily scheduled run publishes only for a new upstream tag. The same gate holds it, so a
    new upstream rc that breaks a scenario is not published.
  - Push and PR runs are unchanged.
- **Artifacts:** `e2e-<platform>-<version>` holds screenshots (PNG; the simulator's BMPs
  converted), the JSONL event and proxy logs, and the device checklist.

## 7. Decisions

| # | Decision | Door | Recommendation |
|---|---|---|---|
| D1 | Xteink emulation: upstream simulator vs QEMU vs host-only | two-way | **Simulator** for flows, **host** for logic and renders, QEMU only as stage 5 |
| D2 | Our scenarios: in our repo vs added to upstream's harness | two-way | **Ours** (`xteink/test/e2e/`), reusing upstream's seed and compose files at the CrossInk pin |
| D3 | Sending simulator, HAL or harness fixes upstream (CrossInk-Bookorbit, crossink-simulator) | **one-way** (public, someone else's repo) | **Never** (the maintainer's rule, AGENTS.md "Upstream projects"): every fix stays in BookSync, as an overlay patch or a build-time edit of the fetched package |
| D4 | Server: real BookOrbit 3.9.0 + fault proxy vs replay | two-way | **Real + proxy**; recorded fixtures stay for host tests |
| D5 | Image pin: `:3.9.0` by digest vs `latest` | two-way | **Digest**, re-pinned with `tools/upstreams pin bookorbit` |
| D6 | Android: desktop vs AVD | two-way | **Both**: desktop first (stage 3), AVD for the Android-only rows (stage 4) |
| D7 | UI driver: in-KOReader plugin vs coordinate taps | two-way | **`orbit-e2e.koplugin`**, never packaged (`package.sh` zips only `orbit.koplugin/`) |
| D8 | Assertions: JSONL events vs screenshot diffs | two-way | **JSONL**; screenshots are review artifacts, never compared. One exception (the catalog stamp fix): `catalog_refresh_stamp` checks that the rectangle the log names for the catalog's final stamp has ink, since the defect was a draw the log said happened. The simulator presents and saves screenshots only from its main loop, which the refresh holds, so "Refreshing…" is judged from the log (drawn before the first request) and the screenshots are taken well after the refresh and before the QUIT. The harness asks SDL for its software renderer (`SDL_RENDER_DRIVER=software`): with the dummy video driver on Linux there is no accelerated one, and the simulator then saved no screenshots, silently |
| D9 | Test-only code in shipped firmware | two-way | Only under `#ifdef SIMULATOR` (compiled out of reader builds, as upstream's scenario hooks are) |
| D10 | Scripted heap under `SIMULATOR` | two-way | **Yes**: tests the decisions; the numbers stay a device check. Built at the HAL (the simulator's `heap_caps_*`), not in `HeapFloor` (§8) |
| D11 | Robolectric in the companion's unit tests | two-way | **Yes** (test-only dependency) |
| D12 | Gate placement: block `release` vs advisory | two-way | **Block**, with a dispatch run before tagging so a red never burns an Android version |
| D13 | Xteink gate on the scheduled run (new upstream tag) | two-way | **Yes**, the same `e2e` job; an upstream rc that fails a scenario isn't published |
| D14 | Stage 5 QEMU app | two-way | **Defer** until a second lwIP-class bug |

No other one-way doors: everything is test-only, behind its own workflow, and removable.

## 8. As built (stages 0-2)

| Stage | Where | Runs | Time (local, Apple silicon) |
|---|---|---|---|
| 0 | `tools/e2e/`: `compose.yml` (BookOrbit 3.9.0 and Postgres, both by digest), `kit.py` (up, seed, rewrite, down), `bofault.py` (delay, status, timeout, drop; `after`/`times`; JSONL log), `test_kit.py`; library and faults in `shared/fixtures/e2e/` | `release-tests.yml` job `kit` | up ~10 s, seed ~2 s, tests ~7 s |
| 1 | sim envs in `overlay/platformio.local.ini`; `tailnet_build.py` sim mode with `tailnet/sim/` (Tailnet stubs, `sim_package.py`); patch `0090-orbify-simulator-build`; `xteink/test/e2e/` (`run.py` scenarios, `sim.py` SD card and simulator driver) | job `xteink`, one per reader | build ~30 s per reader (cached packages), scenarios below |
| 2 | `android/companion/.../UpdaterSessionTest.kt` (Robolectric 4.14.1, test-only) | `android.yml` on every push, and job `android` | ~15 s |

Android also gates releases on `release-tests.yml`'s `reader-startup` job. It runs the
plugin's `startup` flow cases with the pinned KOReader's real `Trapper` module, a yielding
progress GET, and ReaderReady before showing ReaderUI. It asserts that construction completes,
the reader stays on top, and no close or quit is requested; status layout initialization is
checked for both CRE and paged documents. The gate also opens from Home, history and the file
browser during Full refresh with a repair pending, using the pinned `showReaderCoroutine`.
Its zero-timeout opening message must keep a window present until ReaderUI is shown, and no
repair request or result may delay opening. Trapper lifecycle widgets remain present.
This is a coroutine/lifecycle smoke test, without a
rendering engine or Android JNI; stage 3's desktop reader remains planned.

The ordering is from KOReader `9192014d8bd82a91dc1012473be0f238dedfdb54`:
`frontend/apps/reader/readerui.lua:711-738` shows the opening message before scheduling reader
construction; `:517` sends ReaderReady during init and `:791` shows the reader
only after construction; `frontend/ui/trapper.lua:66` treats any running coroutine as wrapped.
BookOrbit `c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7`'s
`koreader-plugin/bookorbit.koplugin/main.lua:276` reuses that coroutine, and
`bookorbit_progress_sync.lua:521` fetches remote progress through it. Orbit must defer its
open-time pull until the next UI tick, so a background GET cannot suspend reader construction
with an empty window stack.

Where it differs from §4-§6:
- **Library.** `kit.py` generates its own EPUBs from `library.json` (three series, eight authors,
  48 standalones, a want-to-read shelf, covers on 9 in 10) rather than adapting upstream's
  `seed.py`, so nothing is copied from upstream and every hash is fixed. A changed hash comes from
  the server's own write-back (`kit.py rewrite <role>`).
- **Scripted heap.** `ORBIFY_SIM_HEAP` caps what the simulator's `heap_caps_get_free_size` and
  `..._largest_free_block` report for internal RAM, so every floor (`HeapFloor`, the TLS floor, the
  cover and Wi-Fi checks) sees it, not only `HeapFloor`. A step written `w<ms>` counts from the
  process's first `WiFi.begin()`: a device's heap once Wi-Fi and Tailscale took their share, which
  the check before starting Wi-Fi must not see. `sim_package.py` edits the fetched simulator
  package at build time.
- **Power watcher.** The firmware's watcher task samples a raw pin the simulator lacks. Under
  `SIMULATOR` (patch 0090) it runs as a host thread whose pin is the input script's `POWER`
  presses, so a press during a request the proxy holds is seen as on a reader (X1). 0090 also
  carries the restart token across the watcher's forced restart, as the device's RTC memory does.
- **X10** (OTA check UI) is not a simulator scenario: upstream's simulator build leaves
  `OtaUpdater.cpp` out. It stays on the device checklist.

Scenarios (`run.py --list --profile P`), covering the sleep-sync and device fixes on main; X3 has no mirror, no
series-card cover fetch and no lent connection, so it runs the three that apply to it:

| Scenario | Rows | Readers |
|---|---|---|
| `sync_through_proxy` | foundation | all |
| `mirror_urls` | X5 | X4s |
| `copy_refresh_sleep_sync` | X6 | all |
| `copy_refresh_tight_heap` | X6, shared-session heap floors | X4s |
| `heap_floor_waits` | X3 | X4s |
| `next_cover_heap_floor` | X9 | X4s |
| `eob_page_finish` | X7, finish queue | all |
| `eob_series_home_swipe` | X7, series card and Home swipe | X4 Pro |
| `sleep_sync_power_wake` | X1 | X4s |
| `sleep_sync_budget` | X2 (~255 s) | X4 Pro |
| `home_tile_refresh` | X8, Home sync tile | X4 Classic |
| `offline_sleep_sync` | offline | X4s |
| `sleep_sync_device_heap` | X3, X6, TLS in PSRAM | X4s |
| `sleep_sync_quick_wake` | X1, wake-press timing | X4s |
| `home_tile_touch` | X8, Home touch target | X4 Pro |
| `catalog_refresh_stamp` | catalog refresh stamp (screenshot) | X4 Pro |
| `catalog_cache_first` | cache-first catalog | X4 Pro |
| `menu_home_swipe` | menu Home swipe | X4 Pro |

## 9. Stage 3: real Android release gate

`release-tests.yml` now requires `stage 3 android emulator` before issuing Android
release evidence. Ubuntu 24.04 provides KVM; an API 30 Google APIs x86_64 AVD has a
cached clean boot snapshot, saved before installing test apps even when a later
scenario fails. Warm-up checks Android input, package and settings services after
the boot property; `snapshot.py` waits for QEMU to finish saving after the action
accepts `emu kill`, before the cache archive reads those files.
The pinned emulator action is checked out with a BookSync-only boot-wait shim:
quick boot can restore `sys.boot_completed=1` before Android Binder services return.
The shim checks QEMU, input, package and settings readiness before the action sends
its first input event; scenarios are never retried.
`tools/e2e/android/fetch.py` checks the pinned KOReader
x86 APK SHA-256 and fetches the pinned BookOrbit connector for the legacy line.
The companion is the ref's normal `assembleDebug`, with its production adapter.
Only the staged plugin copy trusts that APK's debug certificate. A debug-only
network-security overlay permits HTTP to the two loopback names through ADB reverse; release
network policy retains its existing defaults.

The existing `run.py` Emulator and `driver.lua` transport drive real native entry
points. `release.py --tag release` selects the registered scenarios, including concurrent Full
refresh/Home/catalog browsing, killed-companion checkpoint resume, departure and
return, fault-proxy network drop/recovery, native sign-in including a congested
worker deadline, stored-catalog Search with no idle queries, and upgrade from the
actual v0.11.4-rc.4 companion/plugin. The upgrade retains the tagged 10,020-book
catalog and independent login and checks Home, Library, Search and the checklist
without a Full refresh. CI builds the immutable legacy commit separately; APK
metadata stamps each matching plugin copy. `prepare.py` reuses stage 0's EPUB
generator, ingestion and server image with 420 standalones plus the existing series.
The contention scenario warms the cache through the real worker, then requires at
least two minutes and thirty concurrent browse operations. Resume keeps KOReader
alive, lets its real liveness poll retire the dead admission before the explicit
retry, and verifies that the saved manifest is not fetched again. The native UI
scheduler drives browsing and records populated cache reads, including forked legacy
readers. Legacy browsing uses its existing cached-only navigation guard while the
companion remains online; UI revalidation traffic cannot starve the bulk executor.
Proxy latency supplies overlap without holding an artificial SQLite transaction.
The later scenarios use lower latency. The refresh core targets fifteen minutes;
the expanded parity job has a 45-minute hard timeout including cold setup.
Each selected case runs once. All failures remain fatal after the other cases
have had one attempt; the job summary retains the per-scenario verdict table.

The driver resolves owned Home through `Library.controller()` after native-owner
retirement. At the pinned KOReader commit `9192014d8bd82a91dc1012473be0f238dedfdb54`,
`frontend/apps/reader/readerui.lua:864` and
`frontend/apps/filemanager/filemanager.lua:819` finalize the plugin registry on
close. A current native Reader resolves its own module first; the Home fallback
is exercised by `test_driver_owner.lua`.

Verdicts come from JSONL status/badge events and continuous logcat/KOReader logs,
never pixel comparisons. Any `SQLITE_BUSY`, database-locked line, unexpected pause,
repeated completion or lost checkpoint fails. Network loss must publish a reason
and a future retry time. Logs, native events, proxy requests and results are retained
as `e2e-android-emulator`; failed scenarios are never retried into green.
Physical serials are rejected before any setup, with a second QEMU property check.


## 10. Android scenario parity inventory (2026-12-09)

Inventory first, before implementation. “Today” is the preview-83 base, not a claim
that a proposed scenario already passes. New scenarios reuse `release.py`,
`release_driver.lua`, `driver.lua`, the guarded `run.py` Emulator and Stage 0;
fixture galleries are references, not substitutes for production-adapter checks.
User actions require `adb input tap` at painted control bounds, with destination
and persistence assertions. No callback-only touch proof, retries or skip lists.

Sources: this ref's `xteink/test/e2e/run.py` (all 42 decorated checks), existing
`tools/e2e/android/*.py`, and read-only `Fledgewing/booksync-firmware` commit
`06e66e2fd95ea2be5d3dc6e419067233e1431135`, `test/simulator/` account, catalog,
activation, upgrade_notice, settings/reader surfaces and
`scripts/x4pro_local/scenarios.py`. Firmware host protocol tests are supporting
coverage, not emulator acceptance.

| Xteink check | Android scenario (existing file / new) | release-tagged today? | action |
|---|---|---|---|
| `update_channels` | update-channels (new; addon.py reference) | no | Add channel persistence and update-settings taps |
| `sync_through_proxy` | connect-library (new; signin.py reference) | no | Real Stage-0 account and populated library |
| `mirror_urls` | normal-refresh (new) | no | Real adapter refresh; endpoint spelling remains adapter-owned |
| `full_refresh_offline_last_pages` | offline-library (new) | no | Keep cached last page while proxy is offline |
| `partial_refresh_keeps_saved_pages` | partial-refresh-saved-pages (new) | no | Compare saved catalog across incremental refresh |
| `full_refresh_while_reading` | refresh-reading (new) | no | Two real page turns and quiet focus; Android bulk policy pauses transfers, then the original refresh must finish after close |
| `full_refresh_sd_full` | storage-full (new; downloads.py reference) | no | Exercise ENOSPC on disposable emulator storage |
| `copy_refresh_sleep_sync` | copy-sleep-sync (new) | no | Refresh replacement and durable sleep intent |
| `copy_refresh_tight_heap` | n/a: ESP32 heap admission | n/a | Hardware-specific allocation floor |
| `sleep_sync_device_heap` | n/a: ESP32 TLS/PSRAM allocation | n/a | Hardware-specific allocation floor |
| `heap_floor_waits` | n/a: ESP32 heap admission | n/a | Hardware-specific allocation floor |
| `next_cover_heap_floor` | n/a: ESP32 cover heap floor | n/a | Hardware-specific allocation floor |
| `eob_page_finish` | end-of-book (new; local_completion.py reference) | no | Touch finish/Undo and verify durable progress |
| `eob_series_home_swipe` | end-of-book (new), home-touch (new) | no | Touch Series card and Home navigation |
| `sleep_sync_power_wake` | sleep-sync (new) | no | Persist position across suspend/resume |
| `sleep_sync_quick_wake` | sleep-sync-quick-wake (new) | no | Immediate wake must preserve reading intent |
| `sleep_sync_budget` | sleep-sync (new) | no | Bounded completion; firmware power timer is n/a |
| `home_tile_refresh` | home-touch (new) | no | Tap actual refresh tile bounds |
| `home_tile_touch` | home-touch (new) | no | Tap Home controls; assert destination |
| `catalog_refresh_stamp` | normal-refresh (new) | no | Assert publication stamp advances |
| `catalog_full_refresh_percent` | full-refresh-contention (release.py) | yes | Keep progress and completed publication assertions |
| `home_full_refresh_percent` | full-refresh-contention (release.py) | yes | Keep Home/catalog concurrent reads |
| `tailscale_layout` | settings-touch (new; reader_companion.py reference) | no | Touch connection/settings; Android owns VPN |
| `catalog_cache_first` | cache-first (new) | no | Cached list opens before delayed network |
| `menu_home_swipe` | home-touch (new) | no | Real swipe and settings return |
| `ota_returns_to_update` | update-channels (new; addon.py reference) | no | Android update return/settings; firmware flash is n/a |
| `sleep_picker_in_place` | sleep-picker (new; storage_pickers.py reference) | no | Touch choices without losing current page |
| `catalog_incremental_silent` | normal-refresh (new) | no | No blocking progress UI for background refresh |
| `offline_sleep_sync` | sleep-sync-offline (new) | no | Queue reading intent offline, deliver on reconnect |
| `sleep_pick_batch` | sleep-cover-pool (new) | no | Projected selection and batched acquisition |
| `sleep_pick_offline` | sleep-cover-pool (new) | no | Offline keeps existing downloaded choice |
| `sleep_pick_library` | sleep-picker / sleep-cover-pool (new) | no | Choose from connected library |
| `sleep_sources_regular_sync` | sleep-picker (new) | no | Persist selected source and refresh normally |
| `catalog_wifi_holds` | network-drop (release.py), offline-library (new) | yes | Retain network/recovery assertions; Android VPN differs |
| `orbismart_wake_yes` | position-accept (new; review.py reference) | no | Accept remote-ahead position through real touch |
| `orbismart_wake_no` | position-decline (new; review.py reference) | no | Decline and retain local position |
| `orbismart_prerender` | position-reading-gate (new) | no | No unsolicited sheet before first visible reader paint |
| `orbismart_override_offline` | position-offline (new) | no | Persist local decision without connectivity |
| `orbismart_sleep_pending` | position-offline (new) | no | Checkpoint pending decision before suspend |
| `orbismart_override_superseded` | position-superseded (new) | no | Newer remote position supersedes pending decision |
| `orbismart_override_redated` | position-superseded (new) | no | Redated same position does not replay consent |
| `orbismart_sleep_prefetch` | position-reading-gate (new) | no | Prefetch never interrupts reading |
| 0.12 first-run setup / activation | first-run / fresh-setup-install (setup_flow.py) | no | Production Start/Stop plus existing acquisition fixture for full installation |
| 0.12 connect server / sign-in and invalid credentials | sign-in, sign-in-touch (release.py) | yes | covered by the sign-in fix PR (7ac90332, #323): wrong password, bounded congested sign-in, native-tap form |
| 0.12 upgrade from previous release | legacy-upgrade (release.py) | yes | covered by the sign-in fix PR (7ac90332): v0.11.4-rc.4 keeps sign-in, catalog and Search |
| 0.12 stored catalog search | stored-search (release.py) | yes | covered by the sign-in fix PR (7ac90332): results and no idle re-queries |
| 0.12 sign-out / cancel / downloaded books retained | signout-touch (new; settings_v4.py reference) | no | Real confirmation taps; retain local books |
| 0.12 refresh / catalog / list opening latency | cache-first, normal-refresh (new; catalog_ui.py reference) | no | Record host open times; assert bounded populated windows |
| 0.12 settings stress and restart persistence | settings-touch / update-channels (new; settings_v4.py reference) | no | Touch each settings group/page; change and reopen setting |
| real-firmware home-readiness | home-touch (new; home.py reference) | no | Assert populated Home and native input destinations |
| real-firmware epub-open-page-turn / restart-persistence | reader-restart (new; reader_navigation.py reference) | no | Open EPUB, real page tap, restart and verify saved position |
| real-firmware settings-change | settings-touch / update-channels (new) | no | Persist changed setting through restart |
| real-firmware language-hyphenation-install-from-sd | n/a: CrossInk SD asset installer; KOReader owns language/hyphenation | n/a | No BookSync equivalent; settings navigation remains applicable |
| Android interruption recovery | resume, leave-return (release.py) | yes | Keep durable manifest/run/notification assertions |


### Parity execution status

`release.py` registers the following additional production-adapter cases from
`parity.py`: `first-run`, `connect-library`, `normal-refresh`, `cache-first`,
`offline-library`, `home-touch`, `settings-touch`, `update-channels`,
`reader-restart`, `refresh-reading`, `sync-progress`, `sleep-sync`,
`sleep-sync-offline`, `sleep-sync-quick-wake`, `sleep-picker`, `end-of-book`, `position-accept`,
`position-decline`, `position-reading-gate`, `position-superseded`,
`position-offline`, `copy-sleep-sync`, `partial-refresh-saved-pages`,
`home-editor-touch`, `book-open-touch`, `storage-full`, `sleep-cover-pool`,
`signout-touch`, and `fresh-setup-install`.
`first-run` runs before account bootstrap and uses `setup_flow.py`'s native
checklist reader, with the production APK and preinstalled pinned KOReader.
It checks Start/Stop and retained setup navigation; it does not prove a fresh
network acquisition/install. Existing fixture galleries remain supporting checks,
not automatically portable production-adapter release scenarios.

`fresh-setup-install` release-tags the existing `setup_flow.py` walk, using
`setup_build.py`'s existing disposable acquisition fixture after production-adapter
cases finish. It exercises the actual permission, package installer, account worker,
recommendation handoff and first reader report. Acquisition bytes and a connected
VPN precondition are deterministic; it is not live Internet download/VPN acceptance.
Release evidence disables account-field screenshots and XML dumps. Subprocess
failures omit their argv so typed fields and target identifiers cannot leak.

`storage-full` runs only on the already QEMU-verified disposable AVD. It rechecks
QEMU after restarting adbd as root, moves the existing command transport to the
existing RAM filesystem under `/dev/booksync-e2e`, fills only the data volume until observed ENOSPC, and
requires a bounded storage error plus retained catalog. It restores free space,
the ordinary driver and adbd/SELinux state in cleanup. The separate RAM filesystem and host
space are asserted preconditions; unavailable infrastructure is a failed case,
never a passing skip. Sleep-cover acceptance checks the actual companion's bounded
24-cover publication, one membership-page walk and offline pool retention.

Exhaustive touches on every optional widget/editor leaf remain beyond these user-path
cases. Existing per-feature fixture galleries remain supporting evidence. The
three sign-in/upgrade/search regressions and the native sign-in touch case came
from the sign-in fix PR (7ac90332, #323) and stay in `SCENARIOS` beside the parity
cases; `legacy-upgrade` runs last because it replaces the install.

Stage 3 runs as two emulator jobs (`release.py --group`): `core` keeps the
ten-thousand-book catalog with the contention, responsiveness, sign-in, search
and upgrade gates; `parity` runs the cases above on the ordinary Stage-0 catalog
and signs in through the reader's form first. Each case still runs exactly once,
and the split keeps both jobs inside the existing 60-minute timeout.


### 0.12 firmware simulator inventory

The read-only firmware snapshot above also contains lower-level HAL/policy probes
and per-feature presentation fixtures, not just the 42 overlay end-to-end checks.
This lists every `test/simulator/*.py` entry point so those checks cannot disappear
behind the shorter user-path mapping. Stage-2 equivalents are supporting component
coverage; a fixture marked as a remaining release port is not claimed as Stage-3
acceptance.

| Xteink check | Android scenario (existing file / new) | release-tagged today? | action |
|---|---|---|---|
| 0.12 `account.py` | sign-in / sign-in-touch / legacy-upgrade (release.py); signout-touch | yes | covered by the sign-in fix PR (7ac90332, #323); retain sign-out and account-isolation assertions |
| 0.12 `account_forms.py` | sign-in / sign-in-touch / legacy-upgrade (release.py); signout-touch | yes | covered by the sign-in fix PR (7ac90332, #323); retain sign-out and account-isolation assertions |
| 0.12 `account_surface.py` | sign-in / sign-in-touch / legacy-upgrade (release.py); signout-touch | yes | covered by the sign-in fix PR (7ac90332, #323); retain sign-out and account-isolation assertions |
| 0.12 `achievement_source.py` | achievements.py | no | existing native fixture; not yet registered in production-adapter Stage 3 |
| 0.12 `achievements_widget.py` | achievements.py | no | existing native fixture; not yet registered in production-adapter Stage 3 |
| 0.12 `acquisition_source.py` | downloads.py / series_downloads.py; sleep-cover-pool | no | existing transfer fixtures; production sleep acquisition is release-gated; full transfer-gallery port remains |
| 0.12 `activation.py` | first-run / fresh-setup-install / book-open-touch / reader-restart | no | native activation and offline reader entry; supporting retirement/JVM checks stay required |
| 0.12 `admission.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `battery_source.py` | battery_observations.py / battery_page.py / home_stats.py | no | existing native battery fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `battery_widget.py` | battery_observations.py / battery_page.py / home_stats.py | no | existing native battery fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `booklist_cancel.py` | catalog_ui.py / library_roots.py / grouped_pages.py / home-touch / book-open-touch | no | real list/card destinations are release-gated; optional presentation fixtures remain supporting coverage |
| 0.12 `booklist_projection.py` | catalog_ui.py / library_roots.py / grouped_pages.py / home-touch / book-open-touch | no | real list/card destinations are release-gated; optional presentation fixtures remain supporting coverage |
| 0.12 `booklist_widget.py` | catalog_ui.py / library_roots.py / grouped_pages.py / home-touch / book-open-touch | no | real list/card destinations are release-gated; optional presentation fixtures remain supporting coverage |
| 0.12 `booksync_offline_boot.py` | first-run / fresh-setup-install / book-open-touch / reader-restart | no | native activation and offline reader entry; supporting retirement/JVM checks stay required |
| 0.12 `boot.py` | first-run / fresh-setup-install / book-open-touch / reader-restart | no | native activation and offline reader entry; supporting retirement/JVM checks stay required |
| 0.12 `buddy_widget.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `calendar_widgets.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `catalog.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `catalog_gallery.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `catalog_geometry.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `catalog_jobs.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `catalog_surface.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `clock_provenance.py` | reminders.py / reminders_settings.py | no | existing native time/storage fixture; not yet registered in production-adapter Stage 3 |
| 0.12 `collection_cards.py` | catalog_ui.py / library_roots.py / grouped_pages.py / home-touch / book-open-touch | no | real list/card destinations are release-gated; optional presentation fixtures remain supporting coverage |
| 0.12 `collection_widgets_projection.py` | catalog_ui.py / library_roots.py / grouped_pages.py / home-touch / book-open-touch | no | real list/card destinations are release-gated; optional presentation fixtures remain supporting coverage |
| 0.12 `compact_viewport.py` | home_edit.py / home-editor-touch / settings-touch / ui_kit.py | no | real picker, selection, move, resize, Done/Back and input ownership; optional component galleries remain supporting fixtures |
| 0.12 `continue_widget.py` | home.py / book-open-touch | no | native book entry is release-gated; independent widget states remain supporting fixtures |
| 0.12 `copy_jobs.py` | copy-sleep-sync / storage-full | no | real replacement and preserved reading position; supporting atomic-publication JVM tests |
| 0.12 `copy_sync.py` | copy-sleep-sync / storage-full | no | real replacement and preserved reading position; supporting atomic-publication JVM tests |
| 0.12 `cover_jobs.py` | downloads.py / series_downloads.py; sleep-cover-pool | no | existing transfer fixtures; production sleep acquisition is release-gated; full transfer-gallery port remains |
| 0.12 `credentials.py` | sign-in / sign-in-touch / legacy-upgrade (release.py); signout-touch | yes | covered by the sign-in fix PR (7ac90332, #323); retain sign-out and account-isolation assertions |
| 0.12 `daily_widgets.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `dated_history.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `delivery.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `device_bridge.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `device_index.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `device_widgets.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `download_jobs.py` | downloads.py / series_downloads.py; sleep-cover-pool | no | existing transfer fixtures; production sleep acquisition is release-gated; full transfer-gallery port remains |
| 0.12 `dust_provider.py` | downloads.py / series_downloads.py; sleep-cover-pool | no | existing transfer fixtures; production sleep acquisition is release-gated; full transfer-gallery port remains |
| 0.12 `dust_widget.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `editor.py` | home_edit.py / home-editor-touch / settings-touch / ui_kit.py | no | real picker, selection, move, resize, Done/Back and input ownership; optional component galleries remain supporting fixtures |
| 0.12 `file_publish.py` | copy-sleep-sync / storage-full | no | real replacement and preserved reading position; supporting atomic-publication JVM tests |
| 0.12 `finish.py` | end-of-book / local_completion.py | no | native finish/Undo/Series; local-goal and restart-replay fixture remains supporting coverage |
| 0.12 `fk_gallery.py` | n/a: evidence/fixture generation helpers | n/a | not a reader check; the actual renderer/Series checks are mapped above |
| 0.12 `generate_series_jackets.py` | n/a: evidence/fixture generation helpers | n/a | not a reader check; the actual renderer/Series checks are mapped above |
| 0.12 `geometry.py` | home_edit.py / home-editor-touch / settings-touch / ui_kit.py | no | real picker, selection, move, resize, Done/Back and input ownership; optional component galleries remain supporting fixtures |
| 0.12 `glyph_widget.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `goal_widgets.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `highlight_widget.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `home.py` | first-run / fresh-setup-install / book-open-touch / reader-restart | no | native activation and offline reader entry; supporting retirement/JVM checks stay required |
| 0.12 `identity_import.py` | sign-in / sign-in-touch / legacy-upgrade (release.py); signout-touch | yes | covered by the sign-in fix PR (7ac90332, #323); retain sign-out and account-isolation assertions |
| 0.12 `layout.py` | home_edit.py / home-editor-touch / settings-touch / ui_kit.py | no | real picker, selection, move, resize, Done/Back and input ownership; optional component galleries remain supporting fixtures |
| 0.12 `library_sync.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `lifecycle_annotations.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `lifecycle_journal.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `lifecycle_match.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `lifecycle_progress.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `lifecycle_state.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `lifecycle_stats.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `live_adapter.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `locator.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `lookup_capture.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `lookup_pool.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `native_application.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `native_evidence.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `native_personal.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `native_trust.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `native_writers_retired.py` | first-run / fresh-setup-install / book-open-touch / reader-restart | no | native activation and offline reader entry; supporting retirement/JVM checks stay required |
| 0.12 `next_stop.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `pages.py` | home_edit.py / home-editor-touch / settings-touch / ui_kit.py | no | real picker, selection, move, resize, Done/Back and input ownership; optional component galleries remain supporting fixtures |
| 0.12 `personal_cards.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `personal_reading.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `personal_widgets_projection.py` | pick_back_up.py / next_stop.py / local_decor.py / retained_metrics.py / home.py | no | existing personal-reading fixtures plus Stage-2 provider tests; fixture release port remains |
| 0.12 `phase_http.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `position_policy.py` | position-accept / position-decline / position-offline / position-superseded / position-reading-gate | no | real consent taps, durable offline intent, redating/newer place and late-result gate |
| 0.12 `presentation_kit.py` | home_edit.py / home-editor-touch / settings-touch / ui_kit.py | no | real picker, selection, move, resize, Done/Back and input ownership; optional component galleries remain supporting fixtures |
| 0.12 `queries.py` | normal-refresh / partial-refresh-saved-pages / cache-first / offline-library / four original refresh cases | no | production adapter and saved generation; protocol fault matrices also run in Stage 2 |
| 0.12 `reader_baseline.py` | sleep-sync / sleep-sync-offline / reader-restart / reader_navigation.py | no | native wake, saved locators and reader controls; full navigation-gallery port remains |
| 0.12 `reader_capture.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `records_widgets.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `reminder_ui.py` | reminders.py / reminders_settings.py | no | existing native time/storage fixture; not yet registered in production-adapter Stage 3 |
| 0.12 `reminders.py` | reminders.py / reminders_settings.py | no | existing native time/storage fixture; not yet registered in production-adapter Stage 3 |
| 0.12 `series_plan.py` | series_downloads.py / end-of-book / grouped_pages.py | no | native Series destination is release-gated; detailed queue/Series fixtures remain supporting coverage |
| 0.12 `series_presentation_checks.py` | series_downloads.py / end-of-book / grouped_pages.py | no | native Series destination is release-gated; detailed queue/Series fixtures remain supporting coverage |
| 0.12 `series_queue.py` | series_downloads.py / end-of-book / grouped_pages.py | no | native Series destination is release-gated; detailed queue/Series fixtures remain supporting coverage |
| 0.12 `series_surfaces.py` | series_downloads.py / end-of-book / grouped_pages.py | no | native Series destination is release-gated; detailed queue/Series fixtures remain supporting coverage |
| 0.12 `size_gate.py` | reader-restart / sync-progress; Android Stage-2 budget checks | no | Native read/capture/restart applies; only the ESP32 memory/stack admission is n/a |
| 0.12 `sleep.py` | sleep-sync / sleep-sync-offline / reader-restart / reader_navigation.py | no | native wake, saved locators and reader controls; full navigation-gallery port remains |
| 0.12 `stats_widgets.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `sync_owner.py` | sync-progress / sleep-sync / sleep-sync-offline / reader-restart / position cases; SyncOwnerTest.kt | no | native lifecycle smoke plus Stage-2 durable phase/fault matrices; Android ownership differs from firmware HAL |
| 0.12 `sync_widget.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `tailnet.py` | network-drop / offline-library / reader_companion.py | no | Android owns VPN and radios; companion-helper fixture remains supporting coverage |
| 0.12 `time_widgets.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `update.py` | update-channels / fresh-setup-install; addon.py | no | native channel/installer return plus Stage-2 signed-feed/install policy; BookSync self-update fixture remains |
| 0.12 `update_install.py` | update-channels / fresh-setup-install; addon.py | no | native channel/installer return plus Stage-2 signed-feed/install policy; BookSync self-update fixture remains |
| 0.12 `upgrade_notice.py` | sign-in / sign-in-touch / legacy-upgrade (release.py); signout-touch | yes | covered by the sign-in fix PR (7ac90332, #323); retain sign-out and account-isolation assertions |
| 0.12 `version.py` | sign-in / sign-in-touch / legacy-upgrade (release.py); signout-touch | yes | covered by the sign-in fix PR (7ac90332, #323); retain sign-out and account-isolation assertions |
| 0.12 `widgets.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `word_widget.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
| 0.12 `year_ago_widget.py` | home.py / home_stats.py / local_decor.py / quick_controls.py / retained_metrics.py | no | existing independent widget fixtures; not yet registered in production-adapter Stage 3 |
