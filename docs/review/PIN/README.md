# PIN — physical-bottom numeric entry

Base: `origin/feature/0.12.1` (`52a60933`), branch `fix/numpad-bottom`.
Approved crops come from `origin/feature/0.12`. The maintainer’s subsequent
physical-bottom ruling overrides the illustrations’ original keyboard position.

[Open the gallery](index.html). Every touched screen has an approved/reference
comparison, an expandable before/after comparison, original 1404×1872 PNGs, and
its lowest key pixel / gap under both pairs. Goal pages without a keyboard are
explicitly labelled. The capture is an isolated Android 14 AVD at 300 dpi using
the tools/e2e fake ServerAdapter and covered 59-book fixture, series and saved
reading positions. No physical reader or live server was used.

## Result

| Keyboard | Before gap | After gap |
|---|---:|---:|
| Settings PIN — Set, confirm, Unlock, wrong PIN, Guard | 725 px | 15 px |
| Reminder time — 24-hour and 12-hour | 37 px | 14 px |
| Reader Go to — page and percent | 68 px | 16 px |
| Companion local goal — numeric keyboard and Off | 108 px | 8 px |
| KOReader local goal — native numeric keyboard | 0 px | 0 px |
| Series count — unchanged native numeric keyboard (audit) | unchanged | 0 px |

Acceptance is at most 24 pixels from y=1871, measured inside the last key’s
bounds so the surrounding sheet border / Android navigation cannot pass a
misplaced keyboard. The old Android IME exposes no accessible key bounds;
its 108-pixel gap is measured from the white last-key silhouette against the
tinted keyboard background. See both measurement JSON files and gallery.json.

## Sweep

| Entry | Source | Finding / action |
|---|---|---|
| PIN Set, confirm, Unlock, Guard | companion `Pin.kt`, `PinActivity.render()` | Fixed viewport, flexible space above four unchanged 96-dp key rows; 8-dp bottom key margin. Immersive navigation removes the tablet taskbar’s bottom reservation. |
| Companion goal (1–999) | `LocalReadingSettingsActivity.kt` | System IME left a 108-pixel bottom area. The EditText now uses a fixed 64-dp BookSync numeric-key footer with an 8-pixel measured bottom gap. Hardware text input, selection replacement, deletion, Done/hide/reopen, Save and Off are retained. |
| Reminder time | plugin `ko/reminders.lua`, `timePicker()` | Screen-height anchor retained; bottom key inset corrected to five design units. Both clock formats measured. |
| Go to page / percent | `ko/ui/reader_surface.lua` | Sheet anchored at screen bottom; key origin derived from its bottom with an eight-unit last-row margin. Sizes and actions unchanged. |
| Reader local goal | `ko/local_reading_settings.lua` | KOReader’s native number InputDialog already reaches screen bottom. The empty box represented Off; it now says Off explicitly. Saved 12 is visibly rendered and asserted; 999 is saved/reopened too. |
| Series download count (1–10) | `ko/series.lua` | Real Change number callback verified through the fake adapter. Same native number InputDialog, measured at y=1871; unchanged. Audit PNG below. |
| Rest your eyes interval | `ko/reminders.lua` | Four presets: 20 / 30 / 45 / 60 minutes. No digit input or keypad. |
| Setup and other settings | companion `SettingsPages.kt`, plugin `ko/menu.lua`, shared settings schema | Numeric settings use enumerated choices. The two text settings are sleep text and recommended choices; other EditText/InputDialog fields are server/user/password, tags, titles, search and reminder message. No further digit keyboard. |
| Clicker key codes | companion `OrbitKeys.kt` | Hardware key delivery only; OrbitKeysIme explicitly has no on-screen keys. |

![Unchanged Series count numeric keyboard](audit/series-count.png)

The empty-OK capture also exposed Android’s PBKDF2 provider throwing on an empty
password. `PinHash.verify` now rejects invalid 4–8-digit inputs before derivation,
matching the existing host test’s intended false result and wrong-try behavior.
Before error capture uses a nonempty wrong PIN; after capture exercises empty OK.

## Validation

- 33 focused companion tests: PinLayoutTest, PinLogicTest, UiPagesTest, LocalReadingSettingsTest.
- Companion `lintDebug`: passed.
- Declared Lua suites: 354 flow tests and 275 logic tests passed. New coverage includes physical-edge geometry at multiple scales, 12/24-hour mode and goal Off/saved values.
- Feature matrix: 4 checks; UI boundary: 6 checks; server boundary: 12 checks, all passed.
- Native numeric_keypads.py: real PIN set/confirmation/persistence/unlock/guard/error, reminder field edits and Done, local 12/999, native goal keyboard, both reader Go to modes and companion footer captures.

Reproduction: normal tools/e2e/android fixture build/setup plus `home.seed`, then
`numeric_keypads.py --serial emulator-N --out <gallery>/after`. Configure
1404×1872 and 300 dpi first. `--baseline` records the old build; `--pin-only` and
`--companion-only` select a group without repeating unrelated captures. Original
PNGs are never retouched. The emulator was shut down after acceptance.

## Remaining differences

- Original mockup fonts versus bundled Noto / native rasterization.
- PIN key legends, ordering and size intentionally retain the existing implementation as requested; the older checklist drawing differs.
- Reminder approval has a taller 480×800 aspect ratio than the M8C viewport.
- Companion validation specimen uses 999; the original reference uses 12. The reader goal page separately proves saved 12, and both editors have save/reopen tests.
- No physical-reader timing claim or release. No requested bottom-edge difference remains.
