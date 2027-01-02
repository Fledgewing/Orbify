#!/usr/bin/env bash
# Host tests for the overlay's pure firmware logic, against a CrossInk-Bookorbit checkout the
# overlay was applied to (scripts/apply.sh). Uses the system C++ compiler; no device, no PlatformIO.
#   xteink/test/run-host-tests.sh /path/to/CrossInk-Bookorbit
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
up="$(cd "${1:?usage: run-host-tests.sh /path/to/CrossInk-Bookorbit}" && pwd)"
# ORBIFY_TEST_OUT keeps the binaries and the End-of-Book PNGs (CI uploads them); else a temp dir.
if [ -n "${ORBIFY_TEST_OUT:-}" ]; then
  out="$ORBIFY_TEST_OUT"
  mkdir -p "$out"
else
  out="$(mktemp -d)"
  trap 'rm -rf "$out"' EXIT
fi

PYTHONPATH="$repo/xteink/tailnet" python3 -c 'import keyboard_package, sys; keyboard_package.patch(sys.argv[1])' "$up"
python3 "$here/keyboard_latency_test.py" "$up" --case timing
python3 "$here/keyboard_latency_test.py" "$up" --case paint
python3 "$here/keyboard_device_test.py" "$up"
python3 "$here/device_1108_test.py" "$up"
python3 "$here/clock_boot_test.py" "$up"
python3 "$here/reader_refresh_storage_test.py" "$up"
"${CXX:-c++}" -std=c++17 -Wall -Wextra -I"$repo/xteink/orbify/core" "$here/success_notice_test.cpp" -o "$out/success_notice_test"
"$out/success_notice_test"

# Compile the real credential decoder; use synthetic hardware/base64 shims only.
"${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 \
  -I"$here/credentials/stubs" -I"$up/lib/Serialization" \
  "$here/credentials/CredentialDecodeTest.cpp" "$up/lib/Serialization/ObfuscationUtils.cpp" \
  -o "$out/credential_decode_test"
"$out/credential_decode_test"

python3 "$repo/tools/test/test-product-names.py"
python3 "$repo/tools/test/test-refresh-shape.py"
python3 "$here/tailnet_unreachable_test.py"
python3 "$here/refresh_admission_test.py" "$up"
python3 "$here/refresh_serial_test.py" "$up"
python3 "$here/refresh_intent_test.py" "$up"
python3 "$here/offline_search_flow_test.py" "$up"
python3 "$here/download_progress_test.py" "$up"
"${CXX:-c++}" -std=c++17 -Wall -Wextra -I"$repo/xteink/orbify/core" "$here/chunked_download_writer_test.cpp" -o "$out/chunked_download_writer_test"
"$out/chunked_download_writer_test"
python3 "$here/transfer_reserve_test.py"
python3 "$here/storage_inventory_test.py"
python3 "$here/storage_preflight_test.py"
python3 "$here/storage_reserve_test.py"
python3 "$here/storage_failure_test.py"
python3 "$here/storage_allocation_budget_test.py"
python3 "$here/tls_memory_test.py"
python3 "$here/default_memory_test.py"
python3 "$here/wifi_driver_budget_test.py"
python3 "$here/s3_heap_replay_test.py"
python3 "$here/source_progress_replay_test.py"
python3 "$here/http_retained_client_test.py" "$up"
python3 "$here/wireguard_recovery_test.py"
python3 "$repo/xteink/tailnet/sdk_package.py" "$up"
python3 "$here/refresh_read_budget_test.py" "$up"
python3 "$here/fat_free_count_test.py" "$up"
python3 "$here/http_framing_test.py" "$up"
python3 "$here/test-private-logs.py" "$up"
python3 "$here/credentials/wifi_1010_test.py" "$up"
python3 "$here/credentials/wifi_store_test.py" "$up"

# Exercise the generated simulator clock and its guarded/idempotent package edit.
python3 - "$repo/xteink/tailnet/sim/sim_package.py" "$out" <<'PY'
import importlib.util
import sys
from pathlib import Path
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("sim_package", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
out = Path(sys.argv[2])
gpio = out / "HalGPIO.cpp"
gpio.write_text('#include "SimulatorInput.h"\nvoid processSyntheticEvents() {\n  const unsigned long now = millis();\n}\n')
assert module.patch_input(out)
assert not module.patch_input(out), "input patch must be idempotent"
assert gpio.read_text().count("orbify_sim_input::now(millis())") == 1
storage = out / "HalStorage.cpp"
storage.write_text('  return ::mkdir(full.c_str(), 0777) == 0 || errno == EEXIST;\n'
                   'bool HalStorage::ensureDirectoryExists(const char *path) { return mkdir(path); }\n'
                   '  file = open(path, O_RDWR | O_CREAT | O_TRUNC);\n')
assert module.patch_storage(out)
assert not module.patch_storage(out), "storage patch must be idempotent"
assert storage.read_text().count("ORBIFY_SIM_SDFAT_MKDIR") == 1
display = out / "HalDisplay.cpp"
display.write_text('void HalDisplay::presentIfNeeded() {}\n' 'bool saveRendererBmp(const char*) {}\n')
assert module.patch_loading_capture(out)
assert not module.patch_loading_capture(out), "capture shim must be idempotent"
display.write_text("// changed upstream display anchor\n")
try:
    module.patch_loading_capture(out)
except RuntimeError:
    pass
else:
    raise AssertionError("a changed display anchor must stop the build")
lifecycle=out / "SimulatorLifecycle.cpp"
lifecycle.write_text("  promoteAfterWakeValue(kInputScriptEnv, kInputScriptAfterRebootEnv);\n")
assert module.patch_lifecycle(out)
assert not module.patch_lifecycle(out)
assert lifecycle.read_text().count("BookSync staged reboots")==1
lifecycle.write_text("// changed upstream lifecycle anchor\n")
try:module.patch_lifecycle(out)
except RuntimeError:pass
else:raise AssertionError("a changed reboot anchor must stop the build")
storage.write_text("// changed upstream storage anchor\n")
try:
    module.patch_storage(out)
except RuntimeError:
    pass
else:
    raise AssertionError("a changed storage anchor must stop the build")
gpio.write_text("// changed upstream anchor\n")
try:
    module.patch_input(out)
except RuntimeError:
    pass
else:
    raise AssertionError("a changed simulator anchor must stop the build")
PY
"${CXX:-c++}" -std=c++17 -Wall -Wextra -I"$out" "$here/sim_input_clock_test.cpp" -o "$out/sim_input_clock_test"
"$out/sim_input_clock_test"

# Compile against the actual generated capability allocator, not a mock of its predicates.
for sim_headers in "$up"/.pio/libdeps/*/simulator/src; do
  if [ -f "$sim_headers/orbify_sim_alloc.h" ]; then break; fi
done
if [ -f "$sim_headers/orbify_sim_alloc.h" ]; then
  "${CXX:-c++}" -std=c++17 -pthread -I"$sim_headers" "$here/sim_heap_budget_test.cpp" "$repo/xteink/tailnet/sim/Allocation.cpp" -o "$out/sim_heap_budget_test"
  CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD=4096 ORBIFY_SIM_PROFILE_BUDGET=x4-pro CROSSINK_SIMULATOR_PSRAM_TOTAL=8388608 CROSSINK_SIMULATOR_PSRAM_FREE=7663980 CROSSINK_SIMULATOR_PSRAM_LARGEST=7602164 "$out/sim_heap_budget_test"
  CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD=4096 ORBIFY_SIM_PROFILE_BUDGET=x3 CROSSINK_SIMULATOR_PSRAM_TOTAL=0 "$out/sim_heap_budget_test"
  CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD=4096 ORBIFY_SIM_CONNECTED_LOAD=1 ORBIFY_SIM_PROFILE_BUDGET=x4-pro CROSSINK_SIMULATOR_PSRAM_TOTAL=8388608 "$out/sim_heap_budget_test"
  python3 "$here/test-packet-memory.py" "$up"
fi

python3 - "$repo/xteink/tailnet/sdk_package.py" "$up" "$out" <<'PYSDK'
import importlib.util,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location("sdk_package",sys.argv[1]);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
root=Path(sys.argv[3])/"sdk-patch-test"
relative="freeink-sdk/libs/network/SecureNet/include/SecureHttpClient.h"
# Read the pinned pristine header, not an already edited working copy.
import subprocess
header=subprocess.check_output(["git","show","HEAD:libs/network/SecureNet/include/SecureHttpClient.h"],cwd=Path(sys.argv[2])/"freeink-sdk",text=True)
p=root/relative;p.parent.mkdir(parents=True);p.write_text(header)
client=root/"freeink-sdk/libs/network/SecureNet/src/SecureClient.cpp"
client.parent.mkdir(parents=True,exist_ok=True)
client.write_text(subprocess.check_output(["git","show","HEAD:libs/network/SecureNet/src/SecureClient.cpp"],cwd=Path(sys.argv[2])/"freeink-sdk",text=True))
module.patch(root);first=p.read_text();module.patch(root);assert first==p.read_text()
assert first.count("__attribute__((noinline))")==2
assert "c.read(buf, capacity)" in first
assert "wolfSSL_UseMaxFragment(ssl,WOLFSSL_MFL_2_11)" in client.read_text()
assert "BookSync bulk drains browser-only CSP" in first
p.write_text("// upstream changed")
try:module.patch(root)
except RuntimeError:pass
else:raise AssertionError("SDK drift must fail closed")
PYSDK

# The streaming JSON parser moved into the FreeInk SDK in CrossInk 2.x.
"$here/upstream_line_test.sh"

json_inc="$up/lib/JsonParser"
json_src="$up/lib/JsonParser/StreamingJsonParser.cpp"
if [ ! -f "$json_src" ]; then
  json_inc="$up/freeink-sdk/libs/network/JsonSax/include"
  json_src="$up/freeink-sdk/libs/network/JsonSax/src/StreamingJsonParser.cpp"
fi

"${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 \
  -I"$up/lib/JsonParser" -I"$json_inc" -I"$up/src/network" -I"$up/src" \
  "$here/ota_release_pick_test.cpp" \
  "$up/lib/JsonParser/ReleaseJsonParser.cpp" "$json_src" \
  "$up/src/network/FirmwareVersion.cpp" "$up/src/network/OtaReleasePick.cpp" \
  -o "$out/ota_release_pick_test"
"$out/ota_release_pick_test" "$repo/shared/fixtures/github/booksync-releases.json" "$repo/shared/fixtures/github/xteink-feed.json"

# The actual SD-marker implementation, with storage and version replaced for a reboot test.
"${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 -I"$here/ota_return_stubs" -I"$repo/xteink/orbify" -I"$here" \
  "$here/ota_return_test.cpp" "$repo/xteink/orbify/OtaReturn.cpp" -o "$out/ota_return_test"
"$out/ota_return_test"

# Actual durable resumable-work breaker, including interrupted marker writes.
"${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 -I"$here/resumed_work_stubs" -I"$repo/xteink/orbify" \
  "$here/resumed_work_test.cpp" -o "$out/resumed_work_test"
"$out/resumed_work_test"

# BookSync's own logic (xteink/orbify/core): pure C++, tested with ArduinoJson, the JSON library the
# firmware links: the build fetches it, so CI runs these after the build.
ajson="${ARDUINOJSON_DIR:-}"
if [ -z "$ajson" ]; then
  for d in "$up"/.pio/libdeps/*/ArduinoJson/src; do [ -f "$d/ArduinoJson.h" ] && ajson="$d" && break; done
fi
[ -n "$ajson" ] || { echo "ArduinoJson not found: run 'pio pkg install -e <env>' in $up, or set ARDUINOJSON_DIR" >&2; exit 1; }
python3 "$here/small_offline_search_test.py" "$ajson"
# The actual patched cover allocator: dirty heap bytes must become zeroed PNG
# rows, and the X4's small image buffers must preserve the internal PHY reserve.
"${CXX:-c++}" -std=c++20 -DARDUINO_ARCH_ESP32=1 -I"$up/test/memory_policy/stubs" -I"$up/lib/Memory" \
  "$here/image_memory_test.cpp" -o "$out/image_memory_test"
"$out/image_memory_test"
"${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 \
  -I"$here/credentials/stubs" -I"$ajson" -I"$up/include" \
  -I"$up/lib/Serialization" -I"$up/lib/BookOrbitSync" \
  "$here/credentials/CredentialStoreTest.cpp" "$up/lib/BookOrbitSync/BookOrbitCredentialStore.cpp" \
  "$up/lib/Serialization/ObfuscationUtils.cpp" -o "$out/credential_store_test"
"$out/credential_store_test"
python3 "$here/e2e/test_catalog_state.py" "$up"

core="$repo/xteink/orbify/core"
orbify_test() { # name [sources...]: the test reads its tables from shared/fixtures/bookorbit
  local name="$1"
  shift
  "${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 -I"$ajson" -I"$core" -I"$here" \
    "$here/${name}_test.cpp" "$@" -o "$out/${name}_test"
  "$out/${name}_test" "$repo/shared/fixtures/bookorbit"
}
# Signed updates (docs/design/release-signing.md): the verifier against known answers and the
# release-signing fixtures the companion checks too, then the OTA scenario through the updater's
# own parser (overlay patch 0050).
signing="$repo/shared/fixtures/release-signing"
"${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 -I"$ajson" -I"$core" -I"$here" \
  "$here/update_signature_test.cpp" "$core/Ed25519Verify.cpp" "$core/UpdateSignature.cpp" -o "$out/update_signature_test"
"$out/update_signature_test" "$signing"
"${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 -I"$ajson" -I"$core" -I"$here" -I"$up/lib/JsonParser" -I"$json_inc" \
  "$here/ota_signature_test.cpp" "$up/lib/JsonParser/ReleaseJsonParser.cpp" "$json_src" \
  "$core/Ed25519Verify.cpp" "$core/UpdateSignature.cpp" -o "$out/ota_signature_test"
"$out/ota_signature_test" "$signing"
# shared/fixtures/REGISTRY.json: these tests read every rule table that names "cpp" (registry_test.cpp).
orbify_test registry
orbify_test buffered_reader
orbify_test read_handles
orbify_test known_directories
orbify_test cache_reply
"${CXX:-c++}" -std=c++17 -O1 -I"$ajson" -I"$core" "$here/json_input_test.cpp" -o "$out/json_input_test"
"$out/json_input_test"
"${CXX:-c++}" -std=c++17 -O2 -I"$core" "$here/reply_record_test.cpp" -o "$out/reply_record_test"
"${CXX:-c++}" -std=c++17 -O2 -I"$core" "$here/small_catalog_index_test.cpp" -o "$out/small_catalog_index_test"
"$out/small_catalog_index_test"
"$out/reply_record_test"
"${CXX:-c++}" -std=c++17 -O2 -I"$core" "$here/small_catalog_plan_test.cpp" "$core/Mirror.cpp" -o "$out/small_catalog_plan_test"
"${CXX:-c++}" -std=c++17 -O2 -I"$core" "$here/edge_buckets_test.cpp" -o "$out/edge_buckets_test"
"$out/edge_buckets_test"
"$out/small_catalog_plan_test"
"${CXX:-c++}" -std=c++17 -O2 -I"$core" "$here/reference_log_test.cpp" -o "$out/reference_log_test"
"${CXX:-c++}" -std=c++17 -O2 -I"$core" "$here/usage_ledger_test.cpp" -o "$out/usage_ledger_test"
"${CXX:-c++}" -std=c++17 -O2 -I"$core" "$here/replace_file_test.cpp" -o "$out/replace_file_test"
"${CXX:-c++}" -std=c++17 -O2 -I"$core" "$here/revision_snapshot_test.cpp" -o "$out/revision_snapshot_test"
"$out/revision_snapshot_test"
"$out/replace_file_test"
"$out/usage_ledger_test"
"$out/reference_log_test"
"${CXX:-c++}" -std=c++17 -O1 -DARDUINOJSON_POOL_CAPACITY=32 -I"$ajson" -I"$core" -I"$here" \
  "$here/stream_window_test.cpp" "$core/CatalogWindow.cpp" "$core/CatalogCache.cpp" -o "$out/stream_window_test"
"$out/stream_window_test"
"${CXX:-c++}" -std=c++17 -O1 -I"$here/refresh_journal_stubs" -I"$repo/xteink/orbify" \
  "$here/refresh_journal_test.cpp" -o "$out/refresh_journal_test"
"$out/refresh_journal_test"
"${CXX:-c++}" -std=c++17 -O1 -DCROSSINK_TAILNET_TLS_PSRAM=1 -I"$here/refresh_journal_stubs" -I"$repo/xteink/orbify" \
  "$here/refresh_journal_test.cpp" -o "$out/refresh_journal_s3_test"
"$out/refresh_journal_s3_test"
"${CXX:-c++}" -std=c++17 -O2 -DBOOKSYNC_REFRESH_PROFILE -I"$here/refresh_profile_stubs" -I"$repo/xteink/orbify" "$here/refresh_profile_test.cpp" -o "$out/refresh_profile_test"
"$out/refresh_profile_test"
python3 "$here/catalog_transport_guard.py" "$up"
python3 "$here/bulk_projection_contract.py" "$up"
orbify_test directory_set
orbify_test spill_reply
orbify_test bulk_projection
orbify_test page_journal "$core/PageJournal.cpp"
orbify_test journal_quarantine "$core/PageJournal.cpp"
orbify_test index_memory "$core/PageJournal.cpp"
# 10,020 books; strict SD latency and external arena envelope.
"${CXX:-c++}" -std=c++17 -O2 -DBOOKSYNC_PAGE_JOURNAL -I"$ajson" -I"$core" "$here/catalog_10k_benchmark.cpp" "$core/BulkCatalog.cpp" "$core/PageJournal.cpp" "$core/CatalogCache.cpp" -o "$out/catalog_10k_benchmark"
"$out/catalog_10k_benchmark"
"$out/catalog_10k_benchmark" source-crash
"$out/catalog_10k_benchmark" 10020 derivation
"$out/catalog_10k_benchmark" 10020 member-batches
"$out/catalog_10k_benchmark" 10020 resume
"$out/catalog_10k_benchmark" 10020 quarantine
"$out/catalog_10k_benchmark" 10020 memory 5
"$out/catalog_10k_benchmark" 10020 distinct
"$out/catalog_10k_benchmark" 10020 second
orbify_test buffered_sink
"${CXX:-c++}" -std=c++17 -O2 -I"$core" -I"$up/lib/miniz/src" \
  "$here/gzip_test.cpp" "$up/lib/miniz/src/miniz_impl.c" -o "$out/gzip_test"
python3 "$here/gzip_test.py" "$out/gzip_test"
orbify_test tunnel_window
orbify_test refresh_presentation
orbify_test status_format
orbify_test finish "$core/FinishQueue.cpp"
orbify_test end_of_book "$core/SeriesCard.cpp" "$core/EndPagePlan.cpp" "$core/FinishQueue.cpp" "$core/NextCover.cpp" \
  "$core/CatalogCache.cpp" "$core/LocalFirst.cpp"
orbify_test localfirst "$core/LocalFirst.cpp"
orbify_test reading_quiet "$core/ReadingQuiet.cpp"
# OrbiSmart sync (docs/design/position-sync.md §3): the shared table, as Android runs it.
orbify_test orbismart "$core/OrbiSmart.cpp"
orbify_test cache "$core/CatalogCache.cpp" "$core/LocalFirst.cpp"
orbify_test copy_check "$core/CopyCheck.cpp"
orbify_test copy_queue "$core/CopyQueue.cpp" "$core/CopyCheck.cpp"
orbify_test mirror "$core/Mirror.cpp"
orbify_test offline_search "$core/BulkCatalog.cpp" "$core/CatalogCache.cpp"
orbify_test sleep_sync_deadline
bash "$here/test-saved-wifi.sh" "$up"
bash "$here/test-tailnet-wifi.sh" "$up"
orbify_test wifi_holds
orbify_test refresh_plan "$core/Mirror.cpp"
orbify_test bulk_refresh "$core/BulkCatalog.cpp" "$core/CatalogCache.cpp"
orbify_test cached_window "$core/CatalogWindow.cpp" "$core/CatalogCache.cpp"
orbify_test wifi_policy
# Battery stats (orbify/core/BatteryStatsCore): CrossInk-style GoogleTest cases through GtestShim.h.
orbify_test battery_stats "$core/BatteryStatsCore.cpp"
orbify_test boot_trail
# The BookOrbit server's TLS trust (orbify/core/ServerTrust): which requests are verified, and the pin.
orbify_test server_trust "$core/ServerTrust.cpp"
# The sleep screen (ROADMAP 11): the rotation and the batch read shared/fixtures/sleep/cases.json, as Android does.
orbify_test sleep_pick "$core/SleepPick.cpp" "$core/SleepLayout.cpp"
# The End-of-Book page (orbify/core/EndPageLayout): touch rules on the X4 Pro and X4 layouts, and
# PNGs drawn with CrossInk's own font sources for review against the mockups (in $out). Needs
# FreeType and libpng; CI sets ORBIFY_REQUIRE_RENDER=1 so a missing library fails there.
if pkg-config --exists freetype2 libpng 2>/dev/null; then
  "${CXX:-c++}" -std=c++17 -Wall -Wextra -O1 -I"$core" $(pkg-config --cflags freetype2 libpng) \
    "$here/eob_render.cpp" "$core/EndPageLayout.cpp" $(pkg-config --libs freetype2 libpng) -o "$out/eob_render"
  "$out/eob_render" "$up" "$out"
elif [ "${ORBIFY_REQUIRE_RENDER:-0}" = 1 ]; then
  echo "eob-render: FreeType and libpng are required (pkg-config freetype2 libpng)" >&2
  exit 1
else
  echo "eob-render: skipped (no FreeType/libpng)"
fi
# The lwIP core-lock wrapper (tailnet/shim/TailnetLwipLock.c) against stand-in lwIP headers.
"${CC:-cc}" -std=c11 -Wall -Wextra -I"$here/stubs" "$here/lwip_lock_test.c" "$repo/xteink/tailnet/shim/TailnetLwipLock.c" \
  -o "$out/lwip_lock_test"
"$out/lwip_lock_test"
