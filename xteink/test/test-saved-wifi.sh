#!/usr/bin/env bash
# The real overlaid SavedWifiConnect.cpp, without a device or SDK runtime.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
up="${1:?usage: test-saved-wifi.sh <overlaid CrossInk checkout>}"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
c++ -std=c++17 -Wall -Wextra -Werror -I"$here/saved_wifi_stubs" -I"$up/src" \
  "$up/src/network/SavedWifiConnect.cpp" "$here/saved_wifi_connect_test.cpp" -o "$out/saved-wifi"
"$out/saved-wifi"
