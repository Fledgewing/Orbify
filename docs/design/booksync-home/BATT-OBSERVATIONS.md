# Battery observations and fresh details

This fixes the existing Battery measurement path; it does not derive battery time
or drain from KOReader page counts, and does not weaken estimate evidence gates.

## What was wrong

- `StatsRecorder` sampled battery state in its broadcast receiver, then reused the
  cached level in every foreground STATS batch. A delayed/missed battery delivery
  could leave successive reading observations at an old level. STATS also used
  PowerManager alone for screen state despite the trusted plugin explicitly
  reporting a foreground reading session. Existing five-minute batches now sample
  the current sticky battery intent and honor a positive foreground-book report.
  Screen-off events explicitly end that state, even during a late power transition.
- Daily aggregation placed a plugged-in interval wholly in charge time. It lost
  screen-on minutes for that interval. This directly explains the emulator's
  `255 pages / 0 min / 0%` while it was powered over USB. Charge-only use legitimately
  supplies no discharge percentage; it must still supply screen time.
- Battery read an already-ready cached blob once. Opening it over a book did not
  update the companion's reading gate, so its new worker request could wait at a
  work checkpoint. The page did not observe the eventual publication either.
  Old zeroes and “Learning” could remain on screen despite subsequent observations.

The supplied M8C captures establish the symptom, but do not expose that device's
private observation DB. No physical reader was contacted. The tests reproduce the
above causes through the recorder, store, worker and visible native page.

## Recording and storage

No new alarm, polling timer or wake lock is added. The existing STATS observations
and explicit Battery action resample current state. A `reading=0` overlay does not
continue to label its interval as foreground book reading. Lifecycle-only gate
reports remain non-observations and do not duplicate counters.

SQLite schema 3 adds `daily.charging_screen_min`. Existing `screen_min` stays
unplugged screen time for usual-use calculations; the display and export show their
sum. Thus charging screen time cannot manufacture the required 24 hours of
unplugged observations or either measured discharge rate. A valid zero drain while
plugged in remains zero.

The additive migration preserves existing observations, counters, fits and daily
rows. On the next rollup it backfills only the new column from retained raw rows,
including already-archived recent days. Unknown charging screen time after raw
pruning cannot be reconstructed and is not invented.

Existing absolute-time/monotonic gap handling still excludes service/clock gaps.
Local midnight and repeated DST hours remain zone-aware. Regression tests cover
a non-UTC midnight, fall-back, retained-day backfill and reopen, future rollup
cursor recovery and the existing pruning rules. The investigation did not find a
normal local-day split that explains the zeroes; the tested failures were observation,
charging-time accounting and stale presentation.

## Page lifecycle

The explicit Battery action reports the paused reading foreground, flushes the
current STATS batch, and invalidates the request throttle before its bounded read.
It observes the existing library publication event without replacing Home's
listener. Only the same still-visible Battery page repaints. Close removes the
observer, cancels pending cold refresh and restores the reading report; late events
cannot reopen it. Construction failure restores the report too.

## Verification

`BatteryObservationTest` drives a 90-minute unplugged reading session using the
real recorder with controlled clocks and current battery intents, without battery
receiver callbacks: all 90 minutes and six measured percentage points reach the
published model, and multi-day noncharging history produces a usual-use estimate.
It separately covers powered reading and late screen-off state. Store/logic tests
cover schema migration, backfill, local rollover/DST and export consistency.

For native proof, the disposable `build.py` APK alone includes
`BatteryObservationFixture`. It accelerates the same recorder into the private
observation store. `battery_observations.py` opens a real foreground book, then
opens Battery over an already-ready stale blob and waits for the visible hero to
change via its event observer. No LibraryAdapter display double is used. It checks
return to the exact book page and a late post-close event, plus powered reading
with nonzero screen time and zero discharge. The shipping manifest has no fixture
receiver, test clock or data-reset route.

[Native captures and data receipt](review/BATT-OBSERVATIONS/index.html).

Platforms: Android plugin and Companion share this corrected store/model. X4 Pro,
X4 and X3 use their independent firmware collectors; their existing scope and
measurement limits remain unchanged and are recorded in the feature matrix.

## Date label review

Android's root locale uses numeric placeholder month names (`M11`) for `MMM`.
Battery Daily now explicitly uses English, matching the approved `Thu 26 Nov`
labels. The same audit covers charge timestamps, Companion Battery's Data since
and history labels, Stats year/month charts, record dates, weekday names, finish
forecasts and Book info read dates. ISO storage/export dates remain unchanged.

`BatteryDateLabelsTest` checks the projected daily/charge labels, all twelve Stats
month names, record dates and monthly ranges with root and French device locales.
The production build, lint and 27 targeted tests pass. The native recorder
acceptance is repeated with the corrected formatter; see the date-label pair in
the capture gallery.
