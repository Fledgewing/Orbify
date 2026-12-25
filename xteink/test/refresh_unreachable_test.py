#!/usr/bin/env python3
"""Real Home activity, transport owner and boot scheduler; all raw output stays in memory."""
import argparse
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).parent / 'e2e'))
from sim import SdCard, SILENT_REBOOT_MAGIC, UI_THEME_BOOKORBIT


def run(program, mode, script='7500:QUIT', delay=1000, boot=True, bulk=False, view=False, saved_status='Running'):
    with tempfile.TemporaryDirectory() as directory:
        card = SdCard(Path(directory), 'http://' + socket.gethostbyname('localhost') + ':9',
                      {'username': secrets.token_hex(16), 'password': secrets.token_hex(16)})
        if not boot:card.theme(UI_THEME_BOOKORBIT)
        if boot and not bulk:
            # This exercises an ordinary refresh of an already-synced legacy
            # mirror, not the first-sync Full-refresh offer.
            folder = card.crosspoint / 'orbify'
            folder.mkdir()
            (folder / 'mirror.state').write_text('1700000000\tfixture\n')
        if not boot or bulk:
            folder = card.crosspoint / 'orbify'
            folder.mkdir()
            (folder / 'mirror.request').write_text('1\n')
            (folder / 'refresh.status').write_text(saved_status)
            if not boot:
                (folder / 'mirror.start').write_text('1\n')
            if view:
                (folder / 'mirror.view').write_text('1\n')
        env = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_RENDER_DRIVER='software',
                   CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',
                   ORBIFY_SIM_PROFILE_BUDGET='x4-pro',
                   CROSSINK_SIMULATOR_PSRAM_TOTAL='8388608', CROSSINK_SIMULATOR_PSRAM_FREE='7663980',
                   CROSSINK_SIMULATOR_PSRAM_LARGEST='7602164',
                   ORBIFY_SIM_REFRESH_FAILURE=mode,
                   ORBIFY_SIM_REFRESH_CONNECT_MS=str(delay), CROSSPOINT_SIM_INPUT_SCRIPT=script)
        for key in ('MAGIC', 'TARGET', 'PAYLOAD'):
            env.pop('CROSSPOINT_SIM_SILENT_REBOOT_' + key, None)
        if boot:
            env.update(CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),
                       CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36', CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0')
        proc = subprocess.Popen([str(program.resolve())], cwd=directory, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            raw, _ = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise AssertionError('simulator did not remain responsive (raw output suppressed)') from None
        output = raw.decode(errors='replace')
        assert proc.returncode == 0, 'simulator failed (raw output suppressed)'
        assert not any(x in output for x in ('Segmentation fault', 'AddressSanitizer', 'std::bad_alloc'))
        if not boot:
            assert (folder / 'mirror.request').exists(), 'retained checkpoint lost'
        return output


def at(output, text):
    match = re.search(r'\[(\d+)\][^\n]*' + re.escape(text), output)
    assert match, 'expected UI/transport event missing: ' + text
    return int(match[1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('program', type=Path)
    args = parser.parse_args()
    for mode, reason in [('no_session', "your server isn't answering on Tailscale"),
                         ('errno113', 'the connection failed'), ('dns', "its name couldn't be found (DNS)"),
                         ('tls', "a secure connection couldn't be established (TLS)")]:
        out = run(args.program, mode)
        assert at(out, "Refresh status: Can't reach your server: " + reason) < 2500, 'error not shown promptly'
        assert 'Refresh controls: Retry | Back' in out, 'explicit Retry missing'
        assert out.count('SIMREFRESH transport failed:') == 1, 'failure automatically replayed'
        print('PASS visible bounded failure: ' + mode)
    for mode, reason in [('no_session', "your server isn't answering on Tailscale"),
                         ('errno113', 'the connection failed')]:
        out = run(args.program, mode, bulk=True)
        assert at(out, "Refresh status: Can't reach your server: " + reason) < 6500
        assert 'Refresh controls: Back | Start over' in out
        assert out.count('SIMREFRESH transport failed:') == 1
        print('PASS Full refresh bounded failure: ' + mode)
    out = run(args.program, 'no_session', '3500:CONFIRM:100;7500:QUIT')
    assert out.count('SIMREFRESH transport failed:') == 2, 'Retry must run exactly one further attempt'
    print('PASS explicit Retry, no automatic replay')
    out = run(args.program, 'no_session', '2000:CONFIRM:100;2500:BACK:100;6500:QUIT', delay=5000)
    assert 2000 <= at(out, 'Home refresh action handled: Cancel') <= 2300, 'Cancel blocked on transport'
    assert 2500 <= at(out, 'Home refresh Back handled; cancellation queued') <= 2800, 'Back blocked on transport'
    assert 'Refresh status: Can\'t reach' not in out, 'late failure repainted cancelled activity'
    print('PASS Cancel and Back during pending transport')
    out = run(args.program, 'no_session', '2000:BACK:100;6500:QUIT', delay=5000)
    assert 2000 <= at(out, 'Home refresh Back handled; cancellation queued') <= 2300, 'Back blocked on transport'
    print('PASS immediate Back during pending transport')
    out = run(args.program, 'no_session', bulk=True, view=True,
              saved_status='Paused: sign in to BookOrbit to reach your server')
    assert 'Refresh status: Paused: sign in to BookOrbit to reach your server' in out
    assert 'SIMREFRESH transport failed:' not in out, 'auth pause replayed on status reopen'
    print('PASS retained 401 pause preserves sign-in wording without networking')
    out = run(args.program, 'no_session', boot=False)
    assert 'Retained refresh checkpoint: idle until explicit user Retry' in out
    assert 'Home refresh explicitly started:' not in out
    assert 'SIMREFRESH transport failed:' not in out
    assert 'Full refresh worker stack' not in out
    assert 'Wi-Fi hold + ' not in out
    assert 'Entering activity: WifiSelection' not in out
    print('PASS cold boot retains checkpoint without starting refresh or Wi-Fi')

if __name__ == '__main__':
    main()
