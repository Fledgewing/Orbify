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

- Per-100-page and per-100-refresh measurements are not in the current companion
  snapshot. Their rows and the daily Pages/Refreshes columns are omitted. The
  remaining daily chart uses the available width; it retains the measured
  percentage and screen-on time.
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
used. The adapter is restored in `finally`.
