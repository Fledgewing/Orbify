# Device 1108 time repair

Status: designing; Pacific selector awaits maintainer approval.
Platforms: X4 Pro, X4 and X3. Android already uses its OS timezone; unchanged.

The device keeps UTC epochs. Prefer the synchronized system clock for display,
with the battery RTC used to seed it on boot. A background SNTP update must not
leave the Home clock reading a different clock than refresh completion.

The existing clock-offset editor gains one mode field above its manual offset:

```text
< Clock UTC offset

  [ Pacific time (automatic DST) ]

       UTC   [-] [8] : [00]      ^
                                v

           Current time 22:54

Back       Next field          Up / Down
```

The mode field cycles between Manual UTC offset and Pacific time (automatic DST).
Touch selects it; Up/Down toggles it; button Confirm includes it in the field cycle.
Editing a manual offset selects Manual. Back saves the selected mode. The default
for existing devices remains Manual. Pacific follows America/Los_Angeles modern
DST transitions, using the timestamp being formatted (including saved success
timestamps), and is stored separately from the existing manual offset.

No network request, location lookup or server identity determines the timezone.

## Confirmed source paths

Pinned CrossInk commit `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`:

- `lib/hal/HalClock.cpp:66` reads the battery RTC; `:99` applies the saved quarter-hour offset.
- `lib/hal/HalClock.cpp:218` explicitly synchronizes both system UTC and RTC; `:240` synchronizes only system UTC.
- `src/activities/network/WifiSelectionActivity.cpp:790` synchronizes the RTC only on the first successful Wi-Fi setup (or explicit clock sync).
- `lib/TrustedTime/TrustedTime.cpp:110` configures SNTP against `pool.ntp.org`, preserving process TZ; `:124` restores an expiry floor on cold boot.
- `src/activities/network/StatsUploadActivity.cpp:1141` also synchronizes system UTC before a network operation; it does not update the RTC.
- `lib/WallClock/WallClock.cpp:134` restores a best-effort SD checkpoint only while system UTC is implausible; `:172` stores the raw UTC epoch. Neither checkpoint stores a display offset.
- `src/main.cpp:1854` requests its boot seed before trusted-time initialization and adopts it at `:1860`. The repair makes that request RTC-only, separate from the getter's display-time fallback.

BookSync's `xteink/orbify/core/RefreshTime.h` applies the same fixed encoded offset once to the stored completion UTC epoch. The Home clock and refresh stamp therefore differ when RTC and system UTC differ. An offset of UTC−07:00 explains a completion stamp being one hour ahead of December Pacific time. If that completion referred to the reported moment, the displays imply a six-hour RTC/system gap. This is a source-backed explanation consistent with the observation, not a direct measurement of the physical RTC or saved offset.

Neither BookOrbit response Date headers nor Tailscale sets these clocks in the inspected paths. SNTP sets system UTC; the RTC seeds boot UTC; the persisted floor protects expiration checks. Display conversion must not depend on which network path is in use.

## Repairs independent of the proposed mode

Prefer valid system UTC over the separately cached RTC for all HAL display/calendar readers. Keep fixed-offset conversion explicit and identical for Home, dates and completion labels. In 0.12, publish configured civil time through the owned Clock interface and make the native Home header consume that interface rather than a second HAL read.

Keep boot seeding separate: read the raw RTC UTC calendar even when a warm
system clock is plausible, and return no RTC seed when hardware is absent or
unreadable. Display/calendar readers retain their preferred system-clock path.
Production-code regression cases cover that separation on both firmware lines.

Use API/saved-catalog totals for book and facet indicators, preserve total/size in the legacy facet cache, and keep unknown lists open while more pages remain. Draw indicators with the rows actually painted, including wrapping/headings.

Success announcements appear only during the first Home view after completion. Leaving Home consumes the announcement. The selector’s fifteen-second deadline takes effect on the next redraw; an idle e-ink screen may retain the previous pixels until then. Old persisted successes remain inspectable in refresh details. Actionable failures retain their existing presentation.

Home uses the compact “Full refresh done” confirmation during its first-view
window so it does not collide with the header clock. The detail screen keeps
the full completion timestamp, using the same configured UTC conversion.

Facet-list navigation removes the root row’s decorative count before adding
the listing’s own total. Both cached and network opens use the same plain-title
helper, so an old root badge cannot duplicate or contradict the page count.
