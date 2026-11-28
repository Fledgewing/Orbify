# LOOK: approved Home lines and settings density

The maintainer approved thicker black Home lines, tighter settings rows and row dividers.
These four before/after pairs were refreshed on the merged source against target commit
`fec53955` (including SIGNIN, STORE, NAV, AUTHOR, BATT, PANEL, FONTS and the grouped-Library/reader follow-ups). The full local gallery is
[index.html](index.html); original captures and approved references are beside it.

All captures are native KOReader on a disposable 1404 × 1872 / 300 dpi Android emulator,
using the same 59-book fake ServerAdapter library and disk covers. No physical reader
or production BookOrbit server was used.

- Home card outlines are black at four native pixels; list rules are black at three.
- Settings action rows are 112 native pixels / 9.48 mm; main rows are 140 pixels.
  One-pixel grey dividers mark the list width without enclosing each row.
- Sync decreases from three pages to two; Reading shows fourteen rows on page one.
- Eight native cover nodes are ready before repaint. The same eight decoded bitmaps
  survive three successive Home rebuilds. Logic tests cover pending and failed refresh,
  duplicate replies, and two visible tiles sharing the same cover.

![Settings main before and after](pairs/settings-before-after.webp)

![Sync page one before and after](pairs/sync-before-after.webp)

![Reading page one before and after](pairs/reading-before-after.webp)

![Home before and after](pairs/home-before-after.webp)

Validation is recorded in [validation.json](validation.json). Reproduce with the guarded
emulator setup in `tools/e2e/android/README.md`, rebuild the fixture APK, and run
`python3 tools/e2e/android/look.py --serial emulator-N --phase before --base fec53955 --out <before>`
then `--phase after --base fec53955 --out <after>` on the same synthetic fixture.

Remaining differences: synthetic book titles/covers, account details and saved values;
the Sync reference uses Custom while the fixture uses Balanced; the fixture includes
its Companion setup row. Typography and navigation outside LOOK retain the target's
implementation. Native emulator rendering establishes layout and bitmap continuity;
physical e-ink timing remains part of device acceptance.

An additional cold Author-group smoke check on the earlier `c6d69ff4` integration exceeded its unchanged 20-second
publication deadline. A later diagnostic observed complete covered rows; the scenario
was not retried or recorded as passing. The requested LOOK Home first-paint/refresh
checks and four capture pairs passed. Cold grouped-library timing is not established
by this review.

After capture, companion-launcher follow-up `23569a90` was integrated. A Git blob
comparison verifies that the complete KOReader plugin and the DeviceLibrary,
DeviceLibraryIndex, LocalBookCovers and LibraryReadModel sources remain byte-identical
to the captured source. The four LOOK pairs therefore retain the final rendering.
