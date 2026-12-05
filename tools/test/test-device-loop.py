#!/usr/bin/env python3
import importlib.machinery
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch, MagicMock
import tempfile
import itertools
import sys
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[2]
loader = importlib.machinery.SourceFileLoader('device_loop', str(ROOT/'tools/device-loop'))
spec = importlib.util.spec_from_loader(loader.name, loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)

class ParserTest(unittest.TestCase):
    def parse(self, name):
        p = m.Parser('full-refresh')
        for line in (Path(__file__).parent/'fixtures/device-loop'/name).read_text().splitlines():
            p.feed(line)
        p.verdict()
        return p

    def test_recorded_failure(self):
        p = self.parse('1025.log')
        self.assertTrue({'internal-heap-floor', 'internal-block-floor', 'storage-timeout', 'credential-read-error'} <= p.errors)
        self.assertEqual(p.low, 3536)
        q = m.Parser('full-refresh')
        for line in (Path(__file__).parent/'fixtures/device-loop/1025.log').read_text().splitlines():
            q.feed(m.redact(line))
        q.verdict()
        self.assertIn('storage-timeout', q.errors)

    def test_catalog_text_cannot_spoof_terminal_success(self):
        p = m.Parser('full-refresh')
        for line in (Path(__file__).parent/'fixtures/device-loop/good.log').read_text().splitlines():
            p.feed('book title: '+line if '[TEST] RESULT' in line else line)
        self.assertFalse(p.verdict())
        self.assertIn('terminal-success-missing', p.errors)

    def test_good(self):
        self.assertFalse(self.parse('good.log').errors)

    def test_stall_even_when_percent_eventually_advances(self):
        p = m.Parser('full-refresh')
        p.feed('[TEST] PROGRESS percent=0', 0)
        p.feed('[TEST] PROGRESS percent=1', 61)
        self.assertIn('progress-stalled', p.errors)

    def test_terminal_does_not_hide_late_panic(self):
        p = self.parse('good.log')
        p.feed('Guru Meditation', 60)
        self.assertFalse(p.verdict())

    def test_wrong_scenario_and_missing_telemetry(self):
        p = m.Parser('boot')
        p.feed('[TEST] RESULT scenario=idle-wifi status=PASS')
        self.assertFalse(p.verdict())

    def test_privacy(self):
        private = ['test-network', 'aa:bb:cc:dd:ee:ff', 'reader.private.ts.net',
                   '100.101.102.103', 'https://server.invalid', 'private-user', 'private-device', '2001:db8::1']
        for secret in private:
            for line in (secret, '[ERR] ssid='+secret, '[TEST] RESULT reason='+secret, '[TEST] RESULT scenario='+secret):
                self.assertNotIn(secret, m.redact(line))

    def test_serial_run_uses_ready_and_retains_only_safe_telemetry(self):
        wire = MagicMock()
        wire.__enter__.return_value = wire
        lines = iter((Path(__file__).parent/'fixtures/device-loop/good.log').read_bytes().splitlines() +
                     [b'ssid=private-radio username=private-account'])
        wire.readline.side_effect = lambda *_: next(lines, b'')
        serial = SimpleNamespace(Serial=MagicMock(return_value=wire))
        reset = MagicMock()
        modules = {'serial': serial, 'esptool': SimpleNamespace(),
                   'esptool.reset': SimpleNamespace(HardReset=reset)}
        ticks = itertools.count(0, 0.2)
        with tempfile.TemporaryDirectory() as d, patch.dict(sys.modules, modules), \
             patch.object(m.time, 'monotonic', side_effect=lambda: next(ticks)), \
             patch('builtins.print'):
            args = SimpleNamespace(port='fake-port', timeout=20, min_internal=32768,
                                   min_block=16384, progress_timeout=60)
            log = Path(d)/'run.log'
            self.assertEqual(m.run(args, 'full-refresh', log), 0)
            wire.write.assert_called_once_with(b'test full-refresh\n')
            reset.assert_called_once_with(wire, uses_usb=True)
            saved = log.read_text()
            self.assertNotIn('private-radio', saved)
            self.assertNotIn('private-account', saved)
            self.assertIn('[LOOP] PASS full-refresh elapsed=', saved)

    def test_flash_only_writes_app_and_boot_selector(self):
        with tempfile.TemporaryDirectory() as d:
            app, boot = Path(d)/'firmware.bin', Path(d)/'boot_app0.bin'
            app.write_bytes(b'\xe9' + b'\0'*63)
            boot.write_bytes(b'\0'*8192)
            args = SimpleNamespace(boot_app0=boot, port='fake-port')
            with patch.object(m.subprocess, 'run') as execute:
                execute.return_value.returncode = 0
                m.flash(args, app)
                command = execute.call_args.args[0]
                self.assertEqual(command[-4:], ['0xe000', str(boot), '0x10000', str(app)])
                self.assertNotIn('erase_flash', command)
            app.write_bytes(b'bad')
            with patch.object(m.subprocess, 'run') as execute:
                with self.assertRaises(ValueError):
                    m.flash(args, app)
                execute.assert_not_called()

    def test_redacted_logs_remain_parseable(self):
        for name in ('good.log', '1025.log'):
            p = m.Parser('full-refresh')
            for line in (Path(__file__).parent/'fixtures/device-loop'/name).read_text().splitlines():
                p.feed(m.redact(line))
            self.assertEqual(p.verdict(), name == 'good.log')

if __name__ == '__main__':
    unittest.main()
