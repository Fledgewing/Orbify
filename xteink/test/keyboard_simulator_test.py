#!/usr/bin/env python3
"""One isolated 0.11 SDL keyboard run; no device, account, or saved emulator state."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('checkout', type=Path)
a = parser.parse_args()
binary = a.checkout.resolve() / '.pio/build/x4-pro-simulator/program'
with tempfile.TemporaryDirectory(prefix='keyboard-011-sim-') as directory:
    root = Path(directory)
    state = root / 'fs_/.crosspoint'
    state.mkdir(parents=True)
    (state/'state.json').write_text('{"releaseNotesSeen":65535}')
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('CROSSINK_', 'CROSSPOINT_', 'ORBIFY_', 'BOOKSYNC_'))}
    env.update(SDL_VIDEODRIVER='dummy', SDL_RENDER_DRIVER='software', SDL_AUDIODRIVER='dummy',
               BOOKSYNC_SIM_KEYBOARD_LATENCY='1', CROSSINK_SIMULATOR_SMOKE_TEST='1')
    result = subprocess.run([str(binary)], cwd=root, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=30)
    marker = 'Keyboard latency: delayed tap q, real hold Q, incremental paints passed'
    # Never echo arbitrary firmware output, even on failure.
    assert result.returncode == 0, f'Keyboard simulator exited {result.returncode}'
    assert marker in result.stdout, 'Keyboard simulator completion marker missing'
print('PASS 0.11 X4 Pro simulator keyboard: delayed tap q, real hold Q, incremental paints')
