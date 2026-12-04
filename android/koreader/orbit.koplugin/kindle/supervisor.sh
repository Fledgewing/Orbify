#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# One plugin-owned supervisor. stdin is its lifetime pipe, never configuration.
# The private runtime may supply the complete daemon/Tailscale supervisor. Its
# stdin/TERM lifetime contract is identical. No user data is passed in argv/logs.
set -u
umask 077
[ "$#" -eq 0 ] || exit 2
state=${BOOKSYNC_PRIVATE_DIR:-/var/local/booksync}
case "$state" in /*) ;; *) exit 3 ;; esac
case "$state" in /mnt/us|/mnt/us/*) exit 3 ;; esac
[ -d "$state" ] && [ ! -L "$state" ] || exit 3
if [ -x "$state/runtime/booksync-supervisor" ]; then
    exec "$state/runtime/booksync-supervisor"
fi
[ -x "$state/runtime/booksyncd" ] && [ -r "$state/daemon.conf" ] || exit 3
exec 3<&0
exec 0</dev/null
child=
watcher=
cleanup() {
    trap '' TERM INT HUP
    if [ -n "$watcher" ]; then
        kill -TERM "$watcher" 2>/dev/null || :
        wait "$watcher" 2>/dev/null || :
        watcher=
    fi
    if [ -n "$child" ]; then
        kill -TERM "$child" 2>/dev/null || :
        wait "$child" 2>/dev/null || :
        child=
    fi
}
trap 'cleanup; exit 0' TERM INT HUP
"$state/runtime/booksyncd" 3<&- <"$state/daemon.conf" >/dev/null 2>&1 &
child=$!
parent=$$
(
    # EOF includes a killed reader. Never poll process names or read credentials.
    while IFS= read -r unused <&3; do :; done
    kill -TERM "$parent" 2>/dev/null || :
) &
watcher=$!
exec 3<&-
result=0
wait "$child" || result=$?
child=
cleanup
exit "$result"
