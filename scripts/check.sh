#!/bin/sh
# Dependencies and pinned sources must already exist; no installation at runtime.
set -eu
cd "$(dirname "$0")/.."
exec </dev/null
export PYTHONDONTWRITEBYTECODE=1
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
