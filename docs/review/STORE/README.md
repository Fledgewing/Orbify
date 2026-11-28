# STORE: storage selection and atomic folder publication

Open `index.html` for approved/native pairs and the folder-change sequence. Native
captures are 1404×1872, 300 dpi, from a dedicated disposable Android emulator.
The fixture uses the neutral ServerAdapter, 59 synthetic books, series, saved
reading progress, history and seeded raster covers. No physical reader was used.

The cache limit and folder picker use SettingsPage's radio rows. Storage shows the
selected cache allowance on the right; Library & downloads retains its folder and
free-space values. Existing custom native folders also appear as the selected row.

The original companion already used an atomic file rename; it did not clear the
folder setting first. The transient unset state came from a changed
`current_folder` projection key after the plugin adopted the new download path.
Storage was then temporarily missing from the cache. A folder change also rebuilt
unrelated Library windows and counts. The companion now prepares its complete
reply before changing the marker, updates retained storage summaries together, and
keeps catalog/count/page projections. The plugin retains the complete storage
snapshot across the key change, scoped to owner and native download root and charged
to the normal paint budget. Only the initiating picker shows progress.

Library reads can reuse a bounded saved page when the layout's row/byte allowance
changes. A saved first-page total also supplies the filter count. Reuse validates
the source, normalized filters, owner and offset, with the existing SQL byte cap;
the exact requested window still refreshes through the companion.

`checks.json` records synchronous first-paint assertions and each captured frame.
During the sequence the actual worker command executes once; only adoption of its
completion callback is held by the test so each dependent surface can be inspected.
It is then released and the folder switches from `/Books` to `/BookSync`.

Validation:

- `luajit android/koreader/test/test_flows.lua`: 356 passed after merging the target.
- `./gradlew verifySharedVersion testDebugUnitTest --tests net.fledgewing.orbitcompanion.DeviceStorageTest lintDebug`: passed; 16 targeted tests.
- `python3 tools/test/test-features.py`: 4 passed.
- `python3 tools/e2e/android/storage_pickers.py --serial emulator-N --out <gallery>`: passed with the final source and fixture APK.

Remaining visual differences:

- Counts, book jackets/titles and capacity are synthetic/actual emulator values.
  Cleanup actions depend on the eligible fixture files.
- The brief explicitly requests full-page pickers. Their radio reference is the
  approved revision-16 prototype's Update channel modal (`S.modal={k:'chan'}`),
  captured without changing its source. The same 22 px ring / 10 px selected dot
  is used on the requested full-page storage pickers.
- The full Home frame retains the existing placeholder jackets and shared
  typography/layout. STORE changes the storage card's publication, not Home's
  separate cover-acquisition/presentation paths. Library captures include seeded
  raster covers; some existing image-cache placeholders remain in that fixture.
- Firmware remains deferred under the existing approved Android-first staging,
  recorded for all three firmware platform cells in the feature matrix.
