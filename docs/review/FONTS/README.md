# FONTS: installed fonts in Custom

Custom font in Reading settings and the in-book panel now includes KOReader's
registered font faces, alphabetically ordered and paged four at a time. The
Baskerville, Literary, Classic and Clean presets remain above that list. The
saved value is the engine face name; it is applied through the reader's native
font state and document setter, and KOReader saves it as the document's
`font_face` (`readerfont.lua:278–280` at pinned KOReader `9192014d`).

The list follows the native menu's `cre.getFontFaces()`
(`frontend/apps/reader/modules/readerfont.lua:67–70`), after engine initialization
registers `FontList:getFontList()` (`frontend/document/credocument.lua:120–131`).
That includes bundled fonts, user fonts in Android's fonts/koreader/fonts, and
enabled system fonts (`frontend/ui/elements/font_settings.lua:18–20,64–76`).
BookSync performs no independent directory scan or font registration.

Reproduce with a disposable emulator at 1404×1872 / 300 dpi, following
[the emulator setup](../../../tools/e2e/android/README.md). Before starting KOReader,
put the freely licensed [Abel TTF](https://github.com/google/fonts/tree/main/ofl/abel)
in `/sdcard/koreader/fonts`. It stands in for proprietary Bookerly. Then run:

```sh
python3 tools/e2e/android/fonts.py --serial emulator-N --out /tmp/FONTS-gallery
```

The acceptance flow selects the visible Abel row in Settings, checks paging,
opens the in-book panel and its Custom editor, and closes/reopens the document to
assert both the native `font_face` and BookSync's Custom selection. The 59-book
synthetic library and fake server use `tools/e2e`'s ServerAdapter interface.

The requested full list adds an Installed fonts section and Previous/Next to the
approved radio editor, increasing its height. Named presets, radio treatment,
weight stepper, preview and Done use the existing owned design. The panel font
caption and Custom segment both show the selected font and weight. Native font
metrics, the installed font's name and the synthetic reading text differ from
the static mockup. The panel's broader layout is owned by the separate PANEL
slice. No physical device is used.

Validation: 360 flow tests pass after merging the latest feature/0.12.1 (including fake registered-font sorting,
deduplication, paging, Settings/panel selection, persistence by name and preset
switching); the pinned KOReader source compatibility check passes (base/ffi
checkout unavailable, so its symbol check was skipped). The feature-table checks
pass (4 tests); the disposable fixture companion builds and passes `lintDebug`.
The emulator acceptance flow asserts the installed font path, selection, paging,
shared panel editor and native document font persistence after an app restart.

The first fresh AVD lost adb connectivity. On the replacement AVD, a first-launch
ANR interrupted KOReader asset extraction, leaving `llapp_main.lua` absent. Clearing
only the disposable KOReader app profile allowed complete extraction; the font
acceptance then ran on the normal packaged app and plugin. Its reopen check uses
an app restart after native close because the base branch's closed-reader owner
can leave the test driver without a plugin instance.

![reading-settings: approved left, native emulator right](pair-reading-settings.png)

![installed-fonts: approved left, native emulator right](pair-installed-fonts.png)

![installed-selected: approved left, native emulator right](pair-installed-selected.png)

![installed-page-2: approved left, native emulator right](pair-installed-page-2.png)

![reader-selected: approved left, native emulator right](pair-reader-selected.png)

![reader-custom-font: approved left, native emulator right](pair-reader-custom-font.png)


## Review follow-up: merged base and own-face labels

Merged the sign-in, storage and Home-button changes from `feature/0.12.1`.
The only content conflict was the generated feature table; regenerating it from
the combined `shared/features.json` keeps both sides' feature records.

Installed font names now use their own face at the existing UI label size. Only
visible rows resolve the registered file and collection index; KOReader caches
FreeType faces by filename, size and index (`frontend/ui/font.lua:269–305` at
pinned `9192014d`). No extra directory scan or off-page font load is added.
Missing metadata, a nil face or a font-load exception falls back to the UI face.
Tests cover actual rendered label faces, collection indices, off-page exclusion,
missing metadata and failed loading. The emulator checks the real Abel label's
`face.realname` against `Abel-Regular.ttf` before capturing it.

![Installed font labels in their own faces](installed-own-faces.png)
