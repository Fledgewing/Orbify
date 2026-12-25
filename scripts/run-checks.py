#!/usr/bin/env python3
"""Dispatch existing test files, with per-command elapsed time and no downloads."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
os.environ.setdefault('ARDUINOJSON_DIR', str(ROOT / 'upstream/ArduinoJson/src'))
os.environ['ORBIFY_REQUIRE_RENDER'] = '1'


def run(command, **kwargs):
    print('+ ' + ' '.join(map(str, command)), flush=True)
    started = time.monotonic()
    result = subprocess.run(command, **kwargs)
    print(f'  exit {result.returncode}; {time.monotonic() - started:.2f}s', flush=True)
    if result.returncode:
        raise SystemExit(result.returncode)


def require_simulator_headers():
    header = ROOT / 'upstream/crossink-v2.0/.pio/libdeps/x4-pro-simulator/simulator/src/orbify_sim_alloc.h'
    if not header.is_file():
        raise SystemExit('missing patched simulator headers; build Dockerfile.check first')


def lint():
    run(['shellcheck', '-x',
         'tools/rename-to-booksync.sh', 'tools/repo-urls.sh', 'tools/test/test-repo-urls.sh',
         'tools/install-usb.sh', 'tools/test/test-install-usb.sh', 'android/koreader/package.sh',
         'tools/upstreams', 'tools/android-test-version.sh', 'tools/sideload-android.sh',
         'tools/sideload-xteink.sh', 'tools/test/test-sideload.sh',
         'tools/feed-keys/feed-keys', 'tools/test/test-feed-keys.sh',
         'scripts/check.sh', 'scripts/init-check-tree.sh', 'scripts/prepare-check.sh'])
    run(['actionlint'])


def package():
    with tempfile.TemporaryDirectory() as directory:
        archive = str(Path(directory) / 'orbit.koplugin.zip')
        run(['bash', 'android/koreader/package.sh', '0.0.0-ci', archive])
        import zipfile
        with zipfile.ZipFile(archive) as z:
            assert all(name.startswith('orbit.koplugin/') for name in z.namelist())
            assert b'local PATCH_VERSION = "0.0.0-ci"' in z.read('orbit.koplugin/main.lua').splitlines()
            for member, source in [('settings_schema.json', 'shared/settings/schema.json'),
                                   ('catalog_sections.json', 'shared/fixtures/catalog/sections.json')]:
                assert z.read('orbit.koplugin/' + member) == Path(source).read_bytes()


# Exact file selectors; unknown or excluded paths fail before any test runs.
commands = {}
for path in sorted(Path('tools/test').glob('test-*')):
    if path.suffix in ('.py', '.sh'):
        commands[str(path)] = ['python3' if path.suffix == '.py' else 'bash', str(path)]
for path in ['shared/about/test_credits.py', 'tools/releases/test_android_feed.py',
             'tools/e2e/test_kit.py', 'tools/e2e/android/test_release.py']:
    commands[path] = ['python3', path]
for path in ['android/koreader/test/test_logic.lua', 'android/koreader/test/test_flows.lua']:
    commands[path] = ['luajit', path]
commands['android/koreader/test/plugin_compat.lua'] = [
    'luajit', 'android/koreader/test/plugin_compat.lua',
    'upstream/bookorbit/koreader-plugin/bookorbit.koplugin']
commands['android/koreader/test/koreader_compat.lua'] = [
    'luajit', 'android/koreader/test/koreader_compat.lua', 'upstream/koreader', 'upstream/koreader-base']
commands['tools/attest-check/test/check.test.mjs'] = ['node', '--test', 'tools/attest-check/test/check.test.mjs']
commands['xteink/test/upstream_line_test.sh'] = ['bash', 'xteink/test/upstream_line_test.sh']
commands['xteink/test/run-host-tests.sh'] = ['bash', 'xteink/test/run-host-tests.sh', 'upstream/crossink-v2.0']
host_files = {str(p) for p in Path('xteink/test').glob('*_test.cpp')}
host_files.add('xteink/test/lwip_lock_test.c')
host_files.add('xteink/test/eob_render.cpp')

if sys.argv[1:] == ['--lint']:
    lint()
elif sys.argv[1:]:
    selected = []
    for argument in sys.argv[1:]:
        path = Path(argument)
        try:
            name = str(path.resolve().relative_to(ROOT))
        except ValueError:
            raise SystemExit(f'test outside checkout: {argument}')
        if name not in commands and name not in host_files:
            raise SystemExit(f'unsupported test file: {argument}')
        selected.append(name)
    for name in dict.fromkeys(selected):
        if name == 'xteink/test/run-host-tests.sh':
            require_simulator_headers()
        run(['python3', 'scripts/host-test.py', name] if name in host_files else commands[name])
else:
    lint()
    for name, command in commands.items():
        # The unmodified host runner also executes this shell test.
        if name == 'xteink/test/upstream_line_test.sh':
            continue
        env = dict(os.environ)
        if name == 'xteink/test/run-host-tests.sh':
            require_simulator_headers()
        # Keep the kit's existing default: local stubs, no live-server tests.
        if name == 'tools/e2e/test_kit.py':
            env.pop('ORBIFY_E2E_LIVE', None)
        run(command, env=env)
    package()
    run(['luajit', 'android/koreader/test/test_flows.lua'], env=dict(
        os.environ, ORBIT_KOREADER_SOURCE=str(ROOT / 'upstream/koreader'),
        ORBIT_TEST_ONLY='startup', ORBIT_REQUIRE_READER_FLOWS='1'))
    run(['node', 'tools/attest-check/check.mjs', '--list'])
