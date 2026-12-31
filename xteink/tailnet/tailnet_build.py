"""PlatformIO pre-script: layer Tailscale (MicroLink) onto an unmodified CrossInk build.

Wired in by the overlay's platformio.local.ini, which upstream already loads
(`extra_configs = platformio.local.ini`). It:

1. compiles MicroLink (an ESP-IDF component) as a static library against the
   framework's prebuilt ESP-IDF, with tailnet/ml_config.h standing in for Kconfig;
2. compiles the shim (tailnet/shim) straight into the program, so its
   initVariant() hook and lwip_getaddrinfo wrapper are always linked;
3. points the over-the-air updater at this overlay's releases, so an update
   never swaps the reader back to a build without Tailscale.

In a simulator env (SIM_ENVS below: upstream's SDL host build, xteink/test/e2e/) it sets the
same switches from the matching reader's column and compiles tailnet/sim instead of MicroLink and
the shim: Tailscale does not run on a host, so the test server is reached directly.
"""

import json
import os
import re
import runpy

Import("env")  # noqa: F821  (SCons builtin)

# Over-the-air updates come from BookSync's firmware releases (AGENTS.md "Releases"): Android and
# firmware share the repo, the firmware's tags are xteink-v<version>, and "latest" is always
# Android. GitHub's release list sorts prefixed tags after every v<version> release, so the
# updater reads a feed instead: the newest stable and pre-release firmware releases, in GitHub's
# release-list format, written by .github/workflows/xteink.yml to the xteink-feed branch. The
# overlay patch ota-tag-prefix makes the updater read that list and keep xteink-v tags.
OVERLAY_REPO = os.environ.get("TAILNET_OVERLAY_REPO", "Fledgewing/BookSync")
LEGACY_OVERLAY_REPO = "Fledgewing/Orbify"
OTA_TAG_PREFIX = os.environ.get("TAILNET_OTA_TAG_PREFIX", "xteink-v")
OTA_FEED = os.environ.get(
    "TAILNET_OTA_FEED", f"https://raw.githubusercontent.com/{OVERLAY_REPO}/xteink-feed/xteink/releases.json"
)

# The overlay's tailnet/ directory is symlinked into the CrossInk checkout;
# resolve through the link to find the overlay root and the MicroLink submodule.
here = os.path.realpath(os.path.join(env.subst("$PROJECT_DIR"), "tailnet"))  # noqa: F821
overlay_root = os.path.dirname(here)
# One BookSync identity on all readers; legacy tags remain until the 0.12 transition.
version_api = runpy.run_path(os.path.join(os.path.dirname(overlay_root), "tools", "booksync-version.py"))
booksync_version = version_api["build_identity"](version_api["version"](), os.environ.get("BOOKSYNC_TEST_RUN"))
with open(os.path.join(os.path.dirname(overlay_root), "tools", "upstreams.lock"), encoding="utf-8") as lock_file:
    crossink_base = next(line.split()[2].removeprefix("v") for line in lock_file
                         if line.startswith("crossink-v2.0 "))
# Shared Android/X4 choices: generate directly from the schema, including 64-bit sizes.
settings_schema = os.path.join(os.path.dirname(overlay_root), "shared", "settings", "schema.json")
with open(settings_schema, encoding="utf-8") as settings_file:
    shared_settings = json.load(settings_file)["settings"]
settings_dir = env.subst("$BUILD_DIR") + "/orbify-settings"  # noqa: F821
os.makedirs(settings_dir, exist_ok=True)
settings_lines = ["#pragma once", "namespace OrbifySettings {", "struct Choice { const char* key; const char* title; const char* initial; const char* const* values; const char* const* labels; unsigned count; };"]
settings_keys = ("storage_limit_mb", "wifi_mode", "wifi_idle_min")
for setting in shared_settings:
    if setting["key"] not in settings_keys:
        continue
    key = setting["key"]
    for field, source in (("values", "id"), ("labels", "label")):
        settings_lines.append("inline constexpr const char* " + key + "_" + field + "[] = {" + ",".join(json.dumps(v[source]) for v in setting["values"]) + "};")
settings_lines.append("inline constexpr Choice choices[] = {")
for setting in shared_settings:
    if setting["key"] in settings_keys:
        key = setting["key"]
        settings_lines.append("{" + json.dumps(key) + "," + json.dumps(setting["label"]) + "," + json.dumps(str(setting["default"])) + "," + key + "_values," + key + "_labels," + str(len(setting["values"])) + "},")
settings_lines.extend(["};", "}"])
with open(os.path.join(settings_dir, "OrbifySettingsChoices.h"), "w", encoding="utf-8") as settings_file:
    settings_file.write("\n".join(settings_lines) + "\n")
env.Append(CPPPATH=[settings_dir])  # noqa: F821

ml_dir = os.path.join(overlay_root, "third_party", "microlink", "components", "microlink")
wg_dir = os.path.join(ml_dir, "components", "wireguard_lwip", "src")
shim_dir = os.path.join(here, "shim")
config_h = os.path.join(here, "ml_config.h")

# The notice is one shared source, also packaged by the Android surfaces.
_about_dir = os.path.join(os.path.dirname(overlay_root), "shared", "about")
_about_out = os.path.join(env.subst("$BUILD_DIR"), "orbify-about")
runpy.run_path(os.path.join(_about_dir, "generate.py"))["generate"](
    os.path.join(_about_dir, "credits.json"), os.path.join(_about_out, "OrbifyCredits.h"))
env.Append(CPPPATH=[_about_out])

pioenv = env.subst("$PIOENV")  # noqa: F821
# Upstream's simulator envs (platformio.ini [simulator-base]) and the reader whose switch column
# each one takes. overlay/platformio.local.ini hooks this script into each of them.
SIM_ENVS = {"x4-pro-simulator": "x4-pro", "x4-classic-simulator": "x4-classic", "simulator-X3": "default"}
SIMULATOR = pioenv in SIM_ENVS
# Size optimization and LTO for hardware reader activities. This already keeps
# the X3 within budget; the final 2.0 base needs it on the X4 Pro as well.
# The catalog adapter shares this policy; OTA, TLS, MicroLink and simulator
# sources keep their existing flags.
SMALL_READER_ENVS = ("default", "x4-pro", "x4-classic")
if pioenv in SMALL_READER_ENVS:
    def small_reader(node_env, node):
        build_env = node_env.Clone()
        build_env.Append(CCFLAGS=["-Oz", "-flto"])
        return build_env.Object(node)
    env.AddBuildMiddleware(small_reader, "*src/activities/reader/*")
    # Catalog controls share templates with the owned cache/client. Keep the
    # same fixed-slot policy at these callers without changing any UI feature.
    env.AddBuildMiddleware(small_reader, "*src/activities/browser/bookorbit/*")
    env.AddBuildMiddleware(small_reader, "*src/activities/network/BookOrbitHomeRefreshActivity.cpp")  # noqa: F821
    env.AddBuildMiddleware(small_reader, "*src/network/BookOrbitCatalogClient.cpp")
    # Checked storage grows without exceptions; keep the owned storage/runner
    # units in the same fixed-slot size policy as reader activities.
    env.AddBuildMiddleware(small_reader, "*src/orbify/*")

sim_dir = os.path.join(here, "sim")

if not SIMULATOR and not os.path.isfile(os.path.join(ml_dir, "include", "microlink.h")):
    raise RuntimeError(
        f"MicroLink not found at {ml_dir}; run `git submodule update --init` in the overlay repo"
    )

# Every CrossInk ESP32-S3 reader has 8 MB PSRAM; the ESP32-C3 (X3/X4) has none.
# A simulator env has no board: it takes its reader's.
has_psram = (SIM_ENVS[pioenv] != "default" if SIMULATOR
             else env.BoardConfig().get("build.mcu", "") == "esp32s3")  # noqa: F821


# --- Per-device switches ---------------------------------------------------------
# ONE table for every memory/behaviour switch: one row per switch, one column
# per env. "default" is the X3 and the X4 (ESP32-C3, no PSRAM), "x4-pro" and
# "x4-classic" the ESP32-S3 readers (8 MB PSRAM); any other env takes its
# chip's column (C3 -> default, S3 -> x4-pro). None leaves the switch to its
# header default (#ifndef). Override one for a build with an environment
# variable of the same name, e.g. ML_TASK_TUNNEL_STACK=8192 pio run -e default.
# Where each value goes:
#   ML_* / CONFIG_ML_*      MicroLink and the shim only (ml_config.h territory);
#   WOLFSSL_SWITCH_DEFINES  the wolfSSL defines they stand for (whole build);
#   everything else         a -D for the whole build (CrossInk, MicroLink, shim).
# Rule: an improvement with no functional or performance downside is on for
# every env; a trade-off (smaller queues, stacks, caches, DERP only...) is on
# for "default" only.
SWITCH_ENVS = ("default", "x4-pro", "x4-classic")
SWITCHES = {
    #                                     default  x4-pro  x4-classic
    # --- MicroLink fork (small-memory client mode); CONFIG_ML_LITE is the X3's master default.
    "CONFIG_ML_LITE":                     (1,      None,   None),
    "ML_LITE_TASKS":                      (1,      1,      1),      # DERP + WireGuard in one task
    "ML_LITE_CONTEXT":                    (1,      0,      0),      # small microlink_t, few peers
    "ML_LITE_NO_DIRECT":                  (2,      0,      0),      # 2: DERP only with the framebuffer kept; parked boots may go direct
    "ML_LITE_SMALL_FILTER":               (1,      0,      0),
    "ML_LITE_DERP_WOLFSSL":               (1,      0,      0),      # DERP TLS on wolfSSL
    "ML_LITE_CONTROL_PLAIN":              (1,      0,      0),      # control on port 80, 443 fallback
    "ML_LITE_CONTROL_ONESHOT":            (1,      0,      0),      # control then close
    "ML_LITE_STREAM_MAP":                 (1,      0,      0),      # streamed MapResponse
    "ML_LITE_CACHED_START":               (1,      0,      0),      # skip control when cached state is valid
    "ML_LITE_DERP_AFTER_CONTROL":         (1,      0,      0),      # relay connects after the session closed
    "ML_LITE_REG_ONEBUF":                 (1,      1,      1),      # one 4 KB RegisterResponse buffer
    "ML_LITE_DERP_FRAME_CAP":             (4096,   4096,   4096),   # larger DERP frames drained, not allocated
    "ML_LITE_DERP_LAZY":                  (1,      0,      0),      # region table only when needed
    "ML_LITE_DERP_TRIM":                  (1,      0,      0),      # region table trimmed after a session
    "ML_LITE_RX_ONEBUF":                  (1,      0,      0),      # relayed packets: one buffer, decrypted in place
    "ML_LITE_SMALL_QUEUES":               (1,      0,      0),      # wg_rx 4, derp_tx 4, disco 1, peer_update 4
    "ML_LITE_NACL_CACHE_SLOTS":           (2,      0,      0),      # DISCO shared keys (0 = 24)
    "ML_WG_REKEY_AFTER_S":                (0,      0,      0),      # test: WireGuard rekey after N s (0 = 120)
    "ML_DERP_RATE_LOG":                   (1,      1,      1),      # measurement: relay rate/drops/busy every 10 s
    "ML_LITE_MAX_PEERS":                  (1,      None,   None),   # peer table with ML_LITE_CONTEXT
    "ML_TASK_TUNNEL_STACK":               (5120,   16384,  16384),  # S3: larger than old 14 KiB DERP / 8 KiB WG stacks
    "CONFIG_ML_MAX_PEERS":                (8,      None,   None),
    "CONFIG_ML_H2_BUFFER_SIZE_KB":        (48,     None,   None),   # map buffers in internal RAM
    "CONFIG_ML_JSON_BUFFER_SIZE_KB":      (48,     None,   None),
    # --- System (shim/TailnetSysSwitches.h). Stack sizes are bytes, 0 = the framework's
    # own size. S3 QEMU first-HTTPS high-water use: timer 976, TCP/IP 1680,
    # system events 1924, timer service 744 bytes. Keep 792–2096 bytes above
    # those measurements; final full-refresh/settings gates validate the caps.
    # X3 sizes retain its catalog/download/sync measurements.
    "TAILNET_STACK_LOG":                  (1,      0,      0),      # measurement: task stack report
    "TAILNET_TASK_STACK_WRAP":            (1,      1,      1),      # links the size table below
    "TAILNET_STACK_ESP_TIMER":            (2048,   3072,   3072),      # 4608: X3 used ~0.4 KB
    "TAILNET_STACK_TCPIP":                (3072,   3584,   3584),      # 4608: X3 used ~1.2 KB
    "TAILNET_STACK_ARDUINO_EVENTS":       (0,      0,      0),      # 4096: X3 used ~2.3 KB, kept
    "TAILNET_STACK_SYS_EVT":              (2048,   3072,   3072),      # 4608: X3 used ~0.9 KB
    "TAILNET_STACK_WIFI":                 (0,      0,      0),      # driver's own size (not tunable)
    "TAILNET_STACK_TMR_SVC":              (1024,   1536,   1536),      # 2560: X3 used ~0.3 KB
    "TAILNET_LAZY_WORKER":                (1,      1,      1),      # tailnet worker only while needed
    "TAILNET_WORKER_STACK":               (4096,   6144,   6144),   # worker stack bytes; 6144: X3 used ~2.6 KB
    # Low-memory stop only when free RAM stays < 8 KB this long (ms); 0 = first sample (lite builds only).
    "TAILNET_LOW_MEMORY_HOLD_MS":         (5000,   0,      0),
    # --- WiFi driver init (shim/TailnetWifiMem.c). Buffer counts: 0 = the framework's
    # count; any count set also turns AMPDU TX off and caps the RX BA window.
    # Small tier: the live catalog (framebuffer kept) and every boot not listed below.
    "TAILNET_WIFI_STATIC_RX":             (2,      2,      2),
    "TAILNET_WIFI_DYNAMIC_RX":            (4,     16,     16),
    "TAILNET_WIFI_DYNAMIC_TX":            (4,      8,      8),      # S3 wrapper selects static TX instead
    "TAILNET_WIFI_STATIC_TX":             (0,      4,      4),      # S3 always selects static TX for external software storage
    "TAILNET_WIFI_RX_MGMT":               (3,      0,      0),      # RX mgmt buffers 5 -> 3 (0 = keep)
    # Parked tier: boots that park the framebuffer or draw nothing while WiFi is up
    # (BookOrbit syncs, download, Home refresh/shelves, login/auth; by name in TailnetNetPhase.cpp), ~80-118 KB free.
    # All three counts set = the tier is on; AMPDU TX stays off.
    "TAILNET_WIFI_PARKED_STATIC_RX":      (3,      0,      0),
    "TAILNET_WIFI_PARKED_DYNAMIC_RX":     (8,      0,      0),
    "TAILNET_WIFI_PARKED_DYNAMIC_TX":     (8,      0,      0),
    "TAILNET_WIFI_PARKED_RX_MGMT":        (5,      0,      0),      # the framework's 5
    # The OTA boot takes the parked tier as well (TailnetNetPhase.cpp tailnet_wifi_parked_boot).
    "TAILNET_WIFI_NO_NVS":                (1,      1,      1),      # WiFi driver config never in NVS
    "TAILNET_WIFI_ALLOC_COUNT":           (0,      0,      0),      # measurement: WiFi driver heap totals
    # --- Network boots (ui/TailnetNetPhase.cpp)
    "TAILNET_PROBE_CATALOG_LIVE":         (1,      None,   None),   # Tailscale in the catalog boot, screen kept
    "TAILNET_PARK_DURING_CONNECT":        (1,      0,      0),      # live catalog: cached start kept, else control parked + restart
    # --- CrossInk patches 0004 (memory cuts, include/CrossInkTailnetCuts.h) and 0005 (WiFi join).
    # BookOrbit sync: a new TLS session needs this much free heap (0 = upstream's 55000)...
    # The S3 boards: strict PSRAM TLS leaves only the measured request reserve; a
    # handshake needs internal RAM only for Wi-Fi and lwIP buffers.
    "CROSSINK_TAILNET_SYNC_TLS_FLOOR":    (35000,  12288,  12288),
    # ...and a largest free block this big (measured X3 handshake peaks: up to 24.0 KB). The X4s put
    # allocations over 4 KB in PSRAM, wolfSSL's buffers included: an 8 KB internal block is enough
    # there, and 24 KB refused the copy refresh's match check at 39 KB free. With wolfSSL in
    # PSRAM the X4s need only a Wi-Fi-buffer-sized block: 4 KB (.167 had 7 KB).
    "CROSSINK_TAILNET_SYNC_TLS_BLOCK":    (24576,  4096,   4096),
    # The TLS PSRAM hook: wolfSSL allocates from PSRAM (orbify/HeapFloor.h installTlsPsram), and the floors
    # that measure internal RAM count only what is left there. The simulators take their reader's
    # column, so the scenarios run against the X4s' floors.
    "CROSSINK_TAILNET_TLS_PSRAM":         (0,      1,      1),
    # Select the SDK ROM transport, including main's periodic-MEM guard when
    # HWCDC reports disconnected after a warm reset. Keep C3's board default.
    "FREEINK_LOG_TRANSPORT": (None, "FREEINK_LOG_TRANSPORT_ROM_PRINTF", "FREEINK_LOG_TRANSPORT_ROM_PRINTF"),
    # ...and a request on a kept session this much free (20000 refused .167's match check).
    "CROSSINK_TAILNET_SYNC_KEPT_FLOOR":   (20000,  12000,  12000),
    # Catalog bursts (open, Home refresh, shelf options) share one keep-alive connection.
    "CROSSINK_TAILNET_CATALOG_KEEPALIVE": (1,      1,      1),
    # ...and in the catalog boot (BOOKORBIT_CATALOG) one connection for the whole boot, not per
    # burst: its wolfSSL session sits in the TLS arena, so list screens reuse it instead of a fresh
    # handshake next to the resident UI. Inert on the S3 readers (no catalog boot there).
    "CROSSINK_TAILNET_CATALOG_BOOT_SESSION": (1,   1,      1),
    # Catalog JSON filters built after the download instead of during it.
    "CROSSINK_TAILNET_FILTER_AFTER_TLS":  (1,      1,      1),
    # wolfSSL (whole library): RSA public-key operations only (RsaKey 5368 -> ~2140 B).
    # Needs WOLFSSL_NO_CLIENT_AUTH, which drops the client-certificate signing code: the
    # reader never presents a client certificate (no wolfSSL_use_* call anywhere)...
    "CROSSINK_TAILNET_WOLFSSL_RSA_PUBLIC_ONLY": (1, 1,      1),
    # ...and no session cache (784 B of .bss): nothing calls wolfSSL_set_session, so the
    # client cache was written and never read. Needs MicroLink lite-xcuts (ml_derp.c
    # skips wolfSSL_CTX_set_session_cache_mode, which NO_SESSION_CACHE removes).
    "CROSSINK_TAILNET_WOLFSSL_NO_SESSION_CACHE": (1, 1,     1),
    # .bss moved to the heap until used: dictionary worker stack (4452 B), MiniBidi
    # buffers (3072 B), font prewarm scan array (2052 B).
    "CROSSINK_TAILNET_DICT_STACK_ON_DEMAND": (1,   1,      1),
    "CROSSINK_TAILNET_BIDI_ON_DEMAND":    (1,      1,      1),
    "CROSSINK_TAILNET_FONT_SCAN_ON_DEMAND": (1,    1,      1),
    # Catalog rows: the five strings of a row in one heap block (patch 0010). The 60-row
    # window reserve ~8.6 KB -> ~2.4 KB, one block per row instead of one per long string.
    "CROSSINK_TAILNET_PACKED_ROWS":       (1,      0,      0),
    # loopTask stack in a network boot, bytes (0 = FreeInkUI's 16 KB everywhere).
    "CROSSINK_TAILNET_NET_LOOP_STACK":    (10240,  0,      0),      # X3 catalog used ~8.6 KB: keep
    # Render task (ActivityManager) stack in a network boot, bytes (patch 0006; 0 = upstream's 8 KB).
    "CROSSINK_TAILNET_NET_RENDER_STACK":  (6144,   0,      0),      # 8192: X3 used ~2.6 KB
    # Catalog root: no entry-count requests unless cached. Off everywhere: with
    # keep-alive the counts cost round trips, not handshakes, and skipping them shows.
    "CROSSINK_TAILNET_SKIP_ROOT_COUNTS":  (0,      0,      0),
    # wolfSSL arena for BookOrbit/catalog requests, bytes (0 = off): one block reserved
    # when WiFi joins, before Tailscale (and before the framebuffer is parked, so it never
    # sits in the framebuffer's hole), so a fragmented heap cannot fail a handshake.
    # X3 next2: a fresh handshake peaked at 24,280 and spilled one 5,340 B block at 28 KB;
    # 32 KB holds a whole one, also on a reconnect deep into browsing (check the spill lines).
    "CROSSINK_TAILNET_TLS_ARENA":         (32768,  0,      0),
    # Arena placement: best fit keeps the large free run whole. Inert without an arena.
    "CROSSINK_TAILNET_TLS_ARENA_BEST_FIT": (1,     1,      1),
    "CROSSINK_TAILNET_WIFI_FAST_JOIN":    (1,      1,      1),      # patch 0005: last channel+BSSID first
    # Patch 0007: a download boot that ran with the network parked (the C3 with Tailscale)
    # restarts into the catalog at the listing it came from instead of ending on Home.
    # Inert on the S3 readers: nothing parks there, they download in place and stay in the catalog.
    "CROSSINK_TAILNET_DOWNLOAD_BACK_TO_CATALOG": (1, 1,     1),
    # Patch 0011: a screen waiting for input in a parked boot (the sync's position prompt) gets the
    # framebuffer back with WiFi and Tailscale kept when the heap has the block; else WiFi goes off and
    # an upload chosen restarts the sync pre-answered. The X4s never park (no-op there).
    "CROSSINK_TAILNET_PROMPT_KEEPS_NETWORK": (1,   0,      0),
    # Patch 0013: a parked download boot takes the framebuffer back beside Tailscale before the
    # download when the largest block holds it plus the margin (bytes, for the download's TLS),
    # and shows the progress bar; else the static "Downloading" screen. The X4s never park.
    "CROSSINK_TAILNET_DOWNLOAD_PROGRESS": (1,      0,      0),
    "CROSSINK_TAILNET_DOWNLOAD_PROGRESS_MARGIN": (40000, 40000, 40000),
    # Patch 0024: the frontlight written to the driver again after the first paint of each boot
    # and a second later (an X4 Pro could wake dark with its light on). No-op without a light.
    "CROSSINK_TAILNET_FRONTLIGHT_REAPPLY": (1,     1,      1),
    # Patch 0030: the update check gets 15 s per read and one retry on a fresh connection (an X3
    # timed out mid-list with the heap at its lowest; a retry after a restart got through).
    "CROSSINK_TAILNET_OTA_CHECK_RETRY":   (1,      1,      1),
    # --- CrossInk 2.x flash cuts (X3 only: rc2 plus Tailscale is ~199 KB over the C3's 6.25 MB app slot).
    # Each removes one upstream feature from the build the way upstream drops OPDS there: no menu entry,
    # a saved setting that points at it reads as unavailable.
    "CROSSINK_TAILNET_NO_NEARBY":         (1,      0,      0),      # Nearby book/position/stats transfer
    "CROSSINK_TAILNET_NO_MDNS":           (1,      0,      0),      # web server/Calibre by IP only
    "CROSSINK_TAILNET_NO_PLUGINS":        (1,      0,      0),      # plugin hub, catalog, events, web routes
    "CROSSINK_TAILNET_NO_ASSET_DOWNLOADS": (1,     0,      0),      # language/hyphenation packs: copy to SD
    # wolfSSL error-code text (logs show the number); no run-time cost.
    "CROSSINK_TAILNET_WOLFSSL_NO_ERROR_STRINGS": (1, 0,     0),
    # --- CrossInk 2.x features.
    # Patch 0022: BookOrbit "Sync While Reading" (Smart sync only): WiFi, Tailscale and the
    # progress sync in a background task with the book open. Not on the X3: a TLS session
    # does not fit beside an open book there.
    "CROSSINK_TAILNET_BACKGROUND_SYNC":   (0,      1,      1),
    # Patch 0052: About credit is omitted on the flash-constrained X3.
    "CROSSINK_TAILNET_ABOUT_CREDIT":      (0,      1,      1),
    # Patch 0023: optional settings PIN (off until one is set in Settings > Settings PIN).
    "CROSSINK_TAILNET_SETTINGS_PIN":      (1,      1,      1),
    # Patch 0025: battery stats in the orbit-battery-stats/1 format (docs/design/XTEINK-BATTERY-STATS.md).
    # 0 off, 1 record (/.crossink/battery.bin), 2 + Settings > System > Battery stats writes
    # /battery_stats.json, 3 + the rates on that page and an export when USB Drive mode starts.
    "CROSSINK_TAILNET_BATTERY_STATS":     (2,      3,      3),
    # --- BookSync features (xteink/orbify, docs/design/end-of-book/DESIGN.md, ROADMAP items 1 and 2).
    # Patch 0027: reaching the end of a book marks it finished; BookOrbit syncs send it.
    "CROSSINK_TAILNET_ORBIFY_FINISH":     (1,      1,      1),
    "CROSSINK_TAILNET_ORBIFY_COPY_CHECK": (1,      1,      1),
    "CROSSINK_TAILNET_ORBIFY_COPY_REFRESH": (1,    1,      1),
    # Ratings on the end-of-book page (item 2): not on the X3 (G31).
    # W17: keep the X3 image byte-for-byte unchanged at its 99.5% flash gate.
    "CROSSINK_TAILNET_ORBIFY_STATUS":     (0,      1,      1),
    "CROSSINK_TAILNET_ORBIFY_RATING":     (0,      1,      1),
    # Patch 0028, the End-of-Book page (item 2). The X3's flash drop order (design §5): lower
    # SUGGESTIONS to 0 first, then AUTHOR_ROW to 0, if `default` crosses the 99.5% CI gate.
    "CROSSINK_TAILNET_ORBIFY_SUGGESTIONS": (2,     2,      2),
    "CROSSINK_TAILNET_ORBIFY_AUTHOR_ROW": (1,      1,      1),
    # Patch 0029, the write-through cache in front of BookOrbit (item 4,
    # docs/design/write-through-cache.md): PSRAM windows on S3, bounded exact pages on C3.
    "CROSSINK_TAILNET_ORBIFY_CACHE":      (1,      1,      1),
    # Patch 0035, the offline mirror, Full refresh and the catalog's ⟳ (write-through-cache.md
    # "Offline mirror", local-first DESIGN decisions 36-37): S3 bulk and C3 SD-journal page walk.
    "CROSSINK_TAILNET_ORBIFY_MIRROR":     (1,      1,      1),
    # Patch 0036, the next book's cover on the End-of-Book page: X4 Pro and X4 only (the X3's flash);
    # it keeps its ETags in the cache above.
    "CROSSINK_TAILNET_ORBIFY_EOB_COVER":  (0,      1,      1),
    # Patch 0039, the sleep screen (ROADMAP 11, docs/design/lock-screen.md): BookOrbit Pick, its
    # batch of covers on the card, and the text and battery extras. X4 Pro and X4 only: the X3 builds
    # none of it, its settings' strings included (ORBIFY_I18N_SKIP below).
    "CROSSINK_TAILNET_ORBIFY_SLEEP":      (0,      1,      1),
    # Patch 0050, signed firmware updates (docs/design/release-signing.md): the updater checks the
    # feed's release-key signature; shared/release-signing.json holds the key and whether it blocks.
    "ORBIFY_OTA_SIGNATURE":               (1,      1,      1),
    # Patch 0051, the BookOrbit server's TLS is verified: the Let's Encrypt roots or the certificate
    # the user trusted at login (docs/design/server-tls.md). Tailnet hosts stay unverified. Not on
    # the X3: it costs ~9.6 KB of flash (code, the two roots, wolfSSL's chain checks) and the X3 had
    # 7.7 KB left under the 99.5% gate.
    "CROSSINK_TAILNET_ORBIFY_SERVER_TLS": (0,      1,      1),
}
# Switches that stand for wolfSSL defines rather than a define of their own.
WOLFSSL_SWITCH_DEFINES = {
    "CROSSINK_TAILNET_WOLFSSL_RSA_PUBLIC_ONLY": ["WOLFSSL_RSA_PUBLIC_ONLY", "WOLFSSL_NO_CLIENT_AUTH"],
    "CROSSINK_TAILNET_WOLFSSL_NO_SESSION_CACHE": ["NO_SESSION_CACHE"],
    "CROSSINK_TAILNET_WOLFSSL_NO_ERROR_STRINGS": ["NO_ERROR_STRINGS"],
}
SWITCH_COLUMN = SIM_ENVS.get(pioenv) or (pioenv if pioenv in SWITCH_ENVS else ("x4-pro" if has_psram else "default"))


# Simulator builds: switches for radio and flash hardware a host does not have (the reader's
# column otherwise).
SIM_SWITCHES = {
    "CROSSINK_TAILNET_WIFI_FAST_JOIN": 0,  # reads the Wi-Fi driver's NVS
    "CROSSINK_TAILNET_BATTERY_STATS": 0,   # the fuel gauge, ADC and Wi-Fi driver events
    "CROSSINK_TAILNET_SETTINGS_PIN": 0,    # NVS and RTC memory
    "CROSSINK_TAILNET_TLS_ARENA": 0,       # X3: an arena in the on-device wolfSSL's allocator
    "CROSSINK_TAILNET_ORBIFY_SERVER_TLS": 0,  # the device's wolfSSL and SD card
}


def switch_value(name):
    """The switch's value for this build (env var, else its row); None = header default."""
    if name in os.environ:
        return int(os.environ[name], 0)
    if SIMULATOR and name in SIM_SWITCHES:
        return SIM_SWITCHES[name]
    return SWITCHES[name][SWITCH_ENVS.index(SWITCH_COLUMN)]


SWITCH_VALUES = {name: switch_value(name) for name in SWITCHES}

# Sources whose StrIds a reader builds without: gen_i18n.py (patched by 0039, run after this script
# in the same process) leaves them out of its scan, so their strings stay out of the string table.
_I18N_SKIP = []
if not SWITCH_VALUES["CROSSINK_TAILNET_ORBIFY_SLEEP"]:
    _I18N_SKIP += ["SleepSettings.cpp", "SleepListActivity.cpp"]
if not SWITCH_VALUES["CROSSINK_TAILNET_ORBIFY_SERVER_TLS"]:
    _I18N_SKIP += ["ServerTrustNet.cpp"]
os.environ["ORBIFY_I18N_SKIP"] = ",".join(_I18N_SKIP)

print(f"Tailnet switches for {pioenv} (column {SWITCH_COLUMN}):")
for _name, _value in SWITCH_VALUES.items():
    _src = " (env override)" if _name in os.environ else ""
    print(f"  {_name:<42} {'header default' if _value is None else _value}{_src}")

ML_DEFINES = []       # MicroLink + shim only (appended in _process_project_deps_with_tailnet)
# SdFat maintains the count on every allocation/free. Without this its
# freeClusterCount() walks the entire FAT after SDK usage-cache invalidation.
# Apply to every TU/library: the option also changes FatPartition's layout.
_global_defines = [("MAINTAIN_FREE_CLUSTER_COUNT", 1)]  # the whole build
for _name, _value in SWITCH_VALUES.items():
    if _value is None:
        continue
    if _name in WOLFSSL_SWITCH_DEFINES:
        # The simulator links the host's wolfSSL library: its headers must keep that build's config.
        if _value and not SIMULATOR:
            _global_defines += WOLFSSL_SWITCH_DEFINES[_name]
    elif _name.startswith(("ML_", "CONFIG_ML_")):
        ML_DEFINES.append((_name, _value))
    else:
        _global_defines.append((_name, _value))
env.Append(CPPDEFINES=_global_defines)  # noqa: F821

# CROSSINK_TAILNET_NO_MDNS: the Arduino ESPmDNS library is linked as objects, so its global MDNS
# responder would keep ~22 KB of IDF mdns even with nothing calling it. Leave the library out.
if SWITCH_VALUES.get("CROSSINK_TAILNET_NO_MDNS"):
    _cfg = env.GetProjectConfig()  # noqa: F821
    _section = "env:" + pioenv
    _ignored = list(_cfg.get(_section, "lib_ignore", []) or [])
    if "ESPmDNS" not in _ignored:
        _cfg.set(_section, "lib_ignore", _ignored + ["ESPmDNS"])

# The C3's DERP relay TLS runs on wolfSSL (ML_LITE_DERP_WOLFSSL): the application already compiles Arduino-wolfSSL from
# source, and its session is ~5 KB once connected against the prebuilt
# mbedTLS's ~37 KB. Verifying Tailscale's relays (Let's Encrypt ECDSA chains,
# signed with ecdsa-with-SHA384 by P-384 keys) needs SHA-384, which that build
# leaves out, and SP math for P-384 keeps the handshake peak at ~24 KB instead
# of ~43 KB with fast-math bignums. These apply to the whole wolfSSL library.
derp_wolfssl = bool(SWITCH_VALUES.get("ML_LITE_DERP_WOLFSSL")) and not SIMULATOR
if derp_wolfssl:
    env.Append(CPPDEFINES=["WOLFSSL_SHA384", "WOLFSSL_SHA512", "WOLFSSL_SP_384"])  # noqa: F821

# --- 1. MicroLink as a library ------------------------------------------------

# Same source list as MicroLink's CMakeLists.txt. Cellular, failover and the
# config web server compile to stubs when their CONFIG_ML_* switch is off.
ML_SRCS = [
    "microlink.c", "ml_coord.c", "ml_coord_tls.c", "ml_map_stream.c", "ml_derp.c", "ml_net_io.c",
    "ml_wg_mgr.c", "ml_stun.c", "ml_noise.c", "ml_h2.c", "ml_udp.c", "ml_filter.c",
    "ml_routes.c", "ml_nat66.c", "ml_ota.c", "ml_tcp.c", "ml_peer_nvs.c",
    "ml_zerocopy.c", "ml_cellular.c", "ml_at_socket.c", "ml_at_validate.c",
    "ml_net_switch.c", "ml_config_httpd.c",
]
WG_SRCS = ["wireguard.c", "wireguardif.c", "wireguard-filter.c", "crypto.c", "wireguard-platform-esp32.c"]
WG_CRYPTO = ["blake2s.c", "chacha20.c", "chacha20poly1305.c", "poly1305-donna.c", "x25519.c"]

# Framework include paths and flags are only set inside BuildProgram()
# (ProcessProgramDeps -> BuildFrameworks), after pre-scripts run. Hook the next
# step, ProcessProjectDeps, so the clones below inherit the full environment and
# our objects still reach the program's link.
_orig_process_project_deps = env.ProcessProjectDeps  # noqa: F821


def _process_project_deps_with_tailnet(env):
    _orig_process_project_deps()
    if pioenv in SMALL_READER_ENVS:
        env.Append(LINKFLAGS=["-flto"])
    if os.path.basename(env.subst("$PROJECT_SRC_DIR")) == ".dummy":
        # The framework's lib-builder pass (custom_sdkconfig) links a dummy sketch to
        # rebuild the ESP-IDF libraries. It has none of CrossInk's libraries (CrossInk v2:
        # not even Arduino-wolfSSL, which MicroLink's DERP TLS needs), and nothing of
        # ours belongs in it: no MicroLink, no shim, no link wraps.
        print("Tailnet overlay: framework lib-builder pass, MicroLink and the shim left out")
        return
    ml_env = env.Clone()
    ml_env.Append(
        CPPPATH=[os.path.join(ml_dir, "include"), os.path.join(ml_dir, "src"), wg_dir,
                 os.path.join(wg_dir, "crypto", "refc"), shim_dir],
        # The framework compiles logs below ERROR out; MicroLink and the shim
        # keep INFO so TailnetLog.cpp can show them on the Tailscale screen.
        CPPDEFINES=["WIREGUARD_CRYPTO_REFC", ("LOG_LOCAL_LEVEL", 3)],
        CCFLAGS=["-include", config_h, "-Wno-stringop-overread"],
    )
    # Per-device switches (SWITCHES above). The peer table stays small
    # (ml_config.h: 16; 8 on the C3): the reader only needs its servers, and
    # tailnet_ensure_peer() pins one that a large tailnet would otherwise leave out.
    ml_env.Append(CPPDEFINES=ML_DEFINES)

    if derp_wolfssl:
        # ml_derp.c includes wolfSSL; the defines (WOLFSSL_USER_SETTINGS, ...)
        # come with the cloned environment, the headers from its library.
        wolfssl_src = os.path.join(env.subst("$PROJECT_LIBDEPS_DIR"), pioenv, "Arduino-wolfSSL", "src")
        if not os.path.isfile(os.path.join(wolfssl_src, "wolfssl", "ssl.h")):
            raise RuntimeError(f"wolfSSL not found at {wolfssl_src}; the DERP relay TLS needs Arduino-wolfSSL")
        ml_env.Append(CPPPATH=[wolfssl_src])

    build_dir = os.path.join(env.subst("$BUILD_DIR"), "tailnet")
    objs = []
    from pathlib import Path
    for name in ML_SRCS:
        source = os.path.join(ml_dir, "src", name)
        if has_psram and name in packet_api["SOURCES"]:
            source = str(packet_api["prepare"](Path(source), Path(build_dir)/"packet-src"/name))
        objs.append(ml_env.Object(os.path.join(build_dir, "ml", name.replace(".c", ".o")),
                                  source))
    for name in WG_SRCS:
        source=Path(wg_dir)/name
        if name=="wireguardif.c":source=packet_api["prepare_wireguard"](source,Path(build_dir)/"packet-src"/name)
        objs.append(ml_env.Object(os.path.join(build_dir, "wg", name.replace(".c", ".o")),str(source)))
    hot_env = ml_env.Clone()
    hot_env.Append(CCFLAGS=["-O2"])  # WireGuard + DISCO crypto, as MicroLink's CMake does
    for name in WG_CRYPTO:
        objs.append(hot_env.Object(os.path.join(build_dir, "wg", name.replace(".c", ".o")),
                                   os.path.join(wg_dir, "crypto", "refc", name)))
    objs.append(hot_env.Object(os.path.join(build_dir, "ml", "nacl_box.o"),
                               os.path.join(ml_dir, "src", "nacl_box.c")))

    microlink_lib = ml_env.StaticLibrary(os.path.join(build_dir, "microlink"), objs)

    # --- 2. The shim, linked directly ----------------------------------------------

    shim_env = ml_env.Clone()
    # Arduino library headers reach only the library builders that the LDF
    # picked; the shim needs WiFi (and Network, which WiFi.h includes).
    fw_dir = env.PioPlatform().get_package_dir("framework-arduinoespressif32")
    shim_env.Append(CPPPATH=[os.path.join(fw_dir, "libraries", lib, "src") for lib in ("WiFi", "Network")])
    shim_objs = [
        shim_env.Object(os.path.join(build_dir, "shim", os.path.splitext(f)[0] + ".o"), os.path.join(shim_dir, f))
        for f in sorted(os.listdir(shim_dir)) if f.endswith((".cpp", ".c"))
    ]
    env.Append(PIOBUILDFILES=shim_objs)
    env.Append(LIBS=[microlink_lib])
    env.Append(LINKFLAGS=["-Wl,--wrap=lwip_getaddrinfo", "-Wl,--wrap=lwip_connect",
                          # TailnetLog.cpp: keep our log lines past the
                          # prebuilt ERROR-only log level
                          "-Wl,--wrap=esp_log",
                          # TailnetTlsMem.c: mbedTLS buffers in PSRAM
                          "-Wl,--wrap=esp_mbedtls_mem_calloc",
                          # TailnetWifiMem.c: the WiFi init switches
                          "-Wl,--wrap=esp_wifi_init",
                          # TailnetStacks.c: MicroLink stops before WiFi goes off
                          "-Wl,--wrap=esp_wifi_stop",
                          # TailnetLwipLock.c: Arduino's hostByName clears the DNS cache
                          # without the lwIP core lock (a panic beside MicroLink's lookups)
                          "-Wl,--wrap=dns_clear_cache",
                          # TailnetLwipLock.c: no new socket before the TCP/IP stack exists
                          # (Wi-Fi never started: the core lock is NULL and lwIP asserts)
                          "-Wl,--wrap=lwip_socket"])
    if has_psram:
        # CPU-owned lwIP pbuf/TCP/WireGuard allocations, not the Wi-Fi DMA allocator.
        env.Append(LINKFLAGS=["-Wl,--wrap=mem_malloc", "-Wl,--wrap=mem_calloc"])
    if SWITCH_VALUES.get("TAILNET_TASK_STACK_WRAP"):
        # TailnetStacks.c: task stack sizes by name, and the timer task's. CrossInk 2.x
        # wraps xTaskCreatePinnedToCore itself; its wrapper calls the shim's hooks (CrossInk
        # patch 0020) instead of a second wrapper.
        env.Append(LINKFLAGS=["-Wl,--wrap=vApplicationGetTimerTaskMemory"])


# Load by absolute path: other PlatformIO scripts may replace sys.path before LDF.
packet_api = runpy.run_path(os.path.join(here,"packet_sources.py"))
if has_psram and not SIMULATOR:
    def _network_rx_psram(node_env,node):
        from pathlib import Path
        source=Path(node.srcnode().get_abspath())
        output=Path(env.subst("$BUILD_DIR"))/"tailnet/packet-src/NetworkClient.cpp"
        generated=packet_api["prepare_network"](source,output)
        compile_env=node_env.Clone()
        compile_env.Append(CPPPATH=[str(source.parent)])
        return compile_env.Object(target=node.get_path()+".booksync.o",source=str(generated))
    env.AddBuildMiddleware(_network_rx_psram,"*Network/src/NetworkClient.cpp")

# BookSync's guarded edit of its fetched SDK, for physical and simulator builds.
import sys
sys.path.insert(0, os.path.join(env.subst("$PROJECT_DIR"),"tailnet"))
import sdk_package
sdk_package.patch(env.subst("$PROJECT_DIR"))
import keyboard_package
keyboard_package.patch(env.subst("$PROJECT_DIR"))
if not has_psram:
    env.Append(CPPDEFINES=[("ARDUINOJSON_POOL_CAPACITY",32)])
if not SIMULATOR:
    env.Append(CPPDEFINES=[("HAVE_MAX_FRAGMENT",1)])

if SIMULATOR:
    import sys

    # Upstream's cold-build fix (its platformio.local.example.ini): the LDF drops the simulator
    # package's include path for lib/Memory and lib/MiniBidi.
    env.Append(CPPPATH=[os.path.join(env.subst("$PROJECT_LIBDEPS_DIR"), pioenv, "simulator", "src")])  # noqa: F821
    # The simulator package as fetched trails the firmware: upstream's own patcher (its CI's step),
    # then BookSync's (heap_caps_get_minimum_free_size, the scripted heap).
    import subprocess

    sys.path.insert(0, sim_dir)
    import sim_package  # noqa: E402

    _project = env.subst("$PROJECT_DIR")  # noqa: F821
    _upstream_patcher = os.path.join(_project, "test", "integration", "ci", "patch_simulator_package.py")
    if os.path.isfile(_upstream_patcher):
        subprocess.check_call([sys.executable, _upstream_patcher, pioenv], cwd=_project)
    _changed = sim_package.patch(os.path.join(env.subst("$PROJECT_LIBDEPS_DIR"), pioenv, "simulator", "src"))  # noqa: F821
    if _changed:
        print(f"Tailnet overlay: simulator package patched: {', '.join(_changed)}")

    if sys.platform.startswith("linux"):
        # What upstream's CI passes in PLATFORMIO_BUILD_FLAGS: the package computes MD5 with
        # OpenSSL on Linux, and GNU ld loads its firmware_link_stubs.o, which repeats definitions
        # lib/Logging and lib/uzlib carry (same bodies).
        env.Append(LIBS=["crypto"], LINKFLAGS=["-Wl,--allow-multiple-definition"])  # noqa: F821

        # AnimatedGIF times its frames with millis() and delay() unless __MACH__ or __LINUX__ is
        # defined, and includes Arduino.h only under ARDUINO: macOS skips the timing, GCC on Linux
        # defines neither and stops there. The simulator's Arduino.h has both.
        _sim_arduino = os.path.join(env.subst("$PROJECT_LIBDEPS_DIR"), pioenv, "simulator", "src", "Arduino.h")  # noqa: F821

        def _animated_gif_with_arduino(node_env, node):
            return node_env.Object(node, CCFLAGS=node_env["CCFLAGS"] + ["-include", _sim_arduino])

        env.AddBuildMiddleware(_animated_gif_with_arduino, "*AnimatedGIF.cpp")  # noqa: F821


def _process_project_deps_with_sim(env):
    """Simulator: tailnet/sim stands in for MicroLink and the shim (Tailnet.h, TailnetNetPhase.h)."""
    _orig_process_project_deps()
    build_dir = os.path.join(env.subst("$BUILD_DIR"), "tailnet-sim")
    env.Append(PIOBUILDFILES=[
        env.Object(os.path.join(build_dir, os.path.splitext(f)[0] + ".o"), os.path.join(sim_dir, f))
        for f in sorted(os.listdir(sim_dir)) if f.endswith(".cpp")
    ])


env.AddMethod(_process_project_deps_with_sim if SIMULATOR else _process_project_deps_with_tailnet,  # noqa: F821
              "ProcessProjectDeps")
env.Append(CPPPATH=[shim_dir])  # noqa: F821  lets optional UI code #include "Tailnet.h"

# --- 3. OTA from this overlay's releases -----------------------------------------

ota_defines = {
    "BOOKSYNC_VERSION": booksync_version,
    "BOOKSYNC_CROSSINK_BASE": re.sub(r"\+bookorbit\.\d+", "", crossink_base),
    "CROSSINK_OTA_RELEASE_URL": f"https://api.github.com/repos/{OVERLAY_REPO}/releases/latest",
    "CROSSINK_OTA_RELEASE_LIST_URL": OTA_FEED,
    "CROSSINK_OTA_TAG_PREFIX": OTA_TAG_PREFIX,
    # Only the default public feed falls back; explicit test/custom feeds stay isolated.
    "CROSSINK_OTA_FALLBACK_URL": (
        f"https://raw.githubusercontent.com/{LEGACY_OVERLAY_REPO}/xteink-feed/xteink/releases.json"
        if OVERLAY_REPO == "Fledgewing/BookSync" and "TAILNET_OTA_FEED" not in os.environ else ""
    ),
}

# Signed updates (patch 0050): the root public key, the lowest trusted release-key serial and the
# enforce switch, from shared/release-signing.json (docs/design/release-signing.md).
with open(os.path.join(os.path.dirname(overlay_root), "shared", "release-signing.json")) as _f:
    _signing = json.load(_f)
_root_key = _signing.get("root_public_key", "")
if _root_key and (len(_root_key) != 64 or any(c not in "0123456789abcdef" for c in _root_key)):
    raise RuntimeError(f"shared/release-signing.json: root_public_key is not 64 lowercase hex digits: {_root_key!r}")
if _signing.get("enforce") and not _root_key:
    raise RuntimeError("shared/release-signing.json: enforce is on but root_public_key is empty")
ota_defines["ORBIFY_RELEASE_ROOT_KEY"] = _root_key
env.Append(CPPDEFINES=[  # noqa: F821
    ("ORBIFY_RELEASE_MIN_SERIAL", int(_signing.get("min_release_key_serial", 1))),
    ("ORBIFY_RELEASE_SIG_ENFORCE", 1 if _signing.get("enforce") else 0),
])
print(f"Signed updates: root key {'set' if _root_key else 'not set'}, "
      f"{'enforced' if _signing.get('enforce') else 'not enforced (unsigned updates are logged and installed)'}")

flags = env.get("BUILD_FLAGS", [])  # noqa: F821
flags = [f for f in flags if not any(f.startswith(f"-D{k}=") for k in ota_defines)]
flags += [f'-D{k}=\\"{v}\\"' for k, v in ota_defines.items()]
env.Replace(BUILD_FLAGS=flags)  # noqa: F821

if SIMULATOR:
    print(f"Tailnet overlay: simulator {pioenv} (column {SWITCH_COLUMN}), no Tailscale; OTA from {OTA_FEED}")
else:
    print(f"Tailnet overlay: MicroLink + shim for {pioenv} (PSRAM: {has_psram}); OTA from {OTA_FEED} ({OTA_TAG_PREFIX}*)")
