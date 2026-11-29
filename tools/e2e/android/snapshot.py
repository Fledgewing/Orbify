#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Wait for the named AVD to exit before archiving its quick-boot snapshot.

The emulator action returns as soon as adb accepts `emu kill`, while QEMU is
still saving RAM and disk state. Never archive that partially written snapshot.
This helper reads host process arguments only; it never stops a process or uses ADB.
"""
import argparse
from pathlib import Path
import time


def is_avd(args, name):
    return (bool(args) and (Path(args[0]).name.startswith('qemu-system-') or Path(args[0]).name=='emulator')
            and any(args[i:i+2]==['-avd',name] for i in range(len(args)-1)))


def running(name):
    for proc in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            args=proc.read_bytes().decode(errors='replace').strip('\0').split('\0')
        except (FileNotFoundError,PermissionError,ProcessLookupError):
            continue
        if is_avd(args,name):
            return True
    return False


def wait_stopped(name,timeout=60):
    deadline=time.monotonic()+timeout
    while running(name):
        if time.monotonic()>=deadline:
            raise TimeoutError('named AVD did not finish saving its snapshot')
        time.sleep(.2)
    print('Clean AVD snapshot is closed and ready to cache.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--avd',required=True)
    wait_stopped(p.parse_args().avd)
