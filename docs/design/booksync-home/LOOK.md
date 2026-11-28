# LOOK: e-ink Home lines and settings density

Status: approved by the maintainer; implementation and refreshed emulator evidence
are ready for PR review. The thicker black Home lines, tighter settings rows and
dividers retain the approved Home/settings component shapes. Physical device
acceptance and release remain separate.

The shared kit draws card outlines in black at two prototype units (four native M8C
pixels). Home list separators use the kit's black rule at three native pixels. Text,
cover proportions, icons and component shapes keep their existing designs.

Settings use 56-unit action rows, 70-unit main-menu rows and 30-unit noninteractive
section headings. At 1404 × 1872 and 300 dpi, action targets are 112 pixels / 9.48 mm;
main-menu targets are 140 pixels / 11.85 mm. Paging arrows are also 112 pixels high.
Mode segments have 108-pixel targets / 9.14 mm. The mode summary retains its taller
160-unit layout for the preset controls and explanation. Pages partition by actual
height and keep a section heading with its first action. Saved reminder lists retain
their separate four-row paging contract.

A one-native-pixel grey (#a0a0a0) divider spans the list width between the page gutters.
It sits inside the preceding row's last pixel so the next row cannot cover it. Rows
remain open surfaces, without an enclosing outline. All SettingsPage lists share this
primitive, including nested choices and account/helper lists.

Home keeps decoded cover images across rebuilds in an owner-, book- and size-scoped
cache. A published file is decoded during widget construction, before the first paint.
Only native thumbnail decoding runs here: extraction, catalog scanning, parsing and
writing remain companion work. A pending or failed replacement leaves the previous
bitmap in place. Native KOReader replaces failed file decoding with a checkerboard
(`frontend/ui/widget/imagewidget.lua:178–191` at pinned commit
`9192014d8bd82a91dc1012473be0f238dedfdb54`). We use its nullable decoder directly
(`frontend/ui/renderimage.lua:28–36` at that commit), then pass a successful bitmap
to ImageWidget; a failed replacement cannot replace the old image with that fallback.
Identical path/size/mtime replies trigger no decoding or repaint once a tile has its
image. Same-size tiles for one book share the decoded image, but each receives its
own first repaint; duplicate replies before that paint coalesce.
Unused cache entries are evicted once the cache reaches 24 entries; current visible
nodes retain their images until released and may temporarily exceed that threshold.
The companion republishes existing generated thumbnails in
catalog rows without extracting them again. Acquisition always uses the original
sidecar, never a generated thumbnail as its extraction source. DeviceLibraryIndex
owns first-seen dates
and series counts; it does not invalidate covers and needs no change.

The review gallery is [LOOK](../../review/LOOK/index.html), also emitted as
`fx/LOOK/index.html`, with Settings main, Sync page 1, Reading
page 1 and Home before/after captures plus approved references. The seeded fake
ServerAdapter uses 59 synthetic books and disk covers; it makes no production server
calls. Emulator timing is not physical e-ink timing. Android is the review platform;
X4 Pro, X4 and X3 keep their separately implemented firmware presentation, pending
firmware acceptance under the existing Android-first ruling.

Reproduce with the emulator setup documented in tools/e2e/android/README.md, then
`python3 tools/e2e/android/look.py --serial emulator-N --phase before --seed --out <before>`
and `--phase after --out <after>`. Before uses the recorded base commit. The fake
companion must be rebuilt when companion source changes. Never target a physical
reader. Focused regressions cover disk first paint, refresh continuity, failed and
unchanged replacement, cached catalog publication and height-based settings paging.
