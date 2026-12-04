#!/usr/bin/env python3
"""Host-only supervisor lifecycle. Synthetic private config, no devices/network."""
from pathlib import Path
import os
import subprocess
import tempfile
import time
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'orbit.koplugin/kindle/supervisor.sh'

class SupervisorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='booksync-supervisor-')
        self.root = Path(self.temp.name)
        (self.root / 'runtime').mkdir()
        (self.root / 'daemon.conf').write_text('synthetic private configuration\n')
        self.env = dict(os.environ, BOOKSYNC_PRIVATE_DIR=str(self.root), BOOKSYNC_TEST_MARKERS=str(self.root))
        self.process = None

    def tearDown(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.communicate(timeout=5)
        self.temp.cleanup()

    def daemon(self, code=None):
        path = self.root / 'runtime/booksyncd'
        path.write_text(code or '''#!/bin/sh
trap 'touch "$BOOKSYNC_TEST_MARKERS/stopped"; exit 0' TERM INT HUP
IFS= read -r configuration || exit 8
[ "$configuration" = 'synthetic private configuration' ] || exit 9
touch "$BOOKSYNC_TEST_MARKERS/started"
while :; do sleep 0.05; done
''')
        path.chmod(0o700)

    def start(self):
        self.process = subprocess.Popen(['sh', str(SCRIPT)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        return self.process

    def marker(self, name):
        deadline = time.monotonic() + 5
        while not (self.root / name).exists():
            self.assertLess(time.monotonic(), deadline, name)
            time.sleep(.02)

    def test_eof_stops_only_owned_daemon_and_logs_nothing(self):
        self.daemon()
        p = self.start()
        self.marker('started')
        p.stdin.close()
        p.stdin = None
        out, err = p.communicate(timeout=5)
        self.marker('stopped')
        self.assertEqual((p.returncode, out, err), (0, b'', b''))

    def test_term_stops_daemon(self):
        self.daemon()
        p = self.start()
        self.marker('started')
        p.terminate()
        self.assertEqual(p.communicate(timeout=5), (b'', b''))
        self.marker('stopped')

    def test_daemon_exit_reaps_watchdog(self):
        self.daemon('#!/bin/sh\nexit 7\n')
        p = self.start()
        p.wait(timeout=5)  # Keep the reader lifetime pipe open while the daemon exits.
        self.assertEqual(p.communicate(timeout=5), (b'', b''))
        self.assertEqual(p.returncode, 7)

    def test_missing_runtime_fails_without_logging_configuration(self):
        p = self.start()
        self.assertEqual(p.communicate(timeout=5), (b'', b''))
        self.assertEqual(p.returncode, 3)

    def test_complete_runtime_supervisor_gets_same_lifetime_pipe(self):
        path = self.root / 'runtime/booksync-supervisor'
        path.write_text('''#!/bin/sh
touch "$BOOKSYNC_TEST_MARKERS/started"
while IFS= read -r unused; do :; done
touch "$BOOKSYNC_TEST_MARKERS/stopped"
''')
        path.chmod(0o700)
        p = self.start()
        self.marker('started')
        p.stdin.close()
        p.stdin = None
        self.assertEqual(p.communicate(timeout=5), (b'', b''))
        self.marker('stopped')

if __name__ == '__main__':
    unittest.main()
