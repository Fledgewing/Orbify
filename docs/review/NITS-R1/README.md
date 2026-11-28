# NITS round 1: native Book info

[Gallery](index.html) and [checks](checks.json). The native emulator is 1404×1872 at 300 dpi. It is signed out and opens `/Documents/NITS-Unindexed.epub`, outside every indexed root; the Book info model has no library key.

The EPUB's document metadata contains an HTML description. The displayed description comes from `document:getProps()` and KOReader's HTML-to-plain-text utility, including entity decoding. The reader passes its in-memory partial checksum in projection 3; the companion reads the matching native `statistics.sqlite3`, independently of catalog indexing or account state. It publishes the first local read date and full saved reading time. Library data remains a fallback. No SQL, folder scan or metadata file parsing is added to the UI thread.

The capture shows **23 Nov 2026**, **1 h 05 m**, and the plain document description. A second capture sets the session-only counters to zero and confirms the same lifetime total. No Book info model, native metadata result or library row is replaced in this test. The EPUB's embedded cover replaces the placeholder even without a library key. It is decoded once per sheet, borrowed by the image widgets across refreshes, and freed when the sheet closes; absent/unreadable covers retain the existing fallback.

The pinned KOReader is `9192014d8bd82a91dc1012473be0f238dedfdb54`: `plugins/statistics.koplugin/main.lua:1527` queries `SUM(duration)` and `MIN(start_time)` from `page_stat`; `:462` defines the `book` summary fields. `frontend/document/document.lua:159` exposes current properties; `frontend/util.lua:1283` strips description HTML. `frontend/document/credocument.lua:556` decodes the open document's embedded cover, and `frontend/ui/widget/imagewidget.lua:60` defines borrowed-image ownership. The companion also accepts raw `page_stat_data` when the view is unavailable and imported book totals without inventing a first date.

Validation: companion ReaderBookStatsTest and ReadingCardTest, lintDebug, Lua logic/flow suites, pinned KOReader hook check, and `tools/e2e/android/book_info_native.py`. Fixture title, pages and embedded cover artwork differ from the approved Book info sample. The requested cover/date/time/description behavior has no remaining difference. Cover lifecycle and fallbacks are included in the 367 passing flow tests; all 285 logic tests pass too.

Integration retains reader projection 3 and battery projection 2. The LOOK cover cache keeps its owner isolation through `Library.coverScope()` so the server-boundary guard remains enforced.
