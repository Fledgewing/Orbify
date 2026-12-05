# Emulator scenarios for tools/emu-loop

Step files for `tools/emu-loop run boot <firmware.bin> --steps <file>` (the runner lives on the
`tools/emu-loop` branch, `docs/design/emu-loop.md`). Each line is one eink-qemu CLI step; the
runner passes lines through as they are, so the files carry no comments.

## settings-stress.steps

20 Settings open/close cycles on the X4 Pro BookOrbit Home theme, five in each condition:

| Mark | Condition | Each cycle also opens |
|---|---|---|
| `no-wifi` | Wi-Fi never started | BookOrbit Sync, Tailscale |
| `after-wifi-scan` | Wi-Fi started for a scan, then released | Wi-Fi Networks, BookOrbit Sync |
| `wifi-connected` | joined the emulator's open network | Wi-Fi Networks, BookOrbit Sync |
| `after-failed-sign-in` | Authenticate with a wrong password, then the sign-in's restart | BookOrbit Sync |

It walks every heap after each cycle (a corrupt heap fails the runner) and fails on any panic.
State: a scratch `--state` provisioned with `tools/emu-loop seed-e2e --state <dir>`, the account's
password then changed to a wrong one on that scratch card, the e2e kit up and its fault proxy
(`tools/e2e/bofault.py`) running. Never the user's signed-in state. The runner keeps only a few
audited log lines (Home, Settings, WifiSelection screens, memory, errors and resets), so the
file waits on those and otherwise on a quiet screen; the sign-in's reason line
(`[BookOrbit] Sign-in failed: reason=wrong-credentials http=401`, patch 0104) is checked with
the eink-qemu CLI directly.

Tailscale is covered only with Tailscale off: turning it on in an unattended run prints a login
URL, which the runner refuses by design. A Tailscale-on pass needs a snapshot of a scratch state
the user signed in once (`tools/emu-loop snapshot`).

The sign-in's restart is intentional (`BookOrbitAuthActivity::onExit` -> `silentRestart()`); until
the runner allowlists it as it does Full refresh's, a run of the last block reports `reset` and
its other checks have to be read from the report.

## Fidelity limit: the Wi-Fi MAC keeps receiving after Wi-Fi stops (for docs/design/emu-loop.md)

At the reviewed emulator commit the Wi-Fi MAC model (`hw/misc/esp32s3_wifi.c`) delivers every
received frame (the fake AP's beacons, and slirp traffic while it believes the station is
associated) by DMA into the last RX descriptor ring the driver programmed (`DMA_INLINK`,
`Esp32_sendFrame`), checking only that a ring address was ever set. Nothing turns that off:

- `esp_wifi_stop()`/`esp_wifi_deinit()` free the ring's descriptors and buffers back to the heap;
  the model neither sees the MAC's clock gate nor any stop register, so it keeps writing there.
- A software CPU reset (`esp_restart()`, a panic, the sign-in's silent restart, `rst:0xc`)
  resets only the CPU (`hw/xtensa/esp32s3.c`, `esp32s3_cpu_reset`); the model is reset only by a
  QEMU system reset. `SYSTEM_CORE_RST_EN`'s `WIFIMAC_RST`, which `esp_restart_noos()` sets on the
  chip, is not modelled. After the reboot the new firmware's heap owns that memory and the MAC
  keeps writing 120-660 byte frames into it until the firmware starts Wi-Fi again.

On the device the MAC stops with its clock and is reset by `esp_restart()`, so this cannot happen
there. In the emulator it corrupts the heap at random: crashes then surface wherever the
allocator next walks or frees the damaged blocks, typically in whatever screen opens next.
Build 1025's four emulator restarts (`Settings`, `BookOrbitSettings`, `KeyboardEntry`) are this:
each came after Wi-Fi was turned off or after the sign-in's restart, before Wi-Fi started again,
and their stacks are the allocator detecting damage in unrelated code (`tlsf_free` from
`DictionaryRegistry::clear()` in `SettingsActivity::onExit()`, `tlsf_walk_pool` from
`logMemoryStats()`, a call through a destroyed `std::function` in `~SettingInfo()`).
Reproduced on 2026-12-04 with this branch's firmware: a wrong-password sign-in, its restart, then
Settings: `CORRUPT HEAP: Bad head ... Expected 0xabba1234 got 0x49500d00` in
`~SettingsActivity()`. The word that replaced the heap canary is the bytes `00 0d 'P' 'I'`: the
SSID element (id 0, length 13) of the emulator's fake access point `PICSimLabWifi`, i.e. a
beacon frame written by the MAC model. An instrumented emulator logged those 128-byte RX DMA
writes continuing after `rst:0xc` into the previous boot's ring, before the new boot set one.

Treat a heap-corruption crash after a Wi-Fi teardown or a software restart in the emulator as
this gap unless it reproduces with the gap closed (local emulator patch below) or on a device.

Local emulator patch that closes it (not in the reviewed commit): deliver RX frames only while
the driver has `DMA_IN_STATUS` (MAC offset 0x84) bit 31 set (it sets it while RX runs and writes
0 when Wi-Fi stops), and reset the MAC model when CPU 0 takes a software reset, as
`esp_restart_noos()`'s `WIFIMAC_RST` does on the chip.

Results on 2026-12-04 (X4 Pro, scratch seed-e2e state with a wrong password, e2e kit):

| Firmware | Emulator | settings-stress | Failed sign-in, then 3 Settings cycles (x3) |
|---|---|---|---|
| build 1025 | reviewed commit | panic in the `after-wifi-scan` block (`reset-or-panic`, 4th Wi-Fi scan cycle) | not run |
| this branch | reviewed commit | panic in the `after-wifi-scan` block (`reset-or-panic`, plus an emulator reboot hang) | 2 of 3 crashed (Guru `LoadProhibited`; one `CORRUPT HEAP` in `~SettingsActivity()`) |
| this branch | local Wi-Fi patch | all 20 cycles: no panic, no corrupt heap in 21 heap walks; reported `reset` only for the 5 intentional sign-in restarts (`rst:0xc`) | 3 of 3 clean |
