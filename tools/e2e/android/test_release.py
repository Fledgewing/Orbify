#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Regression checks for the release oracle and emulator-only boundary."""
import json
import shutil
import subprocess
import sys
sys.dont_write_bytecode = True
import unittest
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET
from unittest.mock import patch, Mock
from release import assert_clean, assert_no_pauses, Release, SCENARIOS, refresh_delays, finish_reader_setup, safe_error, redact_evidence
from run import Emulator, PACKAGE
from snapshot import is_avd, wait_stopped
from patch_emulator import patch as patch_emulator, NEEDLE, REPLACEMENT, HELPER
import parity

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

    def test_uploaded_evidence_redacts_fields_without_renaming_scenarios(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'results.json').write_text(json.dumps({'scenario':'reader-restart',
                'account':{'username':'synthetic-user','server':'https://example.test/private','device_id':'private-id'},
                'error':'synthetic-password'}))
            (root/'logcat.txt').write_text('as synthetic-user https://example.test/private emulator-5554 synthetic-password')
            with patch.dict('release.kit.ENV',{'E2E_USER':'synthetic-user','E2E_PASSWORD':'synthetic-password'},clear=True):
                redact_evidence(root)
            data=json.loads((root/'results.json').read_text())
            self.assertEqual('reader-restart',data['scenario'])
            for path in root.iterdir():
                for secret in ('synthetic-user','synthetic-password','example.test','private-id','emulator-5554'):
                    self.assertNotIn(secret,path.read_text())

    def test_subprocess_errors_never_echo_typed_fields_or_target(self):
        error=subprocess.CalledProcessError(1,['adb','-s','synthetic-target','shell','input','text','private-field'])
        for private in ('private-field','synthetic-target','input'):
            self.assertNotIn(private,safe_error(error))
        self.assertNotIn('example.test',safe_error(RuntimeError('failed at https://example.test/private')))
        named=safe_error(subprocess.CalledProcessError(1,['adb','-s','synthetic-target','shell','fallocate','-l','9','/private/path']))
        self.assertIn('at fallocate',named)
        for private in ('synthetic-target','/private/path'):self.assertNotIn(private,named)
        self.assertNotIn(' at ',safe_error(subprocess.CalledProcessError(1,['adb','-s','synthetic-target','shell','private-tool'])))

    def test_closing_the_reader_returns_home_in_the_same_command(self):
        # open_reader closes Home; a reader closed with nothing beneath exits KOReader and the
        # next driver call never answers (position-decline teardown, run 48417850688).
        import re
        from pathlib import Path
        source=Path(parity.__file__).read_text()
        commands=[c for c in re.findall(r"'([^'\n]*onClose\(\)[^'\n]*)'",source) if 'u:onClose()' in c or 'liveUI():onClose()' in c]
        self.assertTrue(commands)
        for command in commands:
            self.assertTrue('ReleaseE2e.home()' in command or 'HomeHost.show()' in command,command)

    def test_touch_uses_painted_bounds_and_android_input(self):
        run=Mock()
        run.call.side_effect=['{"x":123,"y":456,"input":7}','ready']
        parity.tap(run,id='done')
        run.device.shell.assert_called_once_with('input','tap','123','456')
        self.assertEqual('return ReleaseE2e.control("done",nil)',run.call.call_args_list[0].args[0])
        # The next assertion runs only after KOReader dispatched this tap.
        self.assertEqual('return ReleaseE2e.settled(7)',run.call.call_args_list[1].args[0])

    def test_touch_waits_for_geometry_and_injects_only_one_event(self):
        run=Mock()
        run.call.side_effect=[RuntimeError('missing painted control'),'{"x":123,"y":456,"input":0}','pending','ready']
        with patch('time.sleep'):parity.tap(run,id='done')
        self.assertEqual(4,run.call.call_count)
        run.device.shell.assert_called_once_with('input','tap','123','456')
        run.call.side_effect=RuntimeError('ambiguous painted control')
        with self.assertRaisesRegex(RuntimeError,'ambiguous'):parity.tap(run,id='done')

    def test_book_tap_waits_through_the_reader_load_gap_with_one_tap(self):
        run=Mock()
        run.call.side_effect=['{"x":12,"y":34,"input":5}',RuntimeError('2-booksync-e2e.lua:34: plugin not loaded'),'pending','ready','ready']
        with patch('time.sleep'):parity.tap_open_book(run,'Standalone 100','book card tap did not open EPUB')
        run.device.shell.assert_called_once_with('input','tap','12','34')
        self.assertEqual('return ReleaseE2e.settled(5)',run.call.call_args_list[-1].args[0])
        self.assertIn('plugin==R.orbit',run.call.call_args_list[3].args[0])
        # The gap after the reader first looks ready is still loading, not a failure.
        run.call.reset_mock();run.device.shell.reset_mock()
        run.call.side_effect=['{"x":12,"y":34,"input":5}','ready',RuntimeError('2-booksync-e2e.lua:34: plugin not loaded'),'ready']
        with patch('time.sleep'):parity.tap_open_book(run,'Standalone 100','book card tap did not open EPUB')
        run.device.shell.assert_called_once_with('input','tap','12','34')
        run.call.side_effect=['{"x":12,"y":34,"input":5}',RuntimeError('broken renderer')]
        with self.assertRaisesRegex(RuntimeError,'broken renderer'):parity.tap_open_book(run,'Standalone 100','x')

    def test_undelivered_input_fails_instead_of_racing_the_next_assertion(self):
        run=Mock()
        run.call.side_effect=lambda code:'3' if code=='return ReleaseE2e.input.count' else 'pending'
        clock=iter(range(0,100,5))
        with patch('time.sleep'),patch('time.monotonic',lambda:next(clock)):
            with self.assertRaisesRegex(AssertionError,'KOReader did not receive the KEYCODE_BACK'):
                parity.key(run,'KEYCODE_BACK')
        run.device.shell.assert_called_once_with('input','keyevent','KEYCODE_BACK')

    def test_page_turn_uses_the_screen_forward_zone_once(self):
        run=Mock()
        run.call.side_effect=['{"w":1404,"h":1872}','4','ready']
        parity.turn_page(run)
        run.device.shell.assert_called_once_with('input','tap','1263','936')
        self.assertEqual('return ReleaseE2e.settled(4)',run.call.call_args_list[-1].args[0])

    def test_cached_file_shape_names_classes_not_values(self):
        record=(b'{["files"]={{["devicePath"]="/Private Shelf/Secret Title.epub",["fileHash"]="'+b'a'*32+
                b'",["format"]="EPUB"},{["devicePath"]="Shelf/x.pdf",["fileHash"]="short",["format"]="PDF"}},["title"]="Secret Title"}')
        shape=parity.file_shape(record)
        self.assertEqual({'format_fields':2,'formats':['epub','pdf'],'hashes':2,'valid_hashes':1,
                          'paths':['absolute','relative'],'path_count':2},shape)
        self.assertNotIn('Secret',json.dumps(shape))

    def test_unicode_control_labels_are_lua_51_source_not_json_escapes(self):
        run=Mock()
        run.call.side_effect=['{"x":123,"y":456,"input":0}','ready']
        parity.tap(run,text='⋯')
        self.assertEqual('return ReleaseE2e.control(nil,"⋯")',run.call.call_args_list[0].args[0])
        self.assertNotIn('\\u',run.call.call_args_list[0].args[0])

    def test_storage_fault_transport_keeps_commands_off_the_full_data_volume(self):
        device=object.__new__(Emulator)
        device.command_dir='/dev/booksync-e2e'
        device.push=Mock()
        device.shell=Mock(side_effect=['','OK aa\ntrue'])
        with patch('run.uuid.uuid4',return_value=Mock(hex='aa')):
            self.assertEqual('true',device.command('return true'))
        self.assertEqual('/dev/booksync-e2e/e2e-pending.lua',device.push.call_args.args[1])
        self.assertEqual([
            ('mv','/dev/booksync-e2e/e2e-pending.lua','/dev/booksync-e2e/e2e-command.lua'),
            ('cat','/dev/booksync-e2e/e2e-result')],
            [call.args for call in device.shell.call_args_list])

    def test_storage_fault_keeps_the_local_server_reachable_after_adb_root(self):
        # adb root and unroot restart adbd and drop adb reverse; later scenarios then
        # could not reach the local server. The fault restores every listed mapping.
        run=Mock()
        listing=b'synthetic-target tcp:4242 tcp:4242\nsynthetic-target tcp:5000 tcp:6000\n'
        run.device.adb.side_effect=lambda *a:listing if a==('reverse','--list') else b''
        qemu=iter(['0','1'])
        def shell(*a):
            return next(qemu) if a[0]=='getprop' else ''
        run.device.shell.side_effect=shell
        with self.assertRaisesRegex(AssertionError,'storage fault requires QEMU'):parity.storage_full(run)
        calls=[c.args for c in run.device.adb.call_args_list]
        root,unroot=calls.index(('root',)),calls.index(('unroot',))
        self.assertLess(calls.index(('reverse','--list')),root)
        mappings=[('reverse','tcp:4242','tcp:4242'),('reverse','tcp:5000','tcp:6000')]
        # Both adbd restarts (root, then unroot in cleanup) are followed by a restore.
        self.assertEqual(mappings,[c for c in calls[root:unroot] if c[0]=='reverse'])
        self.assertEqual(mappings,[c for c in calls[unroot:] if c[0]=='reverse'])
        self.assertNotIn('synthetic-target',repr(calls[root:]))

    def test_setup_scroll_uses_the_observed_viewport_instead_of_androids_edge(self):
        from setup_flow import Walk
        with tempfile.TemporaryDirectory() as directory:
            device=Mock();walk=Walk(device,Path(directory))
            tree=ET.fromstring('<hierarchy><node scrollable="true" bounds="[100,100][1100,1700]" /></hierarchy>')
            self.assertTrue(walk.scroll(tree=tree))
            device.shell.assert_called_once_with('input','swipe','600','1380','600','420','350')

    def test_row_action_brings_a_row_cut_by_the_fold_into_view(self):
        # Regression (fresh-setup-install): a label on the viewport's bottom edge left its
        # Install button off screen, which uiautomator omits, so the row read as action-less.
        # A flick to reveal it flung the label off the top (parity run 48573974537), so the
        # fake flings 1.5x any fast drag.
        from setup_flow import Walk
        state={'offset':0};taps=[];drags=[]
        def visible(top,bottom):return bottom>211 and top<1280
        def xml():
            top=1022-state['offset'];row=f'[38,{max(211,top)}][602,{min(1280,top+361)}]'
            label=f'<node text="Screen lock" enabled="true" package="{PACKAGE}" bounds="[128,{max(211,top)}][432,{min(1280,top+53)}]" />' if visible(top,top+53) else ''
            button=f'<node text="Allow" clickable="true" enabled="true" package="{PACKAGE}" bounds="[453,{top+250}][591,{top+355}]" />' if visible(top+250,top+355) else ''
            inner=f'<node package="{PACKAGE}" bounds="{row}"><node package="{PACKAGE}" bounds="{row}">{label}</node>{button}</node>' if visible(top,top+361) else ''
            return f'<hierarchy><node scrollable="true" package="{PACKAGE}" bounds="[0,211][640,1280]">{inner}</node></hierarchy>'
        def shell(*args):
            if args[:2]==('input','swipe'):
                distance=int(args[3])-int(args[5]);fast=abs(distance)*3>int(args[6])
                drags.append(distance)
                if distance>0:state['offset']+=int(distance*(1.5 if fast else 1))
            elif args[:2]==('input','tap'):taps.append((int(args[2]),int(args[3])))
            elif args[:2]==('dumpsys','window'):return f'  mCurrentFocus=Window{{1 u0 {PACKAGE}/{PACKAGE}.SetupActivity}}'
            return ''
        with tempfile.TemporaryDirectory() as directory:
            device=Mock();device.shell.side_effect=shell;device.adb.side_effect=lambda *a:xml()
            walk=Walk(device,Path(directory),record_native=False)
            self.assertTrue(walk.row_action('Screen lock'))
        self.assertEqual('Allow',walk.last_action)
        self.assertEqual([1022-211-106],[d for d in drags if d>0])
        self.assertEqual(1,len(taps))

    def test_android_11_battery_for_another_app_is_set_from_its_app_info(self):
        # API 30 has no battery page Settings opens for another app, so BookSync opens App info.
        from setup_flow import Walk
        dont='Don\u2019t optimize'
        screens=[['App info','KOReader','Advanced'],['App info','KOReader','Battery'],['Battery usage','Battery optimization'],
            # The filter, then BookSync's row (already allowed) whose summary repeats the filter's label.
            ['Battery optimization','Not optimized','BookSync Companion','Not optimized'],['Not optimized','All apps'],['All apps','Calendar','KOReader'],
            ['KOReader','Optimize',dont,'Cancel','Done'],['All apps','KOReader','Not optimized'],
            ['BookSync Companion','Optimize',dont,'Cancel','Done']]
        state={'screen':0,'backs':0};taps=[]
        def xml():
            nodes=''.join(f'<node text="{t}" enabled="true" bounds="[0,{i*100}][100,{i*100+50}]" />' for i,t in enumerate(screens[state['screen']]))
            return f'<hierarchy>{nodes}</hierarchy>'
        def shell(*args):
            if args[:2]==('input','tap'):
                index=int(args[3])//100;label=screens[state['screen']][index];taps.append(label)
                if state['screen']==3 and index==3:state['screen']=len(screens)-1
                elif label!=dont:state['screen']+=1
            elif args[:2]==('input','keyevent'):state['backs']+=1
            elif args[:2]==('dumpsys','window'):
                return f'  mCurrentFocus=Window{{1 u0 {PACKAGE}/{PACKAGE}.SetupActivity}}' if state['backs']>=3 else '  mCurrentFocus=Window{1 u0 com.android.settings/com.android.settings.SubSettings}'
            return ''
        with tempfile.TemporaryDirectory() as directory,patch('setup_flow.time.sleep'):
            device=Mock();device.shell.side_effect=shell;device.adb.side_effect=lambda *a:xml()
            walk=Walk(device,Path(directory),record_native=False)
            walk.optimize_from_app_info('KOReader')
            self.assertEqual(['Advanced','Battery','Battery optimization','Not optimized','All apps','KOReader',dont,'Done'],taps)
            self.assertEqual(3,state['backs']);self.assertEqual('Setup',walk.sample())

    def test_every_case_runs_once_and_failure_stays_fatal(self):
        run=object.__new__(Release)
        run.rows=[];run.delays=[{'ms':1800}];run.proxy=Mock()
        run.run=Mock(side_effect=[AssertionError('product failed'),None,None])
        cases={name:{'release'} for name in ('full-refresh-contention','home-touch','signout-touch')}
        with patch('release.SCENARIOS',cases),self.assertRaisesRegex(AssertionError,'scenarios failed'):
            run.run_all()
        self.assertEqual(list(cases),[c.args[0] for c in run.run.call_args_list])

    def test_failure_context_keeps_the_original_verdict_and_only_small_state(self):
        with tempfile.TemporaryDirectory() as directory:
            run=Release(Mock(),Path(directory))
            run.status=Mock(return_value={'finishes':0})
            run.call=Mock(return_value='{"settings":"settings-reading","reader":false,"sync_safe":false}')
            try:
                with patch.dict(parity.SCENARIOS,{'home-touch':Mock(side_effect=AssertionError('destination failed'))}):
                    with self.assertRaisesRegex(AssertionError,'destination failed'):run.run('home-touch')
                row=run.rows[0]
                self.assertEqual('FAIL',row['verdict'])
                self.assertEqual('destination failed',row['error'])
                self.assertEqual({'settings':'settings-reading','reader':False,'sync_safe':False},row['context'])
                self.assertNotIn('document.file',run.call.call_args.args[0])
            finally:
                run.events.close()

    def test_fresh_install_does_not_require_a_surviving_reader_owner(self):
        with tempfile.TemporaryDirectory() as directory:
            run=Release(Mock(),Path(directory));run.status=Mock(side_effect=RuntimeError('retired owner'))
            run.logs=Mock(return_value='')
            try:
                with patch.dict(parity.SCENARIOS,{'fresh-setup-install':Mock()}):run.run('fresh-setup-install')
                run.status.assert_not_called()
                self.assertEqual('PASS',run.rows[0]['verdict'])
            finally:run.events.close()

    def test_missing_owner_cleanup_restarts_once_without_replaying_the_failed_case(self):
        run=object.__new__(Release)
        run.rows=[{'scenario':'home-touch','verdict':'FAIL'}]
        run.delays=[{'ms':150}];run.proxy=Mock();run.device=Mock();run.call=Mock()
        run.device.wait_driver.side_effect=[TimeoutError('retired owner'),None]
        run.run=Mock(side_effect=AssertionError('original failure'));run.track_apps=Mock();run.attach=Mock()
        with patch('release.SCENARIOS',{'home-touch':{'release'}}):
            with self.assertRaisesRegex(AssertionError,'scenarios failed'):run.run_all()
        run.run.assert_called_once_with('home-touch');run.attach.assert_called_once()
        self.assertEqual(1,sum(c.args==('am','force-stop','org.koreader.launcher') for c in run.device.shell.call_args_list))
        self.assertEqual('FAIL',run.rows[0]['verdict'])

    def test_status_failure_is_recorded_even_before_scenario_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            run=Release(Mock(),Path(directory))
            run.status=Mock(side_effect=RuntimeError('reader crashed'))
            try:
                with self.assertRaisesRegex(RuntimeError,'reader crashed'):run.run('home-touch')
                self.assertEqual([('home-touch','FAIL')],[(r['scenario'],r['verdict']) for r in run.rows])
                self.assertIn('reader crashed',(Path(directory)/'results.json').read_text())
            finally:
                run.events.close()

    def test_stage_zero_fixture_exit_is_a_recorded_case_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            run=Release(Mock(),Path(directory))
            run.status=Mock(return_value={'finishes':0})
            try:
                with patch.dict(parity.SCENARIOS,{'home-touch':Mock(side_effect=SystemExit('fixture failed'))}):
                    with self.assertRaisesRegex(RuntimeError,'fixture failed'):run.run('home-touch')
                self.assertEqual('FAIL',run.rows[0]['verdict'])
            finally:
                run.events.close()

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
        self.assertTrue({'sign-in-touch','sign-in','sign-in-errors-touch','stored-search','legacy-upgrade',
            'full-refresh-contention','resume','leave-return','network-drop',
            'ui-home','ui-all','ui-authors','ui-series','ui-collections','ui-search','ui-details','ui-idle',
            'catalog-full-performance','catalog-unchanged-performance',
            'connect-library','normal-refresh','cache-first','offline-library','home-touch',
            'settings-touch','update-channels','reader-restart','refresh-reading','signout-touch'} <= set(SCENARIOS))
        import catalog_performance
        # The legacy installs still follow every parity case; the refresh performance
        # gates keep their place after the responsiveness cases, as on the base.
        self.assertEqual(['legacy-upgrade','legacy-sign-in'],[n for n,t in SCENARIOS.items() if t=={'release'} and not n.startswith('ui-') and n not in catalog_performance.SCENARIOS][-2:])
        names=list(SCENARIOS)
        self.assertTrue(all(names.index(n)>names.index('ui-idle') for n in catalog_performance.SCENARIOS))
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

class GroupTest(unittest.TestCase):
    def test_groups_split_parity_from_core_and_cover_every_release_case(self):
        import parity
        from release import GROUPS, SCENARIOS
        self.assertEqual(set(SCENARIOS), set(GROUPS))
        self.assertEqual({n for n,g in GROUPS.items() if g=='parity'}, set(parity.SCENARIOS))
        self.assertTrue({'sign-in','full-refresh-contention','legacy-upgrade','legacy-sign-in',
            'catalog-full-performance','catalog-unchanged-performance'} <= {n for n,g in GROUPS.items() if g=='core'})

    def test_group_filter_runs_only_that_group(self):
        from release import Release, GROUPS
        run=Release.__new__(Release);run.rows=[];run.delays=[{'ms':0}];run.proxy=Mock();run.group='parity'
        ran=[];run.run=lambda name:ran.append(name)
        run.run_all()
        self.assertTrue(ran);self.assertTrue(all(GROUPS[n]=='parity' for n in ran))

    def test_core_group_seeds_the_performance_catalog_once_before_its_first_case(self):
        import catalog_performance
        from release import Release
        with tempfile.TemporaryDirectory() as directory:
            run=Release.__new__(Release);run.rows=[];run.delays=[{'ms':0}];run.proxy=Mock();run.group='core'
            run.large_catalog=False;run.out=Path(directory);order=[]
            run.run=lambda name:order.append(name)
            seed=Mock(side_effect=lambda:order.append('seed') or {'books':10020})
            with patch('catalog_scale.seed',seed):run.run_all()
            seed.assert_called_once()
            first=min(order.index(n) for n in catalog_performance.SCENARIOS)
            self.assertEqual('seed',order[first-1])
            self.assertTrue((Path(directory)/'catalog-performance-shape.json').exists())

    def test_parity_group_never_seeds_the_performance_catalog(self):
        from release import Release
        run=Release.__new__(Release);run.rows=[];run.delays=[{'ms':0}];run.proxy=Mock();run.group='parity'
        run.large_catalog=False;run.run=lambda name:None
        with patch('catalog_scale.seed') as seed:run.run_all()
        seed.assert_not_called()


class LogcatCaptureTest(unittest.TestCase):
    def test_adbd_restart_resumes_without_losing_or_doubling_lines(self):
        import io, threading
        from release import LogcatCapture
        a='12-09 13:28:25.564  1  2 I A: one\n'; b='12-09 13:28:25.608  1  2 I A: adbd restarting\n'
        c='12-09 13:28:27.001  1  2 I A: after\n'
        streams=[[a,b],[b,c]];commands=[];done=threading.Event()
        def popen(cmd,**kw):
            commands.append(cmd)
            proc=Mock();lines=streams.pop(0) if streams else []
            if not streams and not lines: done.set()
            proc.stdout=iter(lines);proc.poll.return_value=0
            return proc
        log=io.StringIO()
        capture=LogcatCapture('emulator-5554',log,popen=popen,run=Mock())
        done.wait(5);capture.stop()
        self.assertEqual(a+b+c,log.getvalue())
        self.assertNotIn('-T',commands[0])
        self.assertEqual(['-T','12-09 13:28:25.608'],commands[1][-2:])


class ParityHarnessTest(unittest.TestCase):
    def test_home_swipe_stays_on_screen(self):
        import parity
        x1, y1, x2, y2, ms = map(int, parity.swipe_left(640, 1280))
        self.assertTrue(0 < x2 < x1 < 640 and 0 < y1 == y2 < 1280 and ms > 0)

    def test_opening_a_book_waits_through_the_reader_loading_gap(self):
        # Regression: copy-sleep-sync failed with "plugin not loaded" because open_reader's
        # readiness poll treated the reader's loading moment (no plugin owner yet) as a failure.
        import parity
        run = Mock()
        run.call = Mock(side_effect=['true', RuntimeError('driver.lua:34: plugin not loaded'), 'pending', 'ready'])
        with patch.object(parity, 'home'), patch('time.sleep'):
            parity.open_reader(run, '/storage/emulated/0/Books/x.epub')
        self.assertEqual(4, run.call.call_count)
        run.call = Mock(side_effect=['true', RuntimeError('driver.lua:40: broken renderer')])
        with patch.object(parity, 'home'), patch('time.sleep'):
            with self.assertRaisesRegex(RuntimeError, 'broken renderer'):
                parity.open_reader(run, '/storage/emulated/0/Books/x.epub')
        run.call = Mock(side_effect=['true'] + [RuntimeError('plugin not loaded')] * 3)
        with patch.object(parity, 'home'), patch('time.sleep'), patch('time.monotonic', side_effect=[0, 1, 2, 31]):
            with self.assertRaisesRegex(AssertionError, 'book did not open'):
                parity.open_reader(run, '/storage/emulated/0/Books/x.epub')

    def test_exception_event_keeps_only_companion_frames(self):
        import parity
        caught = ('Exception occurred: java.lang.IllegalArgumentException (to be caught at: '
                  'net.fledgewing.orbitcompanion.AdapterWorker.catalogAction(), line=88 bci=12)'
                  '"thread=worker-1", net.fledgewing.orbitcompanion.CatalogWorkflow.load(), line=41 bci=30')
        event = parity.exception_event(caught)
        self.assertIn('IllegalArgumentException', event)
        self.assertIn('CatalogWorkflow.load:41', event)
        self.assertNotIn('worker-1', event)
        other = ('Exception occurred: java.io.IOException (to be caught at: android.os.Foo.bar(), line=1 bci=2)'
                 '"thread=main", android.os.Baz.qux(), line=3 bci=4')
        self.assertIsNone(parity.exception_event(other))
        self.assertIsNone(parity.exception_event('Set all java.lang.Throwable'))

    @unittest.skipUnless(shutil.which('java'), 'needs a JDK')
    def test_exception_trace_never_stops_the_traced_vm(self):
        # Regression: jdb's suspend-all catch parked the companion's bulk worker at a
        # caught throw for the rest of the parity run. The watcher must record the
        # throw while the traced VM keeps running.
        import socket, time
        with tempfile.TemporaryDirectory() as d:
            src = Path(d)/'Spin.java'; ticks = Path(d)/'ticks'
            src.write_text('package net.fledgewing.orbitcompanion;\n'
                'public class Spin { public static void main(String[] a) throws Exception {\n'
                '  for (long n = 0;; n++) { try { if (n >= 0) throw new IllegalStateException(); } catch (IllegalStateException e) { }\n'
                # Replace the file atomically: a plain write truncates first, and a read in
                # that gap saw "" (0 ticks) and failed the check below.
                '    java.nio.file.Path t = java.nio.file.Path.of(a[0] + ".tmp"); java.nio.file.Files.writeString(t, Long.toString(n));\n'
                '    java.nio.file.Files.move(t, java.nio.file.Path.of(a[0]), java.nio.file.StandardCopyOption.REPLACE_EXISTING, java.nio.file.StandardCopyOption.ATOMIC_MOVE); Thread.sleep(20); } } }\n')
            with socket.socket() as s:
                s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
            target = subprocess.Popen(['java', f'-agentlib:jdwp=transport=dt_socket,server=y,suspend=n,address=127.0.0.1:{port}',
                str(src), str(ticks)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            trace = None
            try:
                for _ in range(200):
                    if ticks.exists(): break
                    time.sleep(0.05)
                trace = subprocess.Popen(['java', str(Path(parity.__file__).with_name('ExceptionTrace.java')), str(port)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                lines = []
                for line in trace.stdout:
                    lines.append(line)
                    if parity.exception_event(line): break
                event = next(filter(None, map(parity.exception_event, lines)), None)
                self.assertEqual('IllegalStateException at Spin.main:3 caught Spin.main:3', event)
                before = int(ticks.read_text() or 0); time.sleep(1)
                self.assertGreater(int(ticks.read_text() or 0), before + 10, 'traced VM stopped while the trace was attached')
                trace.stdin.write('exit\n'); trace.stdin.flush()
                self.assertEqual(0, trace.wait(15))
            finally:
                for p in (trace, target):
                    if p and p.poll() is None: p.kill(); p.wait()


class CatalogCalibrationTest(unittest.TestCase):
    """The catalog performance gates measure the product relative to the test server."""

    def setUp(self):
        import catalog_performance
        self.cp = catalog_performance

    FULL, UNCHANGED = 'catalog-full-performance', 'catalog-unchanged-performance'
    # (calibration ms, full s, unchanged s) from CI core runs of the 0.12.1 line.
    BASE = (31.5, 58.968, 43.536)  # e6794c96, run 48597556553
    MEASURED = [(38.7, 77.785, 48.997), (39.5, 71.848, 47.938), (32.7, 69.906, 47.826),
                (38.2, 70.963, 48.891), (54.6, 112.89, 77.787), (47.5, 98.16, 67.44),
                (62.2, 108.956, 80.698), (47.2, 98.271, 71.987), (31.4, 72.336, 49.646),
                (33.0, 61.42, 44.483), BASE, (57.3, 116.041, 88.873), (38.1, 77.319, 54.291),
                (28.0, 62.867, 45.87),  # 7042d608, which the ratio gate failed
                # #335 probe runs; each takes the lower of its two calibrations.
                (54.5, 123.683, 95.216),  # run 48757042053, which the unmargined model failed
                (42.2, 76.064, 57.787), (32.4, 67.347, 50.496), (64.2, 121.738, 92.797),
                (57.5, 120.06, 94.027), (43.8, 83.251, 64.302), (37.5, 79.6, 55.758),
                (38.0, 72.102, 54.11), (35.5, 79.519, 56.837), (34.9, 73.44, 50.547)]

    def test_every_measured_run_passes_both_gates(self):
        for calibration, full, unchanged in self.MEASURED:
            self.assertTrue(self.cp.gate(self.FULL, full, calibration)['pass'], (calibration, full))
            self.assertTrue(self.cp.gate(self.UNCHANGED, unchanged, calibration)['pass'], (calibration, unchanged))

    def test_a_run_twice_as_slow_as_base_fails_both_gates(self):
        calibration, full, unchanged = self.BASE
        for name, seconds in ((self.FULL, full), (self.UNCHANGED, unchanged)):
            verdict = self.cp.gate(name, seconds*2, calibration)
            self.assertFalse(verdict['pass'], verdict)
            self.assertGreater(verdict['raw_seconds'], verdict['budget_seconds'])

    def test_twice_as_slow_fails_on_a_slow_server_too(self):
        calibration, full, unchanged = 57.3, 116.041, 88.873
        self.assertFalse(self.cp.gate(self.FULL, full*2, calibration)['pass'])
        self.assertFalse(self.cp.gate(self.UNCHANGED, unchanged*2, calibration)['pass'])

    def test_the_device_part_does_not_shrink_with_a_fast_server(self):
        for name in (self.FULL, self.UNCHANGED):
            self.assertGreater(self.cp.budget_seconds(name, 0), 0)
            self.assertAlmostEqual(self.cp.budget_seconds(name, 30)-self.cp.budget_seconds(name, 20),
                                   self.cp.MARGIN*self.cp.SERVER_SECONDS_PER_MS[name]*10)

    def test_calibration_takes_the_median_of_the_fixed_sorted_pages(self):
        fetched = []
        durations = iter([0.2]*40 + [5.0] + [0.3]*25)
        now = [0.0]
        def tick():
            return now[0]
        def fetch(path):
            fetched.append(path)
            if len(fetched) > len(self.cp.CALIBRATION_ORDERS):
                now[0] += next(durations)
        result = self.cp.calibrate(fetch, clock=tick)
        timed = fetched[len(self.cp.CALIBRATION_ORDERS):]
        self.assertEqual(self.cp.calibration_paths()*2, timed)
        self.assertEqual(66, result['requests'])
        self.assertEqual(200.0, result['median_ms'])
        self.assertEqual(5000.0, result['max_ms'])
        self.assertTrue(all('sort=' in p and 'size=100' in p for p in fetched))

    def test_before_and_after_calibrations_are_pooled(self):
        # A fast window before the refresh no longer sets the whole budget.
        before = {'samples': [20.0]*66}
        after = {'samples': [40.0]*60 + [45.0]*6}
        result = self.cp.pooled(before, after)
        self.assertEqual(132, result['requests'])
        self.assertEqual(30.0, result['median_ms'])
        self.assertEqual(20.0, self.cp.pooled(before, None)['median_ms'])

    def test_results_record_calibration_raw_time_and_budget(self):
        verdict = self.cp.gate(self.UNCHANGED, 47.9, 31.5)
        self.assertEqual({'raw_seconds', 'calibration_ms', 'budget_seconds', 'pass'}, set(verdict))
        self.assertEqual(round(1.25*(3.0+1.6*31.5), 3), verdict['budget_seconds'])

if __name__=='__main__':unittest.main()
