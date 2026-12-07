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

BookSync's `xteink/orbify/core/RefreshTime.h` applies the same fixed encoded offset to the completion UTC epoch. The Home clock and refresh stamp therefore differ when RTC and system UTC differ. An offset of UTC−07:00 explains the success stamp being one hour ahead of December Pacific time; the two reported displays imply the RTC was six hours behind system UTC. This is a source-backed explanation consistent with the observation, not a direct measurement of the physical RTC.

Neither BookOrbit response Date headers nor Tailscale sets these clocks in the inspected paths. SNTP sets system UTC; the RTC seeds boot UTC; the persisted floor protects expiration checks. Display conversion must not depend on which network path is in use.

## Repairs independent of the proposed mode

Prefer valid system UTC over the separately cached RTC for all HAL display/calendar readers. Keep fixed-offset conversion explicit and identical for Home, dates and completion labels. In 0.12, publish configured civil time through the owned Clock interface and make the native Home header consume that interface rather than a second HAL read.

Use API/saved-catalog totals for book and facet indicators, preserve total/size in the legacy facet cache, and keep unknown lists open while more pages remain. Draw indicators with the rows actually painted, including wrapping/headings.

Success announcements last only their first Home view, capped at fifteen seconds; old persisted successes remain inspectable in refresh details. Actionable failures retain their existing presentation.
