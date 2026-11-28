# NAV: Home and the bottom menu

The HOME dispatcher owns a separate Android task affinity, making its task root
independent of the retained companion app-icon/status task. Single Home
sends `home` to KOReader; a second Home within two seconds opens the companion launcher.
The existing process-wide HomeDecider owns the timing. Neither KOReader's key hook nor
smartHome is a second double-press timer.

`bookorbit` is a retired setting value, not a destination. The companion adapter supplies
that legacy identifier in its bounded local retirement descriptor. Both settings stores
canonicalize it to `booksync`, even if the older 0.12 migration marker is already set.
They preserve per-key timestamps, layouts and acknowledged news. A later `smart` choice
survives restart. Incoming legacy wire values normalize to the same canonical value.

KOReader's pinned Android event map has no Home entry
(`frontend/device/android/event_map.lua:1–38`, commit
`9192014d8bd82a91dc1012473be0f238dedfdb54`). The plugin key wrapper passes unmapped
keys through. System Home must reach HomeActivity, not the Lua key wrapper.
The supplied device log proves missing HomeDecider deliveries after wake; it does not
prove a particular Boox system setting. No physical reader was queried or changed.

The native bottom zone is the full-width bottom eighth, with a taller central extension
(`defaults.lua:61–62`). ReaderConfig registers tap/swipe/pan zones and copies the saved
`activate_menu` preference (`frontend/apps/reader/modules/readerconfig.lua:24–28,44–125`);
its handlers reject taps in swipe-only mode (`:148–160`), all at the same pinned commit.
BookSync now makes only the live bottom configuration tap-only, in both owned and native
menu modes. It does not rewrite the saved preference or change top-menu activation.
The footer's smaller tap strip and configured corner gestures retain their native priority.
Android/Boox intercepts its system gesture before app input; the plugin cannot manufacture
that system behavior. It no longer opens a bottom menu from an upward swipe/pan.

## Proof

Dedicated `booksync-NAV` Android 14 ARM64 emulator, 1404×1872, 300 dpi. The fixture
contains 59 synthetic books, covers, series, in-progress metadata and recent dates,
through the existing fake ServerAdapter. No external BookOrbit call or reader access.

Run setup from `tools/e2e/android/README.md`, then:

```sh
python3 tools/e2e/android/nav_home.py --serial emulator-N --out /tmp/nav-evidence
```

The test opens the companion app icon first, selects it as HOME, injects real Android
Home keys from a book and BookSync Home, then injects a real bottom-zone tap while the
saved menu activation is `swipe`. Logcat and task evidence stay in the local gallery.

![Single Home: approved left, emulator right](single-home-pair.webp)

![Double Home from a book: approved left, emulator right](double-home-book-pair.webp)

![Double Home from BookSync Home: approved left, emulator right](double-home-home-pair.webp)

![Bottom tap: approved left, emulator right](bottom-tap-pair.webp)

The launcher reference is the approved original Android launcher mockup; the later
companion-settings §5.9 moves status onto this page and replaces its Companion tile
with Settings. NAV changes navigation, not these existing renderers. Home and bottom
panel references come from the approved BookSync Home mockups.

## Validation and remaining differences

- 26 targeted JVM tests; `lintDebug`.
- 356 Lua flows; 276 logic tests plus 13 Home presentation assertions.
- Pinned KOReader source-symbol compatibility; optional koreader-base scan not supplied.
- Four feature-registry checks.
- Native emulator checks and frame captures in `receipt.json`; Home log excerpt in `home-log.txt`.

Bundled Noto faces and native rasterization differ from the proprietary mockup fonts.
Titles, covers, progress, counts, storage and setup/device statuses reflect synthetic
fixture data. The emulator has no warm frontlight and no Boox system Home gesture;
those require maintainer device acceptance. Existing renderer differences are shown
in the pairs: companion status content/spacing follows §5.9, and the bottom panel
has measured native controls and native-style escape text. PANEL/LOOK/FONTS handle
those renderers separately. No generic button list replaces a designed screen here.
