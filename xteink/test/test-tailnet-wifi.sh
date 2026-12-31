#!/usr/bin/env bash
# Run the actual radio owner and patched join with a slow scripted tailnet.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
up="${1:?usage: test-tailnet-wifi.sh <overlaid CrossInk checkout> [Wifi.cpp]}"
repo="$(cd "$here/../.." && pwd)"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
# Copy byte-for-byte so SDK substitutes take precedence over sibling firmware headers.
cp "${2:-$repo/xteink/orbify/Wifi.cpp}" "$out/Wifi.cpp"
cp "$repo/xteink/orbify/Wifi.h" "$out/Wifi.h"
c++ -std=c++17 -pthread -Wall -Wextra -Werror -I"$here/tailnet_wifi_stubs" \
  -I"$here/saved_wifi_stubs" -I"$repo/xteink/orbify" -I"$repo/xteink/tailnet/shim" -I"$up/src" \
  "$out/Wifi.cpp" "$up/src/network/SavedWifiConnect.cpp" "$here/tailnet_wifi_test.cpp" -o "$out/tailnet-wifi"
for outcome in connected failed timeout cancel back; do "$out/tailnet-wifi" "$outcome"; done
