# 0.11 Full refresh: batching, presentation and time

The supplied device log contains 68 Full refresh status paints between 146,430
and 218,497 ms, with a median 744 ms interval. Manifest counters advance from
one row at 154,262 ms to 21 rows at 207,873 ms. No private log lines or network
identities are retained here.

The manifest engine previously saved each row twice: its exact manifest record
and its initial canonical book record. Each adapter save checked the storage
budget/card usage, opened a temporary file, synced it, closed it and published
it using backup/rename operations. This also created hundreds of small FAT
files/directories. The percentage checkpoint was already deduplicated by
percentage; it was **not** a checkpoint per row. Meanwhile the one-percent
phase marker fed an ETA extrapolation that changed about every 0.6 seconds,
triggering full screen recomposition even though counts and percentage had not
advanced. The SDK's existing FAST waveform is partial/DU, but repeatedly driving
it still occupies the shared display/SD SPI path on hardware.

A manifest page now has one immutable JSON-lines payload, with numeric
id/page/offset/length references in a PSRAM-allocated index. Initial book reads
seek and decode one row; they do not decode a page or require per-book files.
Hydrated/changed book records remain independent overrides. Older installed
catalogs still read their original files. The packed format publishes a v2
owner identity, so an older firmware build ignores that cache rather than
misreading the new layout; new firmware also accepts matching v1 owners. A page payload is synced/published,
then its index and IDs, then its cursor checkpoint. A 4 KiB PSRAM
scratch buffer coalesces serializer bytes into block writes; a short write
aborts publication. No internal-memory fallback is used. Page boundaries are durable;
an unfinished page replays idempotently. Seen-cursor markers record processed
input cursors, preventing a power cut between the marker and checkpoint from
incorrectly diagnosing the replay as a cursor loop. Unpublished generations
never replace the active catalog. Cancellation is checked between rows and
before checkpoint advancement; the existing storage watchdog remains active.

Automatic Full refresh paints compare the visible status, percentage and
counts and have a five-second minimum interval. An unchanged heartbeat causes
no repaint. The discovery marker alone no longer produces an ETA. Explicit
input repaints focus immediately. Progress uses the SDK FAST partial/DU waveform;
there is no full/GC progress refresh. This does not introduce a new SDK windowed
refresh API.

The real Pro simulator, SDK and SD adapter processed the same synthetic 200-row,
108-KiB HTTP page (median of three runs per fixture) at internal free 28,392 / largest 16,372 bytes:

| fixture | before | after |
|---|---:|---:|
| Host filesystem | 0.854 s; 234.2 rows/s | 0.061 s; 3280.7 rows/s |
| Existing 40 ms delay per manifest-file write | 10.660 s; 18.8 rows/s | 0.108 s; 1853.2 rows/s |
| Status paints over the 13 s delayed fixture, no input | 22 | 2 |

Amortized manifest-phase cost per row was 4.27 → 0.31 ms on the host and
53.30 → 0.54 ms in the delayed fixture.

Timing covers the first manifest response through the next page request,
including JSON, storage and checkpoint work. The explicit delay fixture exposes
per-row write cost; it is not a measured SD-card model. Host throughput exceeds
the 50 rows/s target, but physical Pro throughput is not claimed without a
device test. Run `manifest_benchmark.py BEFORE_PROGRAM AFTER_PROGRAM --repeat 3` to reproduce;
raw firmware logs, request bytes, account data and addresses remain in memory.

The active screen retains a framed status/estimate, count and percentage block
above the running-only explanation. Terminal screens show the result without
claiming the refresh continues. Controls have running actions Back, Start over,
Cancel, and terminal actions Back, Start over. Back is always the initial focus. Direction keys move focus;
Confirm activates only the focused action, the Back key leaves, and touch
activates the selected button directly. The body is the single translated line
“Full refresh keeps going if you go back.” Standard Back / Select / Previous /
Next hints remain on button devices; touch devices omit them. Start over resumes
a valid same-owner saved page. A quarantined stage is bypassed and retired before
an explicit repair starts a new generation. C3 retains its existing
framebuffer/network parking policy; simulator captures establish layout, not
physical C3 background-render acceptance.

All new screen words and formats use translation keys. HTTP 500–599 maps to
“Your server isn't ready yet (busy or starting up)”, separately from connection,
DNS, TLS, missing session and authentication failures. It is not auto-retried.

## Clock audit

The only BookSync wall-clock status formatter was `RefreshRunner::clockText`,
which used process `localtime_r` even though SNTP configures UTC. Retry timers
were already removed by the unreachable-server fix. Completion wording now
uses the device's `clockUtcOffsetQ` and 12/24-hour format; an unset zone uses a
relative age that updates as time passes. Non-default legacy offsets are recognized; selecting an offset
records intent, including an explicit UTC selection. Unknown/invalid epochs
show no fabricated clock time. Future relative labels round up to minutes.

At pinned CrossInk `0695f2e1`, other clock surfaces already pass the device
setting: `src/components/themes/BaseTheme.cpp:941` (header),
`src/components/HeaderDate.cpp:35`, and
`src/activities/settings/ClockSyncActivity.cpp:94`. Battery statistics already
apply the configured offset in `xteink/orbify/BatteryStats.cpp` and
`core/BatteryStatsCore.cpp`. UTC in `BookOrbitStatsUpload.cpp:113` and
`ReadingSyncUpload.cpp:226` is protocol data, not reader clock wording, and
remains UTC. No server time or configuration is changed.

## Regression evidence and captures

`bulk_refresh_test.cpp` checks one payload per page, absence of initial per-book
writes, legacy reads, offline windows, incremental equality, deletion, and
power cuts at payload/index/IDs/checkpoint boundaries. The old engine fails 14
assertions in the expanded test. `refresh_presentation_test.cpp` checks the
five-second gate, unchanged text, tick wraparound, all focus actions, relative
13-minute labels, configured offsets, explicit UTC and midnight rollover.
`refresh_controls_test.py` drives real buttons/touch and a real loopback 503,
checks no replay, and verifies configured/local and relative completion wording.
Done, Cancelled and failed terminal views omit the running explanation; terminal
Confirm activates the leftmost/default Back without starting another request.
The old simulator fails the default-Confirm safety check, the 503 busy/startup
wording assertion, and the configured-clock assertion with process time forced
to UTC. Existing unreachable,
authentication, storage timeout and connected-memory regressions are retained.
A real Home hold/reboot/Back scenario also guards the one-use user start intent:
the boot guard must not confuse a newly requested refresh with a view-only
status marker. A cold boot remains idle even with a retained start marker.

Before/after PNGs (running controls and terminal controls, each on Pro and the
X3-sized `simulator-X3` / default profile) are under
`~/booksync-review/captures/refresh-controls/`. These deliberately use a stable
memory wait to inspect controls without contacting a server. Images contain
only synthetic UI state; no device-log information is shown.

The coordinator-review captures add before/after mid-progress and failed states
for both layouts. A loopback fixture drives real catalog work, then keeps a
response pending while the screen is captured: Pro reaches 37% with 62 books
saved; the C3 small-catalog path reaches 65% with 74 books saved. The status,
remaining-time estimate, counts and progress bar share one framed block. The
theme's percentage caption is included in its height. Failed frames use a
loopback 503. Existing after frames are updated; reviewed frames are retained
with a `reviewed-` prefix. No injected progress snapshot or device data is used.
