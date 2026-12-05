#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Runner safety checks; no QEMU, network, devices or serial ports."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
import sys
sys.dont_write_bytecode = True
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
loader = importlib.machinery.SourceFileLoader('emu_loop', str(ROOT / 'tools/emu-loop'))
spec = importlib.util.spec_from_loader('emu_loop', loader)
loop = importlib.util.module_from_spec(spec)
loader.exec_module(loop)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.live = self.root / 'x4pro'
        self.live.mkdir()
        self.args = SimpleNamespace(state=self.root, device='x4pro', emulator=self.root,
                                    partitions=None, command='snapshot', name='baseline')

    def test_app_update_preserves_nvs_and_filesystems(self):
        # The fixture includes arbitrary nonblank NVS, OTA and filesystem bytes.
        old = bytes(range(256)) * 65536
        new = b'\xff' * 0x1000000
        new = bytearray(new)
        new[0x8000:0x8c00] = old[0x8000:0x8c00]
        new[0x10000:0x30000] = b'A' * 0x20000
        (self.live / 'flash.bin').write_bytes(old)
        binary = self.root / 'firmware.bin'
        binary.with_suffix('.parttable').touch()
        parts = [(1, 2, 0x9000, 0x5000), (1, 0, 0xe000, 0x2000),
                 (0, 16, 0x10000, 0x20000), (1, 0x82, 0x40000, 0x10000)]
        mk = SimpleNamespace(make_flash=lambda *_: bytes(new), read_partitions=lambda _: parts,
                             app_partition=lambda _: parts[2])
        with patch.object(loop, 'module', return_value=mk):
            loop.compose(self.args, binary)
        actual = (self.live / 'flash.bin').read_bytes()
        self.assertEqual(actual[:0xe000], old[:0xe000])
        self.assertEqual(actual[0xe000:0x10000], b'\xff' * 0x2000)
        self.assertEqual(actual[0x10000:0x30000], b'A' * 0x20000)
        self.assertEqual(actual[0x30000:], old[0x30000:])
        altered = bytearray(new)
        altered[0x8000] ^= 1
        mk.make_flash = lambda *_: bytes(altered)
        with patch.object(loop, 'module', return_value=mk):
            with self.assertRaises(ValueError):
                loop.compose(self.args, binary)
        self.assertEqual((self.live / 'flash.bin').read_bytes(), actual)

    def test_snapshot_restore_copies_flash_and_card(self):
        for name in ('flash.bin', 'sd.img'):
            (self.live / name).write_bytes(name.encode())
        loop.snapshot(self.args)
        with self.assertRaises(ValueError):
            loop.snapshot(self.args)
        (self.live / 'sd.img').write_bytes(b'changed')
        self.args.command = 'restore'
        loop.snapshot(self.args)
        self.assertEqual((self.live / 'sd.img').read_bytes(), b'sd.img')
        self.assertEqual((self.live / 'flash.bin').read_bytes(), b'flash.bin')

    def test_refresh_deadline_uses_guest_time_and_samples_heaps(self):
        self.args.timeout = 10
        self.args.success = r'Full refresh: Done'
        class Guest:
            def __init__(self):
                self.text = ''
                self.clock = 0
                self.steps = []
            def log(self):
                return self.text
            def command(self, verb, *steps):
                self.steps.extend(steps)
                if steps[0] == 'wait:5':
                    self.clock += 5000
                    if self.clock == 5000:
                        self.text += 'Full refresh progress: 0%\n'
                    return json.dumps({'guest_ms': self.clock})
                return ''
        stalled = Guest()
        with self.assertRaisesRegex(RuntimeError, 'progress-stalled'):
            loop.wait_refresh(self.args, stalled)
        self.assertIn('heap:stalled', stalled.steps)
        self.assertIn('shot:stalled', stalled.steps)
        self.assertGreaterEqual(stalled.clock, 60000)
        class Finished(Guest):
            def command(self, verb, *steps):
                value = super().command(verb, *steps)
                if self.clock >= 10000:
                    self.text += 'Full refresh: Done\n'
                return value
        finished = Finished()
        self.assertGreater(loop.wait_refresh(self.args, finished), 0)
        self.assertIn('heap:terminal', finished.steps)

    def test_refresh_progress_ignores_frontlight_and_battery(self):
        text = ('[10] [LIGHT] Frontlight up: 60% warm=50%\n'
                '[20] Battery 80%\n'
                '[30] [ORB] Full refresh progress: 2%\n'
                '[40] [ORB] Full refresh paint: partial percent=3 focus=0 terminal=0\n')
        self.assertEqual(loop.progress_points(text), [(0.03, 2), (0.04, 3)])

    def test_console_ingress_never_records_unknown_payloads(self):
        fallback = SimpleNamespace(redact=lambda _line: '[suppressed]')
        secret = 'private-token https://login.tailscale.com/a/private-code user-secret'
        self.assertNotIn('private-code', loop.sanitize_console(secret, fallback))
        self.assertNotIn('private-token', loop.sanitize_console('[100] [ACT] Screen open: Home ' + secret, fallback))
        self.assertEqual(loop.sanitize_console('[100] [INF] [ACT] Screen open: Home elapsedMs=25', fallback),
                         '[100] [INF] [ACT] Screen open: Home elapsedMs=25')
        self.assertIn('Full refresh progress: 42%', loop.sanitize_console(
            '[200] [INF] [ORB] Full refresh paint: partial percent=42 focus=0 terminal=0 ' + secret, fallback))
        self.assertIn('[ERR] panic', loop.sanitize_console('assert failed: ' + secret, fallback))

    def test_capture_export_refuses_a_real_account(self):
        account = json.dumps({'username': 'private-user', 'password_obf': 'private-value'}).encode()
        with patch.object(loop.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=account)):
            self.assertFalse(loop.capture_safe(self.args))
        with patch.object(loop.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stdout=b'')):
            self.assertFalse(loop.capture_safe(self.args))  # unreadable is not fresh
        (self.live / 'test-only').touch()
        with patch.object(loop.subprocess, 'run', side_effect=AssertionError('must not read test credentials')):
            self.assertTrue(loop.capture_safe(self.args))

    def test_reports_export_only_audited_telemetry_and_internal_heap(self):
        parser = Path(os.environ.get('EMU_LOOP_PARSER', ROOT / 'tools/device-loop'))
        if not parser.is_file():
            self.skipTest('device-loop worker parser has not landed; set EMU_LOOP_PARSER')
        self.args.parser = parser
        self.args.min_internal, self.args.min_block = 32768, 16384
        self.args.control, self.args.success = 'ui', r'Screen open: Home'
        report = self.root / 'report'
        report.mkdir()
        out = self.root / 'run'
        (out / 'heaps').mkdir(parents=True)
        (out / 'run.jsonl').write_text(json.dumps({'type': 'step', 'step': 'heap',
                                                  'name': 'boot', 'ok': True}) + '\n')
        # Free PSRAM must never mask low internal DRAM.
        (out / 'heaps/boot.json').write_text(json.dumps({'heaps': [
            {'caps': ['INTERNAL'], 'infoMinFree': 30000, 'largest': 12000},
            {'caps': ['SPIRAM'], 'infoMinFree': 7000000, 'largest': 6000000}]}))
        secret = 'private-ssid private-user secret-login-code https://private.example.invalid'
        session = SimpleNamespace(out=out, log=lambda: '[100] [ACT] Screen open: Home\n' + secret)
        result = loop.telemetry(self.args, session, 'boot', report)
        self.assertFalse(result['ok'])
        self.assertEqual(result['internalMin'], 30000)
        self.assertEqual(result['internalLargest'], 12000)
        for path in report.iterdir():
            self.assertNotIn(secret, path.read_text())
            self.assertNotIn('private.example', path.read_text())


if __name__ == '__main__':
    unittest.main()
