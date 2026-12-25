# Empty sleep pick: panel regression

The 0.11 failure is a missing display refresh, independent of the HTTP failure.
The source references below use CrossInk commit
`0695f2e1456e2cfcaa7218027f1b3b71050a8f7b` from `tools/upstreams.lock`, before
BookSync patches, unless explicitly labelled as overlay source.

- Before the restart, pinned `src/activities/boot_sleep/SleepActivity.cpp:601`
  (`onEnter()`) calls `renderSleepScreen()`.
  Patch `0039-orbify-sleep-screen.patch` installs the BookOrbit Pick branch;
  `0044-orbify-feedback-hooks.patch:5` replaces its native-cover fallback with
  `OrbifySleep::drawPlaceholder()`. `SleepScreen.cpp:402` clears the drawing
  buffer and draws the two existing centered messages plus configured extras.
  It does not refresh the display. Before this fix the caller returned without
  `displayBuffer()` too: no placeholder pixels reached the panel.
- The logged BookOrbitSync activity paint does **not** replace that screen.
  Pinned `src/activities/reader/bookorbit/BookOrbitSyncActivity.cpp:796` returns
  from `render()` immediately when `sleepSync` is true. The failed Home refresh
  log concerns the cached Home snapshot, not a panel paint (`:312`).
- Sleep sync completes even after failure/offline (`BookOrbitSyncActivity.cpp:330`).
  Pinned `src/main.cpp:1635` constructs a new SleepActivity with
  `SleepScreenPass::Redraw`; `completeSleepAfterSleepSync()` calls it before
  `powerDownForDeepSleep()` (`:1657`). With no decoded candidates, this second
  pass takes the same unflushed placeholder branch. Thus there *is* an attempted
  redraw, but no panel update. E-paper retains the previously submitted content
  (possibly the sleep popup over it). A boot-trail “sleep screen drawn” checkpoint
  reports control flow, not confirmation of a display refresh.

The fix refreshes the existing placeholder and reports a complete monochrome
frame on both passes. A successfully displayed pick is retained separately as
`last.bmp`, with temporary/backup replacement, so source/batch pruning cannot
remove the fallback. Empty picks use that file; older installations can adopt
the stored shown-ID BMP. Missing/unreadable images use the placeholder. Selection
alone never records a new successful cover. X4 Pro and X4 Classic share this code;
X3/C3 builds it out (`tailnet_build.py`, `CROSSINK_TAILNET_ORBIFY_SLEEP = 0`).

## Reproduce

Apply the overlay to a checkout at the lock's CrossInk commit, then:

```sh
pio run -e x4-pro-simulator
python3 /path/to/BookSync/xteink/test/e2e/sleep_placeholder.py \
  --checkout . --profile x4-pro --out /tmp/sleep-placeholder
```

Repeat with `x4-classic-simulator` and `--profile x4-classic`. This uses the existing
simulator, SD-card builder, synthetic EPUB generator and fault proxy; no live
server or device is needed. Release tests run it for both X4 profiles.

The scripted Power press goes through the initial sleep screen, real sync reboot,
HTTP transport, final redraw and deep-sleep boundary. Simulator-only hooks record
the **last submitted panel pixels**, never the current unflushed drawing buffer:

- 401, 429, dropped connections (offline), and successful empty catalog responses;
- the panel before sleep differs from the final panel;
- the initial pre-restart and final sleep panels match, with both placeholder text
  lines and no old UI outside their area;
- a ready cover is actually displayed and retained, an older shown-ID cache is
  adopted, and the retained cover survives empty batches, deleted original BMPs,
  offline/empty syncs and restarts;
- a corrupt retained image falls back to the placeholder.

The `.panel` files contain physical 800×480 little-endian ARGB pixels. Logs and
panel captures stay in the requested output directory. The test disables the old
“quit when sync finishes” shortcut, which stopped before the final redraw and
could not catch this bug.

Negative control: with `SleepScreen.cpp`/`.h` and the SleepActivity caller restored
from `origin/main` (the capture hooks and assertions unchanged), all four transport
cases fail the panel assertion and the retained-cover seed fails. The old panel
contains no submitted placeholder. Both fixed X4 Pro and X4 Classic runs pass all nine checks.

## Overlay stack validation

Patch 0044 is generated with `git diff --full-index` against the index tree after
patches 0000–0043. Its SleepActivity change appears once. The previous duplicate
leading hunk and stale preimage hash could pass in an object-rich local checkout
but fail in CI's fresh checkout when the three-way base blob was absent.

Validate from a fresh shallow clone at the pinned CrossInk commit, running
`xteink/scripts/apply.sh` from the intended BookSync worktree. Verify both #311
alone and the #308/#310/#311 integration tree; a clean Git merge of patch files
is not sufficient evidence that their generated-source changes apply.
