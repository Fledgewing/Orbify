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

    def synthetic_flash(self):
        import struct
        n = loop.nvs_module()
        nv = n.NVS(b'\xff' * 0x6000)
        nv.string('microlink', 'unrelated', 'preserve')
        for key in ('machine_pri', 'machine_pub', 'wg_private', 'wg_public', 'disco_pri', 'disco_pub'):
            data = bytes(range(32))
            nv.append(n.entry(nv.namespaces['microlink'], 0x41, key,
                              struct.pack('<HH', 32, 0xffff) + n.crc(data), 2) + data)
        nv.string('tailnet', 'reader_id', 'old-reader')
        nv.string('account', 'signed_in', 'preserve-account')
        data = bytearray(b'\xff' * 0x20000)
        data[0x8000:0x8020] = struct.pack('<HBBII16sI', 0x50aa, 1, 2, 0x9000, len(nv.data), b'nvs', 0)
        data[0x9000:0x9000+len(nv.data)] = nv.data
        return bytes(data)

    def test_provision_preserves_unrelated_entries_and_bytes(self):
        n = loop.nvs_module()
        before = self.synthetic_flash()
        after = n.provision(before, 'tskey-auth-synthetic', 'synthetic', 'new-reader')
        offset, size = n.partition(before)
        old = n.NVS(before[offset:offset+size])
        new = n.NVS(after[offset:offset+size])
        changed = {('microlink', k) for k in ('machine_pri', 'machine_pub', 'wg_private', 'wg_public')}
        changed |= {('tailnet', k) for k in ('auth_key', 'device_name', 'reader_id')}
        self.assertEqual({k:v for k,v in old.values().items() if k[:2] not in changed},
                         {k:v for k,v in new.values().items() if k[:2] not in changed})
        self.assertFalse(any(k[:2] in changed and k[0] == 'microlink' for k in new.values()))
        self.assertNotEqual(old.values()[('tailnet','reader_id',0x21,255)],
                            new.values()[('tailnet','reader_id',0x21,255)])
        self.assertEqual(before[:offset], after[:offset])
        self.assertEqual(before[offset+size:], after[offset+size:])
        # Every original unaffected entry and payload stays at the same offset.
        for page, slot, span, ns, kind, key, chunk, value in old.records:
            names = {v:k for k,v in old.namespaces.items()}
            if (names.get(ns), key) not in changed:
                start = page+64+slot*32
                self.assertEqual(old.data[start:start+span*32], new.data[start:start+span*32])
        # Bitmaps may change only at erased or appended entry positions.
        allowed = set()
        for nv in (old, new):
            for page, slot, span, ns, kind, key, chunk, value in nv.records:
                names = {v:k for k,v in nv.namespaces.items()}
                if (names.get(ns), key) in changed:
                    allowed.update(range(page+64+slot*32, page+64+(slot+span)*32))
                    allowed.update(page+32+i//4 for i in range(slot,slot+span))
        self.assertTrue(all(i in allowed for i,(a,b) in enumerate(zip(old.data,new.data)) if a != b))

    def test_clone_absent_secure_file_and_complete_flow(self):
        import contextlib, io
        self.args.items = ['2']
        private = self.root / 'emu/private'; private.mkdir(parents=True)
        with patch.object(loop, 'BASE', self.root):
            with self.assertRaisesRegex(loop.LoopFailure, 'reusable, ephemeral, pre-approved'):
                with patch.object(loop.sys, 'argv', ['emu-loop', 'clone', '2']):
                    loop.main()
            self.assertFalse((self.root / 'emu-runs').exists())
            key = private / 'ts-authkey'
            key.write_text('tskey-auth-synthetic')
            key.chmod(0o644)
            with self.assertRaisesRegex(loop.LoopFailure, '0600'):
                loop.clone(self.args)
            key.chmod(0o600)
            with patch.object(loop.os, 'getuid', return_value=-1):
                with self.assertRaisesRegex(loop.LoopFailure, 'owned by you'):
                    loop.auth_key_file(key)
            link = private / 'link'; link.symlink_to(key)
            with self.assertRaises(loop.LoopFailure): loop.auth_key_file(link)
            source = self.root / 'emu/snapshots/x4pro/signed-in'; source.mkdir(parents=True)
            flash = self.synthetic_flash()
            (source / 'flash.bin').write_bytes(flash)
            (source / 'sd.img').write_bytes(b'synthetic-signed-in-card')
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                loop.clone(self.args)
            self.assertEqual(output.getvalue(), '')
            live = self.root / 'emu-runs/clone-2/x4pro'
            self.assertEqual((live/'sd.img').read_bytes(), (source/'sd.img').read_bytes())
            self.assertEqual((source/'flash.bin').read_bytes(), flash)
            self.assertNotEqual((live/'flash.bin').read_bytes(), flash)
            n = loop.nvs_module(); data=(live/'flash.bin').read_bytes(); offset,size=n.partition(data)
            reader=n.NVS(data[offset:offset+size]).values()[('tailnet','reader_id',0x21,255)]
            self.assertLessEqual(len(reader),24)  # firmware's BookOrbit buffer includes the NUL
            with self.assertRaisesRegex(loop.LoopFailure, 'already exists'): loop.clone(self.args)

    def test_identity_lock_excludes_copies_and_allows_distinct_clones(self):
        n = loop.nvs_module()
        data = self.synthetic_flash()
        a = self.root / 'a'; b = self.root / 'b'
        for state in (a,b):
            (state/'x4pro').mkdir(parents=True)
            (state/'x4pro/flash.bin').write_bytes(data)
        first = SimpleNamespace(state=a, device='x4pro')
        second = SimpleNamespace(state=b, device='x4pro')
        with patch.object(loop, 'BASE', self.root), loop.identity_lock(first):
            with self.assertRaisesRegex(loop.LoopFailure, 'identity is already in use'):
                with loop.identity_lock(second): pass
        # The same cryptographic keys in blob-v2 chunks/index must share a lock
        # with legacy single-entry blobs, regardless of storage representation.
        import struct
        offset, size = n.partition(data)
        store = n.NVS(data[offset:offset+size])
        for key in ('machine_pri', 'wg_private'):
            value = store.blob('microlink', key)
            store.erase('microlink', key)
            ns = store.namespaces['microlink']
            store.append(n.entry(ns, 0x42, key, struct.pack('<HH',32,0xffff)+n.crc(value),2,128)+value)
            store.append(n.entry(ns, 0x48, key, struct.pack('<IBB',32,1,128)))
        rewritten=bytearray(data); rewritten[offset:offset+size]=store.data
        (b/'x4pro/flash.bin').write_bytes(rewritten)
        with patch.object(loop, 'BASE', self.root), loop.identity_lock(first):
            with self.assertRaisesRegex(loop.LoopFailure, 'identity is already in use'):
                with loop.identity_lock(second): pass
        for state, reader in ((a,'clone-a'), (b,'clone-b')):
            (state/'x4pro/flash.bin').write_bytes(n.provision(data,'tskey-auth-synthetic','synthetic',reader))
        with patch.object(loop, 'BASE', self.root), loop.identity_lock(first), loop.identity_lock(second):
            pass
        with patch.object(loop, 'BASE', self.root), loop.identity_lock(first):
            with self.assertRaisesRegex(loop.LoopFailure, 'state is already in use'):
                with loop.identity_lock(first): pass

    def test_reviewed_local_patches_apply_idempotently_and_reject_tampering(self):
        import hashlib
        import subprocess
        repo = self.root / 'emulator'
        repo.mkdir()
        def git(*args):
            return subprocess.run(['git', *args], cwd=repo, check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
        git('init', '-q')
        git('config', 'core.abbrev', '10')
        for name in ('a', 'b'): (repo / name).write_text('old\n')
        git('add', 'a', 'b')
        git('-c', 'commit.gpgsign=false', 'commit', '-qm',
            'fixture\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n'
            'Claude-Session: https://claude.ai/code/session_01BLYjLJzEkmBRpMx6vsJ4xw')
        patches = self.root / 'toolchains'; patches.mkdir()
        specs = []
        for name in ('a', 'b'):
            (repo / name).write_text('new\n')
            data = git('diff', '--binary', 'HEAD', '--', name)
            filename = name + '.patch'; (patches / filename).write_bytes(data)
            specs.append((filename, hashlib.sha256(data).hexdigest()))
            (repo / name).write_text('old\n')
        for name in ('a', 'b'): (repo / name).write_text('new\n')
        combined = hashlib.sha256(git('diff', '--binary', 'HEAD')).hexdigest()
        for name in ('a', 'b'): (repo / name).write_text('old\n')
        with patch.object(loop, 'BASE', self.root), patch.object(loop, 'LOCAL_PATCHES', tuple(specs)), \
             patch.object(loop, 'LOCAL_PATCH_SHA256', combined):
            loop.apply_local_patches(repo)
            loop.apply_local_patches(repo)
            self.assertEqual(loop.emulator_patch_hash(repo), combined)
            (repo / 'b').write_text('old\n')  # only the first reviewed patch applied
            loop.apply_local_patches(repo)
            self.assertEqual(loop.emulator_patch_hash(repo), combined)
            (repo / 'a').write_text('unknown edit\n')
            with self.assertRaisesRegex(ValueError, 'unreviewed'):
                loop.apply_local_patches(repo)
            (repo / 'a').write_text('new\n')
            (patches / 'b.patch').write_text('tampered')
            with self.assertRaisesRegex(ValueError, 'digest'):
                loop.apply_local_patches(repo)

    def test_settings_stress_requires_all_cycles_and_five_intentional_restarts(self):
        out = self.root / 'stress'; out.mkdir()
        rows = [{'step': 'mark', 'name': 'settings-stress-complete', 'ok': True}]
        rows += [{'step': 'heap', 'name': f'{prefix}-{i}', 'ok': True}
                 for prefix in ('no-wifi', 'after-scan', 'connected', 'after-sign-in') for i in range(1,6)]
        session = SimpleNamespace(out=out)
        def result(records, restarts):
            (out / 'run.jsonl').write_text('\n'.join(json.dumps(r) for r in records))
            r = {'ok': True, 'reasons': [], 'allowlisted': {'requested-auth-exit-restart': restarts}}
            loop.verify_settings_stress(session, r)
            return r
        self.assertTrue(result(rows, 5)['ok'])
        self.assertFalse(result(rows[:-1], 5)['ok'])
        self.assertFalse(result(rows, 4)['ok'])
        self.assertFalse(result(rows[1:], 5)['ok'])

    def test_settings_stress_refuses_real_account_state(self):
        self.args.control = 'ui'
        with self.assertRaisesRegex(ValueError, 'test-only'):
            loop.validate_stress_state(self.args)
        (self.live / 'test-only').touch()
        with patch.object(loop, 'quiet', return_value=json.dumps({'serverUrl': 'https://private.example'})):
            with self.assertRaisesRegex(ValueError, 'local synthetic'):
                loop.validate_stress_state(self.args)
        with patch.object(loop, 'quiet', return_value=json.dumps({'serverUrl': 'http://10.0.2.2:8000'})):
            loop.validate_stress_state(self.args)

    def test_auth_exit_intent_requires_the_recorded_back_action(self):
        out = self.root / 'intent'; out.mkdir()
        session = SimpleNamespace(out=out)
        path = out / 'run.jsonl'
        rows = [{'step': 'mark', 'name': 'bookorbit-auth-exit', 'ok': True},
                {'step': 'touch', 'text': 'touch:33,57', 'ok': True}]
        path.write_text('\n'.join(json.dumps(r) for r in rows))
        self.assertEqual(loop.auth_exit_intents(session), 1)
        rows[-1]['ok'] = False
        path.write_text('\n'.join(json.dumps(r) for r in rows))
        self.assertEqual(loop.auth_exit_intents(session), 0)
        rows = [{'step': 'touch', 'text': 'touch:33,57', 'ok': True},
                {'step': 'timeout', 'text': 'timeout:180', 'ok': True}]
        path.write_text('\n'.join(json.dumps(r) for r in rows))
        self.assertEqual(loop.auth_exit_intents(session), 1)

    def test_private_wifi_status_evidence_is_scoped_and_timestamp_matched(self):
        out = self.root / 'recovery'; out.mkdir()
        text = '[10] [ERR] [WIFI] reset\n[20] [suppressed]\n[30] [ACT] Screen open: Home'
        session = SimpleNamespace(out=out, log=lambda: text)
        diagnostic = {'networkEvents': [{'firmwareMs': 20, 'events': [], 'codes': [['status', '3']]}]}
        path = out / 'diagnostics.json'; path.write_text(json.dumps(diagnostic))
        lines, count = loop.network_recovery_lines(session, 'settings-stress')
        self.assertEqual(count, 1)
        self.assertIn('[20] [INF] [WIFI] station-connected', lines)
        self.assertEqual(loop.network_recovery_lines(session, 'boot'), (text.splitlines(), 0))
        diagnostic['networkTraceVersion'] = 2
        path.write_text(json.dumps(diagnostic))
        self.assertEqual(loop.network_recovery_lines(session, 'settings-stress')[1], 0)
        diagnostic['networkEvents'][0]['events'] = ['wifi-ip-ready']
        path.write_text(json.dumps(diagnostic))
        self.assertEqual(loop.network_recovery_lines(session, 'settings-stress')[1], 1)
        fallback = SimpleNamespace(redact=lambda _: '[suppressed]')
        marker = loop.sanitize_console('[20] [WIFI] Connection poll: elapsed=100ms status=3/CONNECTED rssi=-20', fallback)
        self.assertEqual(marker, '[20] [INF] [WIFI] station-connected')
        self.assertEqual(loop.sanitize_console(marker, fallback), marker)
        self.assertIn('station-connect-begin', loop.sanitize_console(
            '[20] [WIFI] Network selection/connection requested; private fields omitted', fallback))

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

    def test_home_navigation_uses_new_page_geometry_and_waits_for_intent(self):
        args = SimpleNamespace(device='x4pro')
        class Pages:
            def __init__(self):
                self.text = 'Screen open: Home\n'
                self.commands = []
            def log(self):
                return self.text
            def command(self, verb, *steps):
                self.commands.append(steps)
                if steps[0].startswith('swipe:'):
                    self.text += 'sync tile at 40,300 200x100\n'
        session = Pages()
        loop.start_full_refresh(args, session)
        self.assertEqual(session.commands[-1], ('touch:140,350:1200',
            'wait-log:Home: Full refresh asked for from the sync tile'))
        self.assertEqual(len(session.commands), 2)

    def test_home_adaptation_refuses_canonical_state_and_preserves_settings(self):
        self.args.state = loop.BASE / 'emu'
        with self.assertRaisesRegex(ValueError, 'disposable'):
            loop.select_bookorbit_home(self.args)
        self.args.state = self.root
        imported = []
        def command(argv):
            if argv[0] == 'mtype':
                return json.dumps({'uiTheme': 1, 'language': 'EN', 'fontSize': 3})
            imported.append(json.loads(Path(argv[4]).read_text()))
            return ''
        with patch.object(loop, 'quiet', side_effect=command):
            result = loop.select_bookorbit_home(self.args)
        self.assertEqual(result, {'previousTheme': 1, 'selectedTheme': 8})
        self.assertEqual(imported, [{'uiTheme': 8, 'language': 'EN', 'fontSize': 3}])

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
        self.assertEqual(loop.sanitize_console('[ORB] Full refresh terminal result: Catalog storage timed out ' + secret, fallback),
                         '[ORB] Full refresh terminal result: Catalog storage timed out')
        self.assertIn('[ERR] panic', loop.sanitize_console('assert failed: ' + secret, fallback))
        self.assertEqual(loop.sanitize_console(
            '[300] [ERR] [ORB] Refresh memory stop: catalog scratch allocation/floor internal=1 largest=2 psram=3 psramLargest=4 ' + secret, fallback),
            '[300] [ERR] [MEM] Refresh memory stop: catalog scratch allocation/floor internal=1 largest=2 psram=3 psramLargest=4')
        self.assertEqual(loop.sanitize_console('[301] [ERR] [ORB] Refresh stopped: reason=3 ' + secret, fallback),
                         '[301] [INF] [ORB] Refresh stopped: reason=3')
        self.assertEqual(loop.sanitize_console('[302] Refresh memory stop: ' + secret, fallback), '[suppressed]')

    def test_synthetic_wifi_provisioning_preserves_other_credentials(self):
        self.args.state = loop.BASE / 'emu'
        with self.assertRaisesRegex(ValueError, 'disposable'):
            loop.provision_emulator_wifi(self.args)
        self.args.state = self.root
        original = {'lastConnectedSsid': 'private-ssid',
                    'credentials': [{'ssid': 'private-ssid', 'password_obf': 'private-token'}]}
        imported = []
        def command(argv):
            if argv[0] == 'mtype': return json.dumps(original)
            imported.append(json.loads(Path(argv[4]).read_text()))
            return ''
        with patch.object(loop, 'quiet', side_effect=command):
            self.assertEqual(loop.provision_emulator_wifi(self.args), {'syntheticOpenApAdded': True})
        self.assertEqual(imported[0]['credentials'][0], original['credentials'][0])
        self.assertEqual(imported[0]['credentials'][1], {'ssid': 'PICSimLabWifi', 'password_obf': ''})
        self.assertEqual(imported[0]['lastConnectedSsid'], 'PICSimLabWifi')

    def test_private_network_trace_inspects_raw_without_persisting_payloads(self):
        path = self.root / 'network.jsonl'
        trace = loop.NetworkTrace(path)
        trace.feed('[10] [WIFI] No saved network to join in the background')
        trace.feed('[20] [WIFI] Joined private-ssid user-secret 192.0.2.1')
        trace.feed('connect failed errno=113 https://private.ts.net/private-token user-secret')
        trace.feed('AuthURL=https://login.tailscale.com/a/private-token?status=98765')
        trace.feed('[30] Catalog phase=1 done=200 total=10000 private-token')
        trace.close()
        text = path.read_text()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertIn('wifi-no-saved-network', text)
        self.assertIn('wifi-joined', text)
        self.assertIn('113', text)
        self.assertEqual(trace.events[-1]['catalog'], {'phase': 1, 'done': 200, 'total': 10000})
        for private in ('private-ssid', 'private-token', 'user-secret', '192.0.2.1', 'ts.net', 'https:', '98765'):
            self.assertNotIn(private, text)

    def test_terminal_categories_never_retain_private_payloads(self):
        secret = 'https://private.example/private user-secret private.ts.net 192.0.2.20'
        self.assertEqual(loop.terminal_label("Can't reach your server: the connection failed " + secret),
                         'Connection failed')
        self.assertEqual(loop.terminal_label('Paused: catalog storage timed out ' + secret),
                         'Catalog storage timed out')
        self.assertEqual(loop.terminal_label(secret), 'other')
        self.args.timeout = 10
        self.args.success = r'Full refresh: Done'
        class Terminal:
            text = ''
            def log(self): return self.text
            def command(self, _verb, *steps):
                if steps[0] == 'wait:5':
                    self.text += 'Full refresh terminal result: Connection failed\n'
                return json.dumps({'guest_ms': 5000})
        with self.assertRaisesRegex(RuntimeError, 'refresh-terminal-failed'):
            loop.wait_refresh(self.args, Terminal())

    def test_capture_export_refuses_a_real_account(self):
        account = json.dumps({'username': 'private-user', 'password_obf': 'private-value'}).encode()
        with patch.object(loop.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=account)):
            self.assertFalse(loop.capture_safe(self.args))
        with patch.object(loop.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stdout=b'')):
            self.assertFalse(loop.capture_safe(self.args))  # unreadable is not fresh
        (self.live / 'test-only').touch()
        with patch.object(loop.subprocess, 'run', side_effect=AssertionError('must not read test credentials')):
            self.assertTrue(loop.capture_safe(self.args))

    def test_reset_hang_is_distinct_and_firmware_boot_clears_it(self):
        state = loop.ConsoleState()
        state.feed('[1] [INF] [BOOT] starting', now=0)
        state.feed("Guru Meditation Error: Core 1 panic'ed (LoadProhibited).", now=1)
        state.feed('Backtrace: 0x403842ee:0x3fce0010', now=1)
        state.feed('rst:0xc (RTC_SW_CPU_RST)', now=2)
        self.assertFalse(state.overdue(now=31))
        self.assertTrue(state.overdue(now=32))
        monitor = SimpleNamespace(call=lambda cmd, **_kw: {'status':'running'} if cmd == 'query-status' else 'CPU#0\nPC=40000123\nCPU#1\nPC=40370000')
        with patch.object(loop.time, 'monotonic', return_value=32):
            self.assertTrue(loop.rom_reboot_hang(state, monitor))
        monitor.call = lambda cmd, **_kw: {'status':'running'} if cmd == 'query-status' else 'PC=42001000'
        with patch.object(loop.time, 'monotonic', return_value=32):
            self.assertFalse(loop.rom_reboot_hang(state, monitor))
        monitor.call = lambda cmd, **_kw: {'status':'paused'} if cmd == 'query-status' else 'PC=40000123'
        with patch.object(loop.time, 'monotonic', return_value=32):
            self.assertFalse(loop.rom_reboot_hang(state, monitor))
        state.feed('[1] [INF] [BOOT] starting', now=33)
        self.assertFalse(state.overdue(now=100))
        self.assertEqual(state.panics[0]['addresses'], ['0x403842ee'])
        self.assertEqual(state.panics[0]['kind'], 'LoadProhibited')

    def test_private_capture_permissions_and_fixed_reason_codes(self):
        directory = self.root / 'private'
        path, output = loop.private_recording(directory)
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        state = loop.ConsoleState()
        secret = 'https://login.tailscale.com/a/secret-token user=private-user private.ts.net 192.0.2.20'
        events = state.feed('[AUTH] status=401 reason=7 ' + secret)
        output.write('\n'.join(events)); output.close()
        self.assertEqual(state.reasons, {'status=401', 'reason=7', 'interactive-auth-required'})
        saved = path.read_text()
        for token in ('secret-token', 'private-user', 'private.ts.net', '192.0.2.20'):
            self.assertNotIn(token, saved)

    def test_decode_requires_matching_elf_and_removes_host_paths(self):
        import hashlib
        elf = self.root / 'app.elf'
        elf.write_bytes(b'synthetic ELF fixture')
        app = bytearray(256)
        binary = self.root / 'app.bin'
        binary.write_bytes(app)
        tool = self.root / 'addr2line'; tool.touch()
        args = SimpleNamespace(elf=elf, binary=binary, addr2line=tool)
        state = loop.ConsoleState()
        state.panics = [{'addresses': ['0x403842ee']}]
        self.assertEqual(loop.decoded_panics(args, state, self.root), ('elf-mismatch', []))
        app[176:208] = hashlib.sha256(elf.read_bytes()).digest()
        binary.write_bytes(app)
        with patch.object(loop, 'quiet', return_value='heap_caps_free\n/private-user/project/heap.c:86\n'):
            status, frames = loop.decoded_panics(args, state, self.root)
        self.assertEqual(status, 'decoded')
        self.assertEqual(frames[0]['source'], 'heap.c:86')
        self.assertNotIn('private-user', json.dumps(frames))

    def test_reports_export_only_audited_telemetry_and_internal_heap(self):
        parser = Path(os.environ.get('EMU_LOOP_PARSER', ROOT / 'tools/device-loop'))
        if not parser.is_file():
            self.skipTest('device-loop worker parser has not landed; set EMU_LOOP_PARSER')
        self.args.parser = parser
        self.args.min_internal, self.args.min_block, self.args.min_psram = 32768, 16384, 1536 * 1024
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
        session.log = lambda: '[100] [ACT] Screen open: Home\n[ERR] firmware panic\n[ERR] emulator reboot hang'
        classified = loop.telemetry(self.args, session, 'boot', report)
        self.assertIn('emulator reboot hang', classified['reasons'])
        self.assertEqual(classified['failureDomains'], {'firmwarePanic': True, 'emulatorRebootHang': True})
        session.log = lambda: '[ACT] Exiting activity: BookOrbitAuth\nrst:0xc (emulated boot)\n[ACT] Screen open: Home'
        classified = loop.telemetry(self.args, session, 'boot', report)
        self.assertEqual(classified['allowlisted']['requested-auth-exit-restart'], 1)
        self.assertNotIn('reset-or-panic', classified['reasons'])
        session.log = lambda: '[ACT] Screen open: BookOrbitAuth\nrst:0xc (emulated boot)\n[BOOT] silentReboot=1 silentTarget=0\n[ACT] Screen open: Home'
        classified = loop.telemetry(self.args, session, 'boot', report)
        self.assertEqual(classified['allowlisted']['requested-auth-exit-restart'], 1)
        self.assertNotIn('reset-or-panic', classified['reasons'])
        session.log = lambda: '[ACT] Screen open: BookOrbitAuth\nrst:0xc (emulated boot)\n[BOOT] silentReboot=1 silentTarget=3\n[ACT] Screen open: Home'
        self.assertIn('reset-or-panic', loop.telemetry(self.args, session, 'boot', report)['reasons'])
        session.log = lambda: '[ACT] Exiting activity: BookOrbitAuth\n[ACT] Screen open: Home\nrst:0xc (emulated boot)'
        self.assertIn('reset-or-panic', loop.telemetry(self.args, session, 'boot', report)['reasons'])
        warning = '[ERR] [WIFI] WiFi reset before begin failed; continuing with explicit begin ' + secret
        session.log = lambda: warning + '\n[INF] [WIFI] station-connected\n[ACT] Screen open: Home'
        classified = loop.telemetry(self.args, session, 'settings-stress', report)
        self.assertEqual(classified['allowlisted']['wifi-reset-before-explicit-begin'], 1)
        self.assertNotIn('error-line', classified['reasons'])
        self.assertIn('error-line', loop.telemetry(self.args, session, 'boot', report)['reasons'])
        session.log = lambda: warning + '\n[ACT] Screen open: Home'
        self.assertIn('wifi-reset-without-recovery', loop.telemetry(self.args, session, 'settings-stress', report)['reasons'])
        for path in report.iterdir():
            self.assertNotIn(secret, path.read_text())
            self.assertNotIn('private.example', path.read_text())

    def test_psram_floor_fails_x4pro_runs_that_pass_internal_floors(self):
        # Build 1142 passed the emulator with ~1.26 MB PSRAM minimum free, 208 KiB
        # above the firmware's 1 MiB catalog floor, then paused for memory on a device.
        parser = Path(os.environ.get('EMU_LOOP_PARSER', ROOT / 'tools/device-loop'))
        if not parser.is_file():
            self.skipTest('device-loop worker parser has not landed; set EMU_LOOP_PARSER')
        self.args.parser = parser
        self.args.min_internal, self.args.min_block, self.args.min_psram = 32768, 16384, 1536 * 1024
        self.args.control, self.args.success = 'ui', r'Screen open: Home'
        report = self.root / 'report'
        report.mkdir()
        out = self.root / 'run'
        (out / 'heaps').mkdir(parents=True)
        rows = []
        for name, psram in (('early', 7000000), ('peak', 1261708)):
            rows.append(json.dumps({'type': 'step', 'step': 'heap', 'name': name, 'ok': True}))
            (out / 'heaps' / (name + '.json')).write_text(json.dumps({'heaps': [
                {'caps': ['INTERNAL'], 'infoMinFree': 56084, 'largest': 31732},
                {'caps': ['SPIRAM'], 'infoMinFree': psram, 'largest': 597808}]}))
        (out / 'run.jsonl').write_text('\n'.join(rows) + '\n')
        session = SimpleNamespace(out=out, log=lambda: '[100] [ACT] Screen open: Home')
        result = loop.telemetry(self.args, session, 'boot', report)
        self.assertEqual(result['reasons'], ['psram-floor'])
        self.assertEqual((result['psramMin'], result['psramLargest']), (1261708, 597808))
        self.assertEqual(result['heaps'][1]['psramMin'], 1261708)
        self.args.min_psram = 1024 * 1024
        self.assertTrue(loop.telemetry(self.args, session, 'boot', report)['ok'])
        self.args.device, self.args.min_psram = 'x3', 1536 * 1024
        (out / 'heaps/peak.json').write_text(json.dumps({'heaps': [
            {'caps': ['INTERNAL'], 'infoMinFree': 56084, 'largest': 31732}]}))
        (out / 'heaps/early.json').write_text(json.dumps({'heaps': [
            {'caps': ['INTERNAL'], 'infoMinFree': 56084, 'largest': 31732}]}))
        self.assertTrue(loop.telemetry(self.args, session, 'boot', report)['ok'])


if __name__ == '__main__':
    unittest.main()
