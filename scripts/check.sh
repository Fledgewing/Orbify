#!/bin/sh
# Dependencies and pinned sources must already exist; no installation at runtime.
set -eu
cd "$(dirname "$0")/.."
exec </dev/null
export PYTHONDONTWRITEBYTECODE=1
# Match the dependencies prepared by Dockerfile.check, in diagnostic priority order.
missing=''
for checkout in bookorbit crossink-v2.0 koreader koreader-base ArduinoJson; do
  if [ ! -d "upstream/$checkout/.git" ] && [ ! -f "upstream/$checkout/.git" ]; then
    missing="upstream/$checkout checkout"
    break
  fi
done
if [ -z "$missing" ] && [ ! -f xteink/third_party/microlink/.git ]; then
  # prepare-check.sh uses a standalone checkout; git submodules use a gitfile.
  [ -d xteink/third_party/microlink/.git ] || missing='xteink/third_party/microlink checkout'
fi
if [ -z "$missing" ] && [ ! -d upstream/crossink-v2.0/freeink-sdk/.git ] &&
    [ ! -f upstream/crossink-v2.0/freeink-sdk/.git ]; then
  missing='upstream/crossink-v2.0/freeink-sdk checkout'
fi
if [ -z "$missing" ] && [ ! -f upstream/crossink-v2.0/.pio/libdeps/x4-pro-simulator/simulator/src/orbify_sim_alloc.h ]; then
  missing='patched simulator headers'
fi
if [ -z "$missing" ] && [ ! -d tools/attest-check/node_modules ]; then
  missing='tools/attest-check/node_modules'
fi
for tool in shellcheck actionlint; do
  if [ -z "$missing" ] && ! command -v "$tool" >/dev/null 2>&1; then
    missing="$tool"
  fi
done
if [ -n "$missing" ]; then
  echo "missing $missing; use: docker compose -f compose.test.yml run --build --rm gate" >&2
  exit 1
fi
case "${1:-}" in
  --test)
    shift
    [ "$#" -gt 0 ] || { echo 'usage: scripts/check.sh --test <paths>' >&2; exit 2; }
    exec python3 scripts/run-checks.py "$@"
    ;;
  --lint)
    exec python3 scripts/run-checks.py --lint
    ;;
  '') exec python3 scripts/run-checks.py ;;
  *) echo "unknown option: $1" >&2; exit 2 ;;
esac
