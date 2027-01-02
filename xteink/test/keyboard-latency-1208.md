# Build 1208: physical X4 Pro keyboard refresh and hold clock

This fixes existing text entry. It adds no feature or setting. Android uses
KOReader's separate keyboard. The UC8279 X4 Pro and X4 Classic share the native
window correction; the GT911 contact correction applies to X4 Pro. X3 and
SSD1677 readers retain their existing keyboard/window paths. No allocation,
partition, timeout, test budget, or size limit changes.

## Evidence and cause

The supplied redacted 1208 device log still shows approximately 470 ms
`8279x4_DRF` waits and 620 ms keyboard paints, consistent with 1166. The DRF
label alone does **not** identify the waveform or window: the driver uses it
for both FAST partial and GC full refreshes.

The pinned CrossInk source is `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`,
and its SDK is `f7fa9b6871192ea27d8aa37a03beaa749462c3ab`.

- Patch 0131 initializes every dirty rectangle with logical left=0 and
  right=pageWidth, even when only one key or a few letters change. Pinned
  `lib/GfxRenderer/GfxRenderer.cpp:441-451` maps portrait `(x,y)` to native
  `(y,479-x)`. Thus a 480-pixel logical width spans **every native gate row**.
  Narrowing the rectangle's logical height does not shorten that gate scan.
- SDK `libs/display/FreeInkDisplay/src/driver/Uc8279X4Driver.cpp:489-511`
  writes precisely that native gate range into PTL (command 0x90), including
  the 120-gate offset. `:532-554` accepts the window; it does not ordinarily
  fall back. FAST was already selected. The original diagnosis's claim that
  the requested rectangle would narrow the costly scan missed the rotation.
- The old paint test replaces the renderer with a counter. SDL also replaces
  the physical display implementation. Neither observes native PTL registers.
- The existing package edit of SDK
  `libs/hardware/InputManager/src/InputManager.cpp:3130` advances the last
  observed contact timestamp directly to `now` on a successful GT911 status
  read without a new edge. This credits an entire unpolled interval to a
  stationary hold. A fresh contact frame (`:3185`, `:3209`) has the same gap
  problem. A delayed snapshot query was fixed, but a delayed **next poll** was
  not. The old test explicitly expected a hold after that unobserved gap.
  This is a reproduced clock defect, rather than a claim to have measured
  the device's individual polling gaps.

A normal local `pio run -d upstream/crossink-v2.0 -e x4-pro` build of main
succeeded. Its linked ELF contains `KeyboardEntryActivity::render`,
`GfxRenderer::displayWindow`, `Uc8279X4Driver::displayWindow`,
`InputManager::pollGt911`, and `InputManager::isTouchTapCandidate`. Disassembly
includes the keyboard's window call and sampled timestamp subtraction. This
rules out a patch applied only to unused source or only to the simulator.
The target inherits `EINK_DISPLAY_SINGLE_BUFFER_MODE=1` from pinned
`platformio.ini:40`; buffer swapping is not this target's failure.

## Fix and regression boundary

`keyboard_package.py` makes the owning UC8279 driver intersect the requested
window with bytes that actually changed. It reuses the driver's already
allocated B/W snapshot (`Uc8279X4Driver.cpp:307-311`, `:411-417`) before
`displayStart` updates it. Unchanged frames do not launch a waveform. Invalid
controller/gray baselines retain the existing whole-panel resync fallback.
No additional framebuffer or scratch allocation is introduced.

GT911 credits at most its existing 8 ms sample cadence per successful
continuing-contact observation. Extra unobserved time moves the hold-clock
origin forward; neither a no-ready status read nor a fresh point after a gap
can retroactively establish a long hold. Release retains the last sampled
duration. Repeated timely no-ready status reads still support a stationary
hold; failed reads cannot advance it. Physical edge timestamps are unavailable,
so holds across missed polls remain conservative.

`keyboard_device_test.py` compiles the production keyboard presentation branch,
portrait mapping/alignment, full display facade, and physical UC8279 driver
with X4 Pro/single-buffer flags. Only the bus is replaced, with the SDK's
recording bus. Synthetic key feedback/text changes exercise PTL, TSSET FAST,
DRF, unchanged-frame suppression, and safe resync. Its first assertion fails
on main: the key update requests all 480 native gate rows. Fixed synthetic
feedback/text/removal scan 35/15/35 gate rows instead.

The extended timing test fails on main when a late successful status read
becomes a hold. It also covers a fresh point after a gap, real stationary
holds sampled every 4 ms, delayed first dispatch, release after a gap, and
failed I2C reads. Both regressions run in the normal host-test gate.

SDL confirms keyboard behavior but cannot measure physical waveform latency.
No device was accessed; device testing remains necessary before release.
