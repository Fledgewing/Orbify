# Battery detail presentation repair

The approved presentation exists on both `feature/0.12.1` and `feature/0.12`:
[DESIGN.md](DESIGN.md) lines 3–15 approve the [prototype](prototype.html) and
[gallery](mockups.html), including `m8c-battery`, `m8c-battery-rates`,
`m8c-battery-daily` and `m8c-battery-charges`. This is a repair of that existing
surface, not a new Battery design awaiting approval.

The page uses the owned kit for the back/header, continuous four-tab strip,
large charge level and usual-use estimate, section captions, aligned values,
hairline rules, daily bars, paging and charge history. The companion supplies
bounded ready-to-draw rows, formatted labels and graph fractions. Lua selects
rows and paints them; it does not estimate battery life or fit rates.

Unavailable detail rows are hidden. A measured zero remains a measurement.
A daily page holds seven days; a short or empty history has no empty second page.
The page reads one cached snapshot and makes at most one asynchronous publication
request per rebuild. Pending refresh stops on close and never reopens the page.

## Deliberate differences from the synthetic approval

- Per-100-page and per-100-refresh battery-rate measurements are not in the
  current companion snapshot, so those Overview rows remain omitted. Daily
  Pages and Refreshes are supplied from their recorded sources (round 1 below).
- Grouped rates are displayed only after the existing statistics evidence gate
  allows them. Content, Wi-Fi and front-light rows are comparisons of measured
  conditions, not additive attribution of energy consumption. Reading includes
  measured screen-on time; the footnote states this.
- The actual policy key is `off_reading`, not `off`. Its standby row says
  “Off while reading mode” rather than incorrectly claiming Wi-Fi stayed off.
- Existing mode estimates remain in Overview. Pooled estimates retain their
  qualification. They are read-only comparisons, not mode-setting controls.
- The prototype's Compare and Export pills have no reader-local command or
  picker implementation. The working export/import UI remains in the companion;
  this repair does not add inert buttons or new Android activity transitions.
- Native kit fonts replace browser font rasterization. Physical e-ink refresh,
  ghosting and measurement acceptance require the maintainer's device review.

## Platform scope

| Platform | Outcome |
|---|---|
| Android | Repairs the existing Battery detail page; widget geometry is unchanged. |
| X4 Pro | Owned firmware Battery presentation remains pending in the firmware implementation; existing native stats remain. |
| X4 | Same firmware ownership boundary as X4 Pro. |
| X3 | Same ownership boundary; flash/measurement limits remain recorded in the feature matrix. |

[Approved/native comparison gallery](review/BATT/index.html) contains the four
paired screens and additional native states.

## Reproducing the visual check

Use `tools/e2e/android/build.py` and `run.py setup` on a fresh, explicitly selected
AVD, then seed with `home.seed`. Configure 1404×1872 at 300 dpi and verify its AVD
name before interacting; other workers may already own a port.

Run `python3 tools/e2e/android/battery_page.py --serial emulator-N --out <out>`.
The first screen uses the real companion projection. The measured four-tab
specimens use the temporary snapshot adapter with the approval's synthetic
numbers and the production renderer. Additional screens show learning, no daily
history and the second daily page. No BookOrbit network or physical reader is
used. The adapter is restored in `finally`. Add `--seed-statistics` for the round-1
real SQLite publication proof: it replaces the disposable emulator's statistics
with synthetic page visits. The fake server runtime uses the real battery recorder
for this projection; the shipping APK and server adapter are unchanged.

## Round 1: centred pager and daily counts

[Round-1 captures and comparison gallery](review/BATT-R1/index.html).

Daily and Charges call the existing `CatalogUI.kit().pager`: centred outlined
circles, “Page N of M”, and disabled grey arrows at the boundaries. Daily keeps
seven rows per page; Charges retains the existing bounded last-five sessions and
shows “Page 1 of 1”. Empty histories have no pager.

Daily Pages reads KOReader's **layout-normalized `page_stat` view**, counting
distinct `(id_book, page)` pairs within each local day, rather than counting
repeated visits or raw `page_stat_data` rows. The pinned KOReader source defines
the view at `plugins/statistics.koplugin/main.lua:435` and its daily count at
`:2027` (commit `9192014d8bd82a91dc1012473be0f238dedfdb54` in
`tools/upstreams.lock`). One read statement with fourteen bounded day aggregates runs in the companion,
using zone-aware midnight boundaries including DST. The borrowed database is
opened read-only. A valid empty day displays zero; a missing/unreadable database
leaves Pages unavailable instead of inventing zeroes. Battery's projection cache
identity advances so a saved pre-round-1 snapshot is republished.

Refreshes also has a source: `ko/runtime.lua:55` observes the refresh modes sent by
KOReader, `Stats.send` forwards the batch, and `StatsStore` retains daily `full`
counts (`StatsLogic.kt:304`). These recorded full-refresh counts now enter the
Battery snapshot and Daily column, including a valid zero. They are not inferred
from pages. Raw daily data and formatted display fields stay within the existing
16 KiB snapshot budget.
