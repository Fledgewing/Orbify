# Build 1166 keyboard latency repair

This repairs existing firmware text entry; it adds no setting or feature. Android's
KOReader keyboard is independent. X4 Pro uses the touch timing repair and incremental
key feedback. X4 Classic and X3 use the same incremental text/window presentation,
with whole-keyboard redraws when their button focus or layout changes. No framebuffer,
stack budget, timeout, flash partition, or size limit was enlarged.

## Code-first findings

The 0.11 base is `96b9dc3d`; pinned CrossInk is
`0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`, with FreeInk SDK
`f7fa9b6871192ea27d8aa37a03beaa749462c3ab`.

Upstream has both causes. At that CrossInk pin:

- `src/activities/util/KeyboardEntryActivity.cpp:175` requests feedback paints;
  `:807` clears the whole framebuffer, `:1154` presents it, and `:1160` requests
  another whole-screen paint to erase feedback. The default is already FAST
  (`lib/GfxRenderer/GfxRenderer.h:248`), rather than a full/GC waveform. The
  problem is whole-screen drawing/presentation, not an incorrect FAST enum.
- `src/activities/util/KeyboardEntryActivity.cpp:613` obtains sampled held time
  but `:624` ignores it and supplies `millis()` to `TouchHoldRouter`.
- SDK `libs/hardware/InputManager/src/InputManager.cpp:875` also ages cached
  down-state with `millis()`. `:1525` classifies holds from wall time, and
  `:3236` attributes the entire interval until a polled release to the hold.
- SDK `libs/ui/FreeInkUI/include/components/keyboard/keyboard.h:466` compares the
  router clock against its start time. A stale down snapshot dispatched after
  a paint can cross the 350 ms keyboard threshold without new contact evidence.
- SDK `libs/display/FreeInkDisplay/src/driver/Uc8279X4Driver.cpp:558` waits for
  `8279x4_DRF`; `:532` already implements a FAST rectangular update.

None of the existing overlay patches changes the keyboard render/router path.
The supplied redacted log contains 63 KeyboardEntry paints, ranging from 625 to
715 ms, and 46 panel waits of exactly 490 ms (across the log, not a one-to-one
pairing assertion).

The proposed "paint runs on the input loop" explanation is not literally true:
`src/activities/ActivityManager.cpp:502` runs a separate render task and `:527`
calls the activity's render there, holding RenderLock. The proven timing defect
is aging an already sampled down state at consumer/dispatch time. Host regression
injects the observed 660 ms delay after sampling; it does not claim that every
real-device delay has been traced to a particular lock.

## Repair

`0131-keyboard-latency.patch` keeps the header and hints, clears/redraws the text
field, and paints only the old/new feedback keys. Layout/focus changes repaint
the keyboard panel. The initial frame establishes a complete baseline; subsequent
frames pass the bounding rectangle of the field and painted keys to
`GfxRenderer::displayWindow`. It rotates and byte-aligns the rectangle, and the HAL
preserves SPI serialization, the fading-fix power-off preference, and partial-refresh accounting. The SDK may fall back
to its safe baseline refresh after grayscale or controller invalidation.

`keyboard_package.py` adds a selective-key paint hook that still publishes every
key's unchanged hit target. It also fixes timing in the shared input layer, so
other screens get the same sampled held-time API. Cached down samples cannot age
at query time. Release duration ends at the last confirmed contact observation,
conservatively excluding an unobserved polling gap that may have been finger-up.
GT911 stops sending new frames for stationary contacts: successful status reads
with no pending edge confirm the latched state, whereas failed reads do not.
The keyboard consumes this sampled duration instead of restarting a wall-clock
hold timer at dispatch (including a late first dispatch). Simulator injection records down/up timestamps and freezes duration
at the input frame, rather than query time.

These controllers do not provide a physical edge timestamp: unobserved intervals
cannot be reconstructed. A hold needs observed continuing contact. The change
prevents inventing held time from a delayed poll; it does not claim sub-poll
measurement accuracy or a measured reduction of the panel's physical 490 ms
waveform. No device was accessed.

## Focused validation

- `python3 xteink/test/keyboard_latency_test.py upstream/crossink-v2.0 --case timing`
  passes with the repair. Real SDK input and routing cover delayed dispatch,
  release after a polling gap, a real hold, swallowed long-press release, failed
  I2C reads, and a stationary GT911 hold.
- The same command with `--case paint` passes. It executes the production
  key-paint predicate and presentation branch, checks that unchanged keys are
  skipped, all hit targets survive, the initial presentation is complete, and
  subsequent presentation uses a rectangle.
- Both cases fail on the 1166 sources with behavioral assertions: stale down
  becomes a long press; unchanged keys are painted. The baseline was tested only
  after reading and comparing the code.
- Existing SDK `test/host/run_gt911_int_wake.sh` passes with INT wake disabled
  and enabled.
- X4 Pro SDL simulator builds. The isolated keyboard smoke passes: delayed tap
  inserts `q`, observed real hold inserts `Q`, and incremental renders execute.
  The first harness version passed those assertions but used `exit()`, triggering
  ActivityManager's intentional destructor assertion. Correcting the harness to
  `_Exit()`, matching upstream smoke tests, yields exit 0. No firmware scenario
  failure was retried unchanged.

Reproduce the single keyboard smoke after the simulator build:

```sh
pio run -d upstream/crossink-v2.0 -e x4-pro-simulator
python3 xteink/test/keyboard_simulator_test.py upstream/crossink-v2.0
```

This uses a new temporary SD directory and dummy SDL; it reads no saved emulator
state, account, or private credentials. The 0.11 tree has SDL keyboard smoke support,
but no `tools/emu012` adapter. SDL cannot prove physical panel waveform timing.

## 0.12 read-only comparison

**Yes**, `booksync-firmware` branch `dev/0.12-device`, inspected at
`2a998d8422c66172abdbc2a2b71ecd3ba63e7a18`, has the same keyboard cause:
`src/activities/util/KeyboardEntryActivity.cpp:624` passes `millis()` instead of
the sampled held duration, `:807` clears the screen, `:1154` presents the whole
buffer, and `:1160` queues the feedback-clear paint. Its render task is likewise
separate (`src/activities/ActivityManager.cpp:501`, `:529`). No 0.12 files or refs
were changed.
Its SDK pin `b54c3c2a4e8b6e126a32b7574961ee1fcd3103a8` also retains
`libs/hardware/InputManager/src/InputManager.cpp:875` / `:1525` wall-clock aging
and `libs/ui/FreeInkUI/include/components/keyboard/keyboard.h:467` wall-clock
hold comparison. The pin was read from the branch and fetched into the isolated
0.11 SDK object database for inspection; the 0.12 checkout was not altered.
