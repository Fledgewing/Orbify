#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Regression checks for the release oracle and emulator-only boundary."""
import subprocess
import sys
sys.dont_write_bytecode = True
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET
from unittest.mock import patch, Mock
from release import assert_clean, assert_no_pauses, Release, SCENARIOS
from run import Emulator
from snapshot import is_avd, wait_stopped

class ReleaseTest(unittest.TestCase):
    def test_snapshot_waits_for_qemu_to_close_its_files(self):
        with patch('snapshot.running',side_effect=[True,True,False]) as running,patch('time.sleep'):
            wait_stopped('booksync-release')
        self.assertEqual(3,running.call_count)
        self.assertTrue(is_avd(['/sdk/qemu-system-x86_64','-avd','booksync-release'],'booksync-release'))
        self.assertFalse(is_avd(['/sdk/qemu-system-x86_64','-avd','another-avd'],'booksync-release'))
        self.assertFalse(is_avd(['python3','-avd','booksync-release'],'booksync-release'))

    def test_boot_ready_waits_for_android_services_after_the_property(self):
        device=object.__new__(Emulator)
        device.shell=Mock(side_effect=['1','Service input: not found',
            '1','Service input: found','package:/system/framework/framework-res.apk','1'])
        with patch('time.sleep'): device.wait_services()
        self.assertEqual(6,device.shell.call_count)

    def test_departure_waits_for_the_initial_asynchronous_announcement(self):
        run=object.__new__(Release)
        run.call=Mock();run.logs=Mock(return_value='')
        run.status=Mock(side_effect=[{'run':'old','starts':0},
            {'run':'new','running':True,'starts':0},
            {'run':'new','running':True,'starts':1}])
        with patch('time.sleep'):
            self.assertEqual(1,run.start()['starts'])
        self.assertEqual(3,run.status.call_count)
        run.call.assert_called_once_with('ReleaseE2e.full();return true')

    def test_a_pause_cannot_be_hidden_by_a_later_done(self):
        for line in ('bulk: paused (incomplete coverage)',"mirror: Refresh paused: can't reach your server"):
            with self.subTest(line=line),self.assertRaisesRegex(AssertionError,'paused retry'):
                assert_no_pauses(line+'\nbulk: finish result=finished')
        assert_no_pauses('bulk: finish result=finished')

    def test_native_shell_tolerates_non_utf8_stale_driver_output(self):
        device=object.__new__(Emulator)
        with patch.object(device,'adb',return_value=b'OK old\nFull refresh \xb7 15%'):
            self.assertTrue(device.shell('cat','stale').startswith('OK old'))

    def test_both_process_lock_spellings_fail(self):
        for line in ('E SQLiteLog: (5) database is locked', 'OrbitAndroid: SQLITE_BUSY',
                     'SQLiteDatabaseLockedException', 'sqlite: database locked'):
            with self.subTest(line=line),self.assertRaisesRegex(AssertionError,'SQLITE_BUSY'):
                assert_clean(line)
        assert_clean('bulk: finish result=finished\nFull refresh done')

    def test_http_exception_is_debug_only_and_limited_to_loopback(self):
        root=Path(__file__).resolve().parents[3]/'android/companion/app/src'
        policy=ET.parse(root/'debug/res/xml/emulator_network_security.xml').getroot()
        self.assertEqual('false',policy.find('base-config').get('cleartextTrafficPermitted'))
        self.assertEqual({'localhost','127.0.0.1'},{d.text for d in policy.findall('domain-config/domain')})
        self.assertTrue(all(d.get('includeSubdomains')=='false' for d in policy.findall('domain-config/domain')))
        self.assertNotIn('networkSecurityConfig',(root/'main/AndroidManifest.xml').read_text())

    def test_release_tag_selects_every_required_scenario(self):
        self.assertEqual({'full-refresh-contention','resume','leave-return','network-drop'},set(SCENARIOS))
        self.assertTrue(all('release' in tags for tags in SCENARIOS.values()))

    def test_physical_serial_never_reaches_adb(self):
        with patch('subprocess.check_output') as adb:
            for serial in ('usb-reader','', '127.0.0.1:5555','emulator-5554;anything'):
                with self.assertRaises(ValueError):Emulator(serial)
            adb.assert_not_called()

    def test_qemu_is_required_before_any_mutation(self):
        with patch('subprocess.check_output',return_value=b'0\n') as adb:
            with self.assertRaises(ValueError):Emulator('emulator-5554')
            self.assertEqual(1,adb.call_count)
            self.assertEqual(['adb','-s','emulator-5554','shell','getprop','ro.kernel.qemu'],adb.call_args.args[0])

if __name__=='__main__':unittest.main()
