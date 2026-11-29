#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""BookSync-only boot-readiness shim for the pinned emulator action.

A cross-runner quick-boot restore can expose sys.boot_completed before Binder
services restart. The pinned action sends an input key immediately after that
property. Extend its existing wait, before any input/settings mutation. If a
restored framework stays dead, reboot this verified emulator once before tests.
"""
import argparse
from pathlib import Path

NEEDLE="if (result.trim() === '1') {"
REPLACEMENT="if (result.trim() === '1' && (yield bookSyncServicesReady(port))) {"
HELPER=r'''
// BookSync test-side shim: a boot property restored from RAM is not service readiness.
const bookSyncBootState = new Map();
function bookSyncRecoverBoot(port) {
    return __awaiter(this, void 0, void 0, function* () {
        const state = bookSyncBootState.get(port) || {since: Date.now(), rebooted: false};
        bookSyncBootState.set(port, state);
        if (!state.rebooted && Date.now() - state.since >= 30000) {
            state.rebooted = true;
            console.log('BookSync: restored Android framework unavailable for 30s; rebooting verified emulator once before app installation.');
            yield exec.exec(`adb -s emulator-${port} reboot`, [], {silent: true});
        }
    });
}
function bookSyncServicesReady(port) {
    return __awaiter(this, void 0, void 0, function* () {
        const probes = [
            ['shell getprop ro.kernel.qemu', value => value === '1'],
            ['shell service check input', value => value.endsWith(': found')],
            ['shell cmd package path android', value => value.startsWith('package:')],
            ['shell settings get global boot_count', value => value === 'null' || /^[0-9]+$/.test(value)],
        ];
        for (const [command, accepts] of probes) {
            let output = '';
            try {
                yield exec.exec(`adb -s emulator-${port} ${command}`, [], {
                    silent: true,
                    listeners: { stdout: data => { output += data.toString(); } },
                });
            } catch (_) {
                console.log(`Waiting for Android readiness: ${command}`);
                if (command !== probes[0][0]) yield bookSyncRecoverBoot(port);
                return false;
            }
            if (!accepts(output.trim())) {
                console.log(`Waiting for Android readiness (${command}): ${output.trim() || 'empty reply'}`);
                if (command !== probes[0][0]) yield bookSyncRecoverBoot(port);
                return false;
            }
        }
        return true;
    });
}
'''


def patch(root):
    file=root/'lib/emulator-manager.js'
    source=file.read_text()
    if source.count(NEEDLE)!=1 or 'bookSyncServicesReady' in source:
        raise ValueError('pinned emulator wait changed; review the boot-readiness shim')
    file.write_text(source.replace(NEEDLE,REPLACEMENT)+HELPER)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('checkout',type=Path)
    patch(p.parse_args().checkout)
