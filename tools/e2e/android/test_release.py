#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Regression checks for the release oracle and emulator-only boundary."""
import subprocess
import sys
sys.dont_write_bytecode = True
import unittest
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET
from unittest.mock import patch, Mock
from release import assert_clean, assert_no_pauses, Release, SCENARIOS, refresh_delays, finish_reader_setup
from run import Emulator, PACKAGE
from snapshot import is_avd, wait_stopped
from patch_emulator import patch as patch_emulator, NEEDLE, REPLACEMENT, HELPER

class ReleaseTest(unittest.TestCase):
    def test_large_catalog_delay_preserves_contention_without_delaying_memberships(self):
        import re
        rules, measured_ms=refresh_delays(True)
        pattern=re.compile(rules[0]["match"]["path"])
        self.assertTrue(pattern.search("/api/v1/koreader/plugin/catalog/manifest"))
        for path in ("/api/v1/koreader/plugin/catalog/books/1/thumbnail",
                     "/api/v1/koreader/plugin/catalog/collections/1/books",
                     "/api/v1/koreader/plugin/catalog/books"):
            self.assertIsNone(pattern.search(path))
        self.assertGreaterEqual(51*measured_ms,120000)
        ordinary, ordinary_ms=refresh_delays(False)
        self.assertEqual(1800,ordinary_ms)
        self.assertTrue(re.search(ordinary[0]["match"]["path"],"/api/v1/koreader/plugin/catalog/books"))

    def test_only_large_catalog_scales_refresh_setup_deadlines(self):
        run=object.__new__(Release);run.large_catalog=False
        for ordinary in (120,180,240): self.assertEqual(ordinary,run.refresh_timeout(ordinary))
        run.large_catalog=True
        for ordinary in (120,180,240): self.assertEqual(900,run.refresh_timeout(ordinary))

    def test_restarted_native_driver_retires_responsiveness_lifetime(self):
        run=object.__new__(Release);run.device=Mock();run.call=Mock()
        run.responsiveness_attached=True;run.responsiveness_catalog_ready=True
        run.attach()
        self.assertFalse(run.responsiveness_attached)
        self.assertFalse(run.responsiveness_catalog_ready)
        run.device.push.assert_called_once()
        run.call.assert_called_once()

    def test_owned_cold_launch_is_not_force_stopped_after_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory);owned=source/'android/koreader/orbit.koplugin/ko/library.lua'
            owned.parent.mkdir(parents=True);owned.write_text('-- owned')
            device=Mock()
            device.shell('am','start','-n','org.koreader.launcher/.MainActivity')
            finish_reader_setup(device,source,source/'upstream')
            device.shell.assert_called_once_with('am','start','-n','org.koreader.launcher/.MainActivity')
            device.push.assert_not_called()

    def test_legacy_connector_install_stays_between_stop_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory);device=Mock()
            finish_reader_setup(device,source,source/'upstream')
            self.assertEqual([('am','force-stop','org.koreader.launcher'),
                              ('am','start','-n','org.koreader.launcher/.MainActivity')],
                             [call.args for call in device.shell.call_args_list])
            device.push.assert_called_once_with(source/'upstream/koreader-plugin/bookorbit.koplugin','/sdcard/koreader/plugins/')

    def test_pinned_action_wait_checks_services_before_unlocking(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'lib').mkdir()
            script=root/'lib/emulator-manager.js'
            script.write_text(NEEDLE+' console.log("booted"); }')
            patch_emulator(root)
            patched=script.read_text()
            self.assertIn(REPLACEMENT,patched)
            for command in ('ro.kernel.qemu','service check input','package path android','settings get global boot_count'):
                self.assertIn(command,patched)
            with self.assertRaisesRegex(ValueError,'review'): patch_emulator(root)

    def test_action_readiness_probe_rejects_stale_property_and_physical_target(self):
        script=r"""
        const vm=require('node:vm'),assert=require('node:assert/strict'),fs=require('node:fs');
        let replies=[],commands=[];
        const context={console:{log:()=>{}},
          __awaiter:(_t,_a,_p,create)=>new Promise((resolve,reject)=>{
            const gen=create();const step=value=>{let r;try{r=gen.next(value)}catch(e){reject(e);return}
              if(r.done)resolve(r.value);else Promise.resolve(r.value).then(step,reject)};step();}),
          exec:{exec:async(command,_args,options)=>{commands.push(command);
            options.listeners.stdout(Buffer.from(replies.shift()));}}
        };
        vm.runInNewContext(fs.readFileSync(0,'utf8')+';globalThis.probe=bookSyncServicesReady',context);
        (async()=>{
          replies=['0'];assert.equal(await context.probe(5554),false);assert.equal(commands.length,1);
          commands=[];replies=['1','Service input: not found'];assert.equal(await context.probe(5554),false);
          commands=[];replies=['1','Service input: found','package:/system/framework/framework-res.apk','1'];
          assert.equal(await context.probe(5554),true);assert.equal(commands.length,4);
          assert(commands.every(c=>c.startsWith('adb -s emulator-5554 shell ')));
          commands=[];replies=['1','Service input: found','package:/system/framework/framework-res.apk','null'];
          assert.equal(await context.probe(5554),true);
        })().catch(error=>{console.error(error);process.exitCode=1});
        """
        subprocess.run(['node','-e',script],input=HELPER,text=True,check=True,capture_output=True)

    def test_stalled_snapshot_reboots_once_only_after_qemu_verification(self):
        script=r"""
        const vm=require('node:vm'),assert=require('node:assert/strict'),fs=require('node:fs');
        let now=0,qemu='1',ready=false,commands=[];
        const context={Date:{now:()=>now},console:{log:()=>{}},
          __awaiter:(_t,_a,_p,create)=>new Promise((resolve,reject)=>{
            const gen=create();const step=value=>{let r;try{r=gen.next(value)}catch(e){reject(e);return}
              if(r.done)resolve(r.value);else Promise.resolve(r.value).then(step,reject)};step();}),
          exec:{exec:async(command,_args,options)=>{commands.push(command);
            if(command.endsWith(' reboot'))return;
            const reply=command.endsWith('ro.kernel.qemu')?qemu:
              command.includes('service check input')?'Service input: '+(ready?'found':'not found'):
              command.includes('package path')?'package:/system/framework/framework-res.apk':'null';
            options.listeners.stdout(Buffer.from(reply));}}
        };
        vm.runInNewContext(fs.readFileSync(0,'utf8')+';globalThis.probe=bookSyncServicesReady',context);
        (async()=>{
          assert.equal(await context.probe(5554),false);
          now=31000;qemu='0';assert.equal(await context.probe(5554),false);
          assert.equal(commands.filter(c=>c.endsWith(' reboot')).length,0);
          qemu='1';assert.equal(await context.probe(5554),false);
          now=62000;assert.equal(await context.probe(5554),false);
          assert.deepEqual(commands.filter(c=>c.endsWith(' reboot')),['adb -s emulator-5554 reboot']);
          ready=true;assert.equal(await context.probe(5554),true);
        })().catch(error=>{console.error(error);process.exitCode=1});
        """
        subprocess.run(['node','-e',script],input=HELPER,text=True,check=True,capture_output=True)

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

    def test_force_stop_accepts_a_replacement_but_requires_the_original_to_die(self):
        run=object.__new__(Release);run.device=Mock()
        for after in ('', '4100'):
            run.device.shell=Mock(side_effect=['2100', '', after])
            run.stop_companion()
            self.assertEqual(3,run.device.shell.call_count)
            self.assertEqual(('am','force-stop',PACKAGE),run.device.shell.call_args_list[1].args)
        run.device.shell=Mock(side_effect=['2100','', '2100'])
        with self.assertRaisesRegex(AssertionError,'original companion survived'):
            run.stop_companion(timeout=0)

    def test_force_stop_waits_for_exit_without_replaying_the_kill(self):
        run=object.__new__(Release);run.device=Mock()
        run.device.shell.side_effect=['2100','', '2100', '4100']
        with patch('time.sleep') as sleep:
            run.stop_companion()
        sleep.assert_called_once_with(.1)
        self.assertEqual(1,sum(call.args==('am','force-stop',PACKAGE) for call in run.device.shell.call_args_list))

    def test_departure_waits_for_the_initial_asynchronous_announcement(self):
        run=object.__new__(Release)
        run.app_pids=set()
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
                assert_clean('11-29 12:34:56.789  2100  2101 E OrbitAndroid: '+line, {2100})
        assert_clean('11-29 12:34:56.789 2100 2101 I OrbitAndroid: bulk: finish result=finished', {2100})

    def test_system_media_provider_lock_is_ignored(self):
        assert_clean('11-29 12:34:56.789  1100  2100 W MediaProvider: '
                     'android.database.sqlite.SQLiteDatabaseLockedException: database is locked', {2100})

    def test_companion_restart_and_subprocess_locks_are_caught(self):
        with tempfile.TemporaryDirectory() as directory:
            device=Mock()
            device.shell.side_effect=[
                f'PID NAME\n1100 com.android.providers.media.module\n2100 {PACKAGE}\n'
                f'2101 {PACKAGE}:worker\n3100 {PACKAGE}.other',
                f'PID NAME\n1100 com.android.providers.media.module\n4100 {PACKAGE}\n',
                'PID NAME\n1100 com.android.providers.media.module\n']
            run=Release(device,Path(directory))
            try:
                run.track_apps()
                self.assertEqual({2100,2101},run.app_pids)
                run.track_apps()
                run.track_apps()
                self.assertEqual({2100,2101,4100},run.app_pids)
                for pid in (2100,2101,4100):
                    with self.subTest(pid=pid),self.assertRaisesRegex(AssertionError,'SQLITE_BUSY'):
                        assert_clean(f'11-29 12:34:56.789 {pid} 5000 E SQLiteLog: SQLITE_BUSY', run.app_pids)
                assert_clean('11-29 12:34:56.789 3100 2100 E SQLiteLog: SQLITE_BUSY', run.app_pids)
                for call in device.shell.call_args_list:
                    self.assertEqual(('ps','-A','-o','PID,NAME'),call.args)
            finally:
                run.events.close()

    def test_native_crash_log_lock_remains_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory);(out/'logcat.txt').write_text('')
            device=Mock()
            device.shell.side_effect=[f'PID NAME\n2100 {PACKAGE}', 'sqlite: database locked']
            run=Release(device,out)
            try:
                with self.assertRaisesRegex(AssertionError,'SQLITE_BUSY'):
                    run.logs()
            finally:
                run.events.close()

    def test_koreader_restart_and_subprocess_locks_are_caught(self):
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)
            log='11-29 12:34:56.789 1100 2100 W MediaProvider: database is locked\n'
            (out/'logcat.txt').write_text(log)
            device=Mock()
            device.shell.side_effect=[
                f'PID NAME\n2100 {PACKAGE}\n2200 org.koreader.launcher\n'
                '2201 org.koreader.launcher:worker\n3100 org.koreader.launcher.other', '',
                f'PID NAME\n2100 {PACKAGE}\n4200 org.koreader.launcher', '']
            run=Release(device,out)
            try:
                assert_clean(run.logs(),run.app_pids)
                self.assertEqual({2100,2200,2201},run.app_pids)
                assert_clean(run.logs(),run.app_pids)
                self.assertEqual({2100,2200,2201,4200},run.app_pids)
                for pid in (2200,2201,4200):
                    with self.subTest(pid=pid),self.assertRaisesRegex(AssertionError,'SQLITE_BUSY'):
                        assert_clean(log+f'11-29 12:34:56.789 {pid} 5000 E SQLiteLog: database is locked',run.app_pids)
                assert_clean('11-29 12:34:56.789 3100 2200 E SQLiteLog: SQLITE_BUSY',run.app_pids)
            finally:
                run.events.close()

    def test_http_exception_is_debug_only_and_limited_to_loopback(self):
        root=Path(__file__).resolve().parents[3]/'android/companion/app/src'
        policy=ET.parse(root/'debug/res/xml/emulator_network_security.xml').getroot()
        self.assertEqual('false',policy.find('base-config').get('cleartextTrafficPermitted'))
        self.assertEqual({'localhost','127.0.0.1'},{d.text for d in policy.findall('domain-config/domain')})
        self.assertTrue(all(d.get('includeSubdomains')=='false' for d in policy.findall('domain-config/domain')))
        self.assertNotIn('networkSecurityConfig',(root/'main/AndroidManifest.xml').read_text())

    def test_release_tag_selects_every_required_scenario(self):
        self.assertEqual({'sign-in-touch','sign-in','full-refresh-contention','stored-search','resume','leave-return','network-drop','legacy-upgrade',
            'ui-home','ui-all','ui-authors','ui-series','ui-collections','ui-search','ui-details','ui-idle',
            'catalog-full-performance','catalog-unchanged-performance'},set(SCENARIOS))
        self.assertTrue(all('release' in tags for tags in SCENARIOS.values()))

    def test_account_touch_uses_android_input_and_only_observes_the_native_control(self):
        run=object.__new__(Release);run.device=Mock()
        run.call=Mock(return_value='123,456')
        run.tap_account('done',editor=True)
        run.device.shell.assert_called_once_with('input','tap','123','456')
        code=run.call.call_args.args[0]
        self.assertIn('b.dimen',code)
        self.assertIn('k:isVisible() and top()==k',code)
        for bypass in ('callback','onKitTap','handleEvent','enter_callback'):
            self.assertNotIn(bypass,code)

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
