# PANEL visual acceptance

[Gallery](index.html): approved / before (`52a60933`) / after at M8C 1404×1872, 300 dpi.
A native EPUB with a real TOC is opened outside the seeded Books folder after catalog materialization.
The fixture remains signed out. Native statistics are seeded by MD5, not supplied display labels.
The regression test separately removes every library result for an unindexed book at page 7 of 462.

Reproduce after `tools/e2e/android/run.py setup` with a matching disposable fixture APK:

```sh
python3 tools/e2e/android/panel_slice.py --serial emulator-N --before-ref 52a60933 --out /tmp/PANEL
```

The gallery's SVG conversion uses macOS `sips`. Test-only warm-driver support is labelled separately:
the generic emulator has no warm LEDs. Brightness taps at 0%, 75%, 100% and a warm-driver tap at 65%
are asserted against native power state. All shipping warmth calls use KOReader's capability and public power API.

Validation: 355 Lua flow tests, 275 logic tests, UI and server boundary guards, platform matrix checks,
and pinned KOReader symbol compatibility (without koreader-base). No companion production source changed.
The disposable companion fixture APK built successfully. No physical device was used.

Remaining differences: native font/icon metrics, synthetic narrative/pagination and locally cached native
pace differ from the static artwork. The light knob is intentionally larger and its track darker with
quarter ticks for e-ink selection. The strip reference is the approved conceptual SVG; Small restores the
12 pt regular policy shipped on the 0.11 line. Warm LEDs still need physical M8C acceptance.

Root causes: #141 (`419bf7af`) is not an ancestor of the target branch; #184 and #263 retained the earlier
14 pt bold strip implementation. Open reader fields were still taken from a companion projection rather
than the native session. Native state is now authoritative through Library; the worker keeps ownership of
saved snapshots and marker normalization. TOC loading happens at reader initialization, never on panel paint.

Native source reference at KOReader `9192014d8bd82a91dc1012473be0f238dedfdb54`:
`frontend/apps/reader/modules/readertoc.lua:159` loads the cached TOC;
`plugins/statistics.koplugin/main.lua:177` initializes cached reading totals and pace;
`frontend/device/android/device.lua:84` exposes light and natural-light capabilities;
`frontend/device/generic/powerd.lua:169` reads cached warmth;
`frontend/apps/reader/modules/readerrolling.lua:1246` controls the native header.
