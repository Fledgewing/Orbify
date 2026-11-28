# HOMEED: Home editing and settings access

Status: header with the settings gear approved by the maintainer; fixes implemented on `fix/home-edit`.
Base and PR target: `feature/0.12.1`. Latest target changes are merged before opening the PR.

The M8C Home header keeps the approved title and freshness at the left. Search moves
62 design units left to make room for a 52×52 circular gear between Search and More,
with the same 10-unit gap and 18-unit outer margin as its neighbours. The gear opens
the existing BookSync settings entry point; More retains Browse library, Edit Home
and Cancel. The gear has a named accessibility/driver label, “BookSync settings”.
The existing approved header is the reference, with this explicitly requested change.

| Platform | HOMEED outcome |
|---|---|
| KOReader Android | Keep painted Home nodes after unchanged publications; retain placed empty Lists and Want to read; separate editor control band; approved header gear. |
| X4 Pro | Deferred under the Android-first Home ruling: native firmware host/editor and header integration remain on the roadmap. |
| X4 | Deferred under the Android-first Home ruling: native firmware controls require their own implementation. |
| X3 | Deferred under the Android-first Home ruling: retain the planned Settings-list editor fallback given flash limits. |

## Cause and repair

Home's `Host:invalidate()` rebuilt the entire tree even when all result signatures
and the header were unchanged. It then marked only changed rectangles dirty. With
no rectangles, the replacement tree never painted: its new input ranges remained
at their initial coordinates and its cover nodes never began deferred loading.
Leaving and reopening Home forced a paint, explaining the recovery. This path is
independent of any modal or selection state remaining on the stack.

At the pinned KOReader commit `9192014d8bd82a91dc1012473be0f238dedfdb54`,
[`frontend/ui/widget/container/inputcontainer.lua:66`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/ui/widget/container/inputcontainer.lua#L66)
updates input dimensions during painting, while
[`frontend/ui/uimanager.lua:1254`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/ui/uimanager.lua#L1254)
paints a window only when it or an exposed lower window is dirty. The native
baseline probe confirms the unpainted replacement and failed Android tap directly.

The host now retains the painted tree for an unchanged background publication and
frees the unused replacement. Explicit rebuilds, including layout save, still replace
the tree and request the existing full repaint. This change is confined to the host;
cover decoding, line weight and shared settings rows stay with slice LOOK.

Lists were pruned from the installed registry and capability resolution, and Want
to read was removed on `wantToRead=false`. Both placements now remain; unavailable
personal sources use the existing empty card without issuing unsupported queries.
Supported empty results retain the same normal renderer and empty copy. The picker
still excludes unavailable choices; a saved placement is not a new source choice.

The edit bar reserves 112 design units instead of 58. Its 52-unit buttons end
20 units above the physical bottom; the grid shrinks by 54 units, including room
for the placement tags, divider and operation feedback. All other Home geometry
and the saved grid coordinates remain the same.

## Verification and gallery

Run the normal fixture setup at 1404×1872 / 300 dpi, then:

```sh
python3 tools/e2e/android/home.py --serial emulator-N --out <gallery>/home
python3 tools/e2e/android/home_edit.py --serial emulator-N --out <gallery>/native
```

The fixture is the repo's fake ServerAdapter with 59 synthetic covered books,
series, reading positions, history, recent books and saved lists. The focused
flow verifies both Done and Android Back, unchanged notifications, decoded covers,
real Android Search taps after both exits, unavailable empty tiles, the settings
gear and the More sheet. Lua regression tests fail against the original host for
the unchanged-tree, missing-empty-tile and settings-discovery cases.

Gallery: scratchpad `fx/HOMEED/index.html`, beside the approved Home gallery.
Reviewed comparison images and native receipts are also saved in
[`docs/review/HOMEED`](../../review/HOMEED/README.md).
Remaining visual differences are fixture content and data, native bundled fonts
and rendering, and the intentional smaller edit grid / approved added gear.
No physical reader or external BookOrbit endpoint is used.
