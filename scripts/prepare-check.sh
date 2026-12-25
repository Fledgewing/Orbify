#!/usr/bin/env bash
# Image build only: all downloads happen here, never in check.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
tools/upstreams sync bookorbit crossink-v2.0 koreader
fetch() {
  local directory="$1" url="$2" revision="$3"
  git init -q "$directory"
  git -C "$directory" fetch -q --depth 1 "$url" "$revision"
  git -C "$directory" -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
}
# The source snapshot restores this gitlink from scripts/check-microlink.rev.
microlink=$(git ls-files --stage xteink/third_party/microlink | awk '{print $2}')
[[ "$microlink" =~ ^[0-9a-f]{40}$ ]]
microlink_url=$(git config --file .gitmodules --get submodule.xteink/third_party/microlink.url)
fetch xteink/third_party/microlink "$microlink_url" "$microlink"
up=upstream/crossink-v2.0
git -C "$up" submodule update --init --depth 1 freeink-sdk
xteink/scripts/apply.sh "$up"
# Host-only header library; version recorded in xteink/THIRD_PARTY_LICENSES.md.
fetch upstream/ArduinoJson https://github.com/bblanchon/ArduinoJson v7.4.2
base=$(git -C upstream/koreader ls-tree HEAD base | awk '{print $3}')
fetch upstream/koreader-base https://github.com/koreader/koreader-base "$base"
# Fetch simulator headers only, then run the same patchers as tailnet_build.py.
# No PlatformIO, firmware toolchain or simulator executable is needed for this host test.
sim="$up/.pio/libdeps/x4-pro-simulator/simulator"
revision=$(sed -n 's@.*simulator=https://github.com/uxjulia/crossink-simulator#\([0-9a-f]*\).*@\1@p' "$up/platformio.ini" | head -1)
[[ "$revision" =~ ^[0-9a-f]{40}$ ]]
fetch "$sim" https://github.com/uxjulia/crossink-simulator "$revision"
patcher=test/integration/ci/patch_simulator_package.py
if [ -f "$up/$patcher" ]; then
  (cd "$up" && python3 "$patcher" x4-pro-simulator)
fi
python3 - "$sim/src" <<'PY'
import importlib.util
import sys
from pathlib import Path
spec = importlib.util.spec_from_file_location('sim_package', 'xteink/tailnet/sim/sim_package.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.patch(sys.argv[1])
assert (Path(sys.argv[1]) / 'orbify_sim_alloc.h').is_file()
PY
