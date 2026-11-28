#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Native badge presentation with synthetic statuses; requires the emulator test driver."""
import argparse
from pathlib import Path
import time
from run import Emulator, ROOT


def capture(device, out):
    out.mkdir(parents=True, exist_ok=True)
    staged = "/sdcard/koreader/refresh-review-badge.lua"
    device.push(ROOT / "android/koreader/orbit.koplugin/ko/badge.lua", staged)
    def command(code):
        return device.command(code, timeout=60)
    try:
        command('if Badge then Badge.close() end;local env=getmetatable(getfenv(1)).__index;'
                'setfenv(assert(loadfile("' + staged + '")),env)();return true')
        command('if HomeHost then HomeHost.show() end;return true')
        device.wait_projection(timeout=60)
        command('Badge.start(false,{pct=87,phase="Local indexing/publication",phase_done=5000,'
                'phase_total=10020,phase_eta_s=122});Badge.expand();return true')
        time.sleep(2)
        device.shot(out / "indexing.png")
        command('Badge.drawn_at=0;Badge.update({pct=94,phase="Secondary series",phase_done=160,'
                'phase_total=320,phase_eta_s=84});return true')
        time.sleep(2)
        device.shot(out / "secondary-series.png")
        command('Badge.finish("Refresh paused: catalog unavailable or incomplete; '
                'retrying when connected after the retry delay");return true')
        time.sleep(1)
        device.shot(out / "paused.png")
        command('Badge.start(false,{pct=99});Badge.finish();return true')
        time.sleep(1)
        device.shot(out / "done.png")
    finally:
        device.shell("rm", "-f", staged)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    capture(Emulator(args.serial), args.out)
