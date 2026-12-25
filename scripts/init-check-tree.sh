#!/usr/bin/env bash
# Image build only: give a source archive an index and HEAD, never imported history.
set -euo pipefail
cd "$(dirname "$0")/.."
[ ! -e .git ] || { echo 'expected a source-only context without .git' >&2; exit 1; }
microlink=$(cat scripts/check-microlink.rev)
[[ "$microlink" =~ ^[0-9a-f]{40}$ ]]
[ ! -e xteink/third_party/microlink/components ] || {
  echo 'expected MicroLink to be absent from the source context' >&2; exit 1;
}
git init -q --object-format=sha1
# Force-add the copied source, including any tracked files matched by .gitignore.
# Run before dependency installation so downloaded sources never enter this index.
git add --force --all
# git archive omits gitlinks. Restore the reviewed pin for source identity checks.
git update-index --add --cacheinfo "160000,$microlink,xteink/third_party/microlink"
git -c user.name='BookSync gate' -c user.email=gate@users.noreply.github.com \
  -c commit.gpgsign=false -c core.hooksPath=/dev/null \
  commit -qm 'Source snapshot for offline checks'
