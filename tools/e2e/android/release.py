#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stage 3: real companion + KOReader against the stage-0 kit, emulator only.

All scenarios carry the release tag. No scenario retries and no pixel assertions.
The existing run.py transport is the only ADB boundary.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

sys.dont_write_bytecode = True
from run import Emulator, PACKAGE, ROOT, setup
sys.path.insert(0, str(ROOT / 'tools/e2e'))
import kit
import bofault
import responsiveness
import parity
import catalog_performance

HARNESS_ROOT = ROOT

# Base contract cases (sign-in, Search, upgrade) keep their order. legacy-upgrade
# replaces the install with v0.11.4-rc.4, so it runs after every parity case;
# the responsiveness cases keep their place after it.
SCENARIOS = {name: {'release'} for name in (
    'sign-in-touch', 'sign-in', 'sign-in-errors-touch', 'full-refresh-contention', 'stored-search', 'resume',
    'leave-return', 'network-drop', *parity.SCENARIOS, 'legacy-upgrade', 'legacy-sign-in')}
SCENARIOS.update(responsiveness.SCENARIOS)
SCENARIOS.update(catalog_performance.SCENARIOS)
SCENARIOS['first-run'].add('pre-auth')
SCENARIOS['fresh-setup-install'].add('setup-fixture')
# Stage 3 runs as two emulator jobs so the whole set fits the job timeout:
# 'core' holds the ten-thousand-book responsiveness/contention gates and the
# catalog refresh performance gates, 'parity' the Xteink user-path parity cases
# on the ordinary catalog (prepare.py).
GROUPS = {name: 'parity' if name in parity.SCENARIOS else 'core' for name in SCENARIOS}
LOCK = re.compile(r'SQLITE_BUSY|database (?:is )?locked|SQLiteDatabaseLockedException', re.I)
APP_PACKAGES = (PACKAGE, 'org.koreader.launcher')
LOGCAT_TIME = re.compile(r'^(\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d+)\s')
THREADTIME = re.compile(r'^\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d+\s+(\d+)\s+\d+\s+[VDIWEF]\s+')


# 0.11.4 kept its catalog detail cache in settings.reader.lua: tens of thousands
# of ["key"] = { ... } entries, a bracket on every line (megabytes on a device).
LEGACY_DETAIL_CACHE='(function() local c={};for i=1,30000 do c["book-"..i]={title="t",description="d"} end;return c end)()'


def safe_error(error):
    # subprocess exceptions include their argv, which may contain typed fields.
    if isinstance(error, subprocess.CalledProcessError):
        # Name the step only from a fixed vocabulary; never echo an argument.
        argv=[str(x) for x in (error.cmd if isinstance(error.cmd,(list,tuple)) else [])]
        steps={'root','wait-for-device','pull','push','reverse','fallocate','stat','setenforce','getenforce',
               'rm','mkdir','chmod','run-as','am','dd','pm','getprop','test','sqlite3'}
        step=argv[argv.index('shell')+1] if 'shell' in argv and argv.index('shell')+1<len(argv) else argv[3] if len(argv)>3 else ''
        named=f' at {step}' if step in steps else ''
        return f'command failed{named} (exit {error.returncode}); inspect sanitized native evidence'
    if isinstance(error, subprocess.TimeoutExpired):
        return 'command deadline expired'
    return re.sub(r'https?://[^\s"\x27]+', '[address]', str(error))


def dump_companion_threads(run, name):
    """First failure only: the companion's Java thread stacks (ART format, no request data),
    so a silent worker shows where it waits. adb root drops reverse mappings; put them back."""
    device = run.device
    pids = run.companion_pids()
    if not pids:
        return
    reverses = [line.split()[1:3] for line in device.adb('reverse', '--list').decode().splitlines() if len(line.split()) >= 3]
    device.adb('root'); device.adb('wait-for-device')
    try:
        parity.restore_reverse(device, reverses)
        samples = []
        for n in range(3):  # Three samples 10 s apart: CPU deltas tell a spin from a wait.
            if n: time.sleep(10)
            samples.extend(device.shell('debuggerd', '-j', str(pid)) for pid in sorted(pids))
        text = '\n'.join(samples)
        (run.out/f'companion-threads-{name}.txt').write_text(re.sub(r'https?://[^\s"\x27]+', '[address]', text))
    finally:
        device.adb('unroot'); device.adb('wait-for-device')
        parity.restore_reverse(device, reverses)


def redact_evidence(out):
    """Keep synthetic account fields and target identifiers out of uploaded text."""
    sensitive={'server','server_url','username','user','password','token','userkey',
               'device_id','deviceId','serial'}
    passwords={value for key,value in kit.ENV.items() if 'PASSWORD' in key and value}
    passwords.add('fixture')  # Existing setup-flow acquisition fixture.
    users={value for key,value in kit.ENV.items() if key.endswith('_USER') and value}
    users.add('reader')
    def string(value,plain=False):
        value=re.sub(r'https?://[^\s"\x27<>]+','[address]',value)
        value=re.sub(r'\bemulator-\d+\b','[target]',value)
        for password in passwords:value=value.replace(password,'[private]')
        for user in users:
            if plain:value=re.sub(r'\b'+re.escape(user)+r'\b','[private]',value)
            elif value==user:value='[private]'
            else:value=value.replace('as '+user,'as [private]')
        return value
    def clean(value):
        if isinstance(value,dict):return {k:'[private]' if k in sensitive else clean(v) for k,v in value.items()}
        if isinstance(value,list):return [clean(v) for v in value]
        return string(value) if isinstance(value,str) else value
    for path in out.rglob('*'):
        if not path.is_file() or path.suffix not in ('.json','.jsonl','.txt','.log','.xml','.html'):continue
        raw=path.read_text(errors='replace')
        try:
            if path.suffix=='.json':redacted=json.dumps(clean(json.loads(raw)),indent=2)+'\n'
            elif path.suffix=='.jsonl':redacted=''.join(json.dumps(clean(json.loads(line)))+'\n' for line in raw.splitlines() if line)
            else:redacted=string(raw,plain=True)
        except (ValueError,TypeError):redacted=string(raw,plain=True)
        path.write_text(redacted)
def refresh_delays(large_catalog=False):
    # At 10k, 51 real manifest pages retain >=120s contention without delaying
    # thousands of scope/order requests. The ordinary fixture keeps its old fault.
    path = (r"^/api/v1/koreader/plugin/catalog/manifest$" if large_catalog else
            r"^/api/v1/koreader/plugin/catalog(?!/books/[^/]+/thumbnail)")
    measured_ms = 2500 if large_catalog else 1800
    return [{"match": {"path": path}, "action": "delay", "ms": measured_ms}], measured_ms




def assert_no_locks(log):
    hits = [line for line in log.splitlines() if LOCK.search(line)]
    assert not hits, 'SQLITE_BUSY shared-cache contention: ' + '\n'.join(hits[:12])


def assert_clean(log, app_pids):
    assert_no_locks('\n'.join(line for line in log.splitlines()
        if (match := THREADTIME.match(line)) and int(match[1]) in app_pids))


def assert_no_pauses(log):
    assert not re.search(r'bulk: paused|mirror: Refresh paused',log), 'unexpected paused retry during Full refresh'


def finish_reader_setup(device, source, upstream):
    # setup() already started the owned client. Let that cold launch complete;
    # stopping it here can interrupt extraction or retire the queued driver call.
    if (source/'android/koreader/orbit.koplugin/ko/library.lua').exists(): return
    device.shell('am', 'force-stop', 'org.koreader.launcher')
    device.push(upstream/'koreader-plugin/bookorbit.koplugin', '/sdcard/koreader/plugins/')
    device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')


class Release:
    group = None  # stage-3 job group; None runs every group
    def __init__(self, device, out):
        self.device, self.out = device, out
        out.mkdir(parents=True, exist_ok=True)
        self.rows = []
        self.large_catalog = False
        self.app_pids = set()
        self.events = (out / 'events.jsonl').open('a')

    def refresh_timeout(self, ordinary):
        return 900 if self.large_catalog else ordinary

    def track_apps(self):
        # Track both sides of shared-cache contention, including :subprocesses.
        # Retain retired PIDs because logcat
        # contains the whole run, including errors immediately before a restart.
        for line in self.device.shell('ps', '-A', '-o', 'PID,NAME').splitlines():
            fields = line.split()
            if len(fields) == 2 and any(fields[1] == package or fields[1].startswith(package+':') for package in APP_PACKAGES):
                self.app_pids.add(int(fields[0]))

    def companion_pids(self):
        try:
            return {int(pid) for pid in self.device.shell('pidof', PACKAGE).split()}
        except subprocess.CalledProcessError:
            return set()

    def stop_companion(self, timeout=5):
        original = self.companion_pids()
        assert original, 'companion was not running at the interruption checkpoint'
        self.device.shell('am', 'force-stop', PACKAGE)
        deadline = time.monotonic()+timeout
        # KOReader's provider polls may immediately launch a new process. Require
        # the original worker to die; a replacement process is not a survivor.
        while original & self.companion_pids():
            if time.monotonic() >= deadline:
                raise AssertionError('original companion survived force-stop')
            time.sleep(.1)

    def call(self, code):
        return self.device.command(code)

    def status(self):
        state = json.loads(self.call('return ReleaseE2e.status()'))
        self.events.write(json.dumps({'at': time.time(), 'scenario': self.name, **state})+'\n')
        self.events.flush()
        return state

    def logs(self):
        self.track_apps()
        # Continuous logcat is retained separately, including process death/restart.
        logs = (self.out/'logcat.txt').read_text(errors='replace')
        try:
            native = self.device.shell('cat', '/sdcard/koreader/crash.log')
            (self.out/'koreader.log').write_text(native)
            assert_no_locks(native)
            logs += native
        except subprocess.CalledProcessError:
            pass
        return logs

    def wait(self, predicate, timeout=180, browse=False, allow_pause=False):
        deadline = time.monotonic()+timeout
        if browse:
            self.call('ReleaseE2e.loop(true);return true')
        try:
            while time.monotonic() < deadline:
                assert_clean(self.logs(), self.app_pids)
                s = self.status()
                if predicate(s):
                    return s
                if not allow_pause:
                    assert not s.get('pause_label'), 'unexpected paused refresh: '+str(s)
                    assert (s.get('failures') or 0) == 0, 'unexpected refresh retries: '+str(s)
                time.sleep(.5)
            raise TimeoutError(f'{self.name}: deadline expired; last status {s}')
        finally:
            if browse:
                self.call('ReleaseE2e.loop(false);return true')

    def start(self):
        before = self.status()
        self.call('ReleaseE2e.full();return true')
        # The companion publishes running before the asynchronous UI acknowledgement.
        # Depart only after the initial announcement, so it cannot be mistaken for
        # a repeated announcement when the reader returns.
        return self.wait(lambda s: s.get('run') and s['run'] != before.get('run') and s.get('running') is True and s['starts'] > before['starts'], 30)

    def done(self, timeout=240, announce=True, **kwargs):
        s = self.wait(lambda s: s.get('why') == 'finished' and s.get('pct') == 100 and not s.get('running'), timeout, **kwargs)
        assert not s.get('left'), 'Done with unfinished work'
        if announce:
            self.wait(lambda state: state['finishes'] > self.before_finishes, 15)
            assert self.status()['finishes'] == self.before_finishes+1, 'completion announced more than once'
        return s

    def account_done(self, timeout=50):
        deadline=time.monotonic()+timeout
        while self.call('return AccountView.active.busy and "busy" or "done"')=='busy':
            if time.monotonic()>=deadline: raise TimeoutError('sign-in form did not settle')
            time.sleep(.2)

    def submit_account(self, password):
        # Submit through the same native form callback as the reader. The fields count as
        # typed (edited), as after the keyboard: a repaint while the account state is still
        # pending (just after an upgrade) must not reset them to the stored, empty values.
        self.call('Library.companion.setupLater();AccountView.open("account");local v=AccountView.active;v.server='+json.dumps('http://localhost:'+kit.ENV['BOFAULT_PORT'])+';v.username='+json.dumps(kit.ENV['E2E_USER'])+';v.password='+json.dumps(password)+';v.edited.server=true;v.edited.username=true;v:paint();v.dialog:getButtonById("save").callback();return true')
        self.account_done()

    def wait_ui(self, predicate, message, timeout=10):
        # Poll observations only. Never replay a tap or invoke its callback.
        deadline=time.monotonic()+timeout
        while self.call('return ('+predicate+') and "ready" or "pending"')!='ready':
            if time.monotonic()>=deadline: raise AssertionError(message)
            time.sleep(.2)

    def tap_account(self, control, editor=False):
        host='assert(AccountView.active.editor)' if editor else 'assert(AccountView.active.dialog)'
        point=self.call('local d='+host+';local b=assert(d:getButtonById('+json.dumps(control)+'));'
            'local r=assert(b.dimen);assert(r.w>0 and r.h>0);'
            'local x,y=math.floor(r.x+r.w/2),math.floor(r.y+r.h/2);'
            'if d._input_widget then local k=d._input_widget.keyboard;'
            'assert(k:isVisible() and top()==k,"keyboard must be above the form");'
            'assert(y<k.dimen.y,"control is covered by keyboard") end;return x..","..y')
        x,y=point.split(',')
        self.device.shell('input','tap',x,y)

    def touch_editor(self, field, text):
        self.tap_account(field)
        self.wait_ui('AccountView.active.editor~=nil', 'touch did not open account editor')
        # Populate only disposable kit values through native InputText. All actions
        # under test go through Android input, never onKitTap/enter_callback/Done.
        self.call('local i=AccountView.active.editor._input_widget;i:setText('+json.dumps(text)+');i:goToEndOfLine();return true')
        self.wait_ui('AccountView.active.editor._input_widget.keyboard:isVisible() and top()==AccountView.active.editor._input_widget.keyboard',
            'native keyboard did not open above account editor')

    def sign_in_touch(self):
        self.call('Library.companion.setupLater();AccountView.open("account");AccountView.active:command("account.signOut",{});return true')
        self.account_done()
        self.call('local v=AccountView.active;assert(not v.state.signedIn);v:form("account");'
            'v.username="touch-original";v.edited.username=true;v:paint();return true')
        self.touch_editor('username','touch cursor draft')
        before=int(self.call('return AccountView.active.editor._input_widget.charpos'))
        assert before>1, 'cursor must start at end of native text'
        point=self.call('local i=AccountView.active.editor._input_widget;local r=assert(i.dimen);'
            'assert(r.y+r.h< i.keyboard.dimen.y,"field is covered by keyboard");'
            'return math.floor(r.x+1)..","..math.floor(r.y+r.h/2)')
        x,y=point.split(',')
        self.device.shell('input','tap',x,y)
        self.wait_ui('AccountView.active.editor._input_widget.charpos<'+str(before),
            'touch field tap did not move native cursor')
        after=int(self.call('return AccountView.active.editor._input_widget.charpos'))
        self.tap_account('cancel',editor=True)
        self.wait_ui('AccountView.active.editor==nil', 'touch Cancel did not close account editor')
        self.call('assert(AccountView.active.username=="touch-original","Cancel committed draft");return true')
        # Commit every field with a real Done tap while the native keyboard is up.
        for field,text in (('server','http://localhost:'+kit.ENV['BOFAULT_PORT']),
                           ('username',kit.ENV['E2E_USER']),('password',kit.ENV['E2E_PASSWORD'])):
            self.touch_editor(field,text)
            self.tap_account('done',editor=True)
            self.wait_ui('AccountView.active.editor==nil', 'touch Done did not close account editor')
            self.call('assert(AccountView.active['+json.dumps(field)+']=='+json.dumps(text)+',"Done did not commit field");return true')
        # The form's Sign in action must dispatch to the real companion/server.
        logins=sum(e['path'].endswith('/auth/login') for e in self.proxy.state.entries)
        self.call('assert(not AccountView.active.state.signedIn);return true')
        self.tap_account('save')
        self.account_done()
        self.call('assert(AccountView.active.state.signedIn,"touch form did not sign in");'
            'assert(AccountView.active.page=="result");AccountView.active:close();HomeHost.show();return true')
        requests=[e for e in self.proxy.state.entries if e['path'].endswith('/auth/login')][logins:]
        assert any(e['status']==200 for e in requests), 'touch sign-in did not authenticate against stage 0'
        (self.out/'sign-in-touch.json').write_text(json.dumps({'keyboard_above_form':True,
            'cursor_before':before,'cursor_after':after,'cancel_closed_without_commit':True,
            'done_committed_fields':3,'authenticated_against_stage0':True},indent=2)+'\n')

    def login_budget(self, needed):
        # The pinned server allows five logins a minute per address (auth.controller.ts
        # @Throttle on POST login). Wait for room rather than read a 429 this case did not cause.
        while True:
            now=time.time()
            recent=sorted(e['t'] for e in self.proxy.state.entries if e['path'].endswith('/auth/login') and now-e['t']<60)
            over=len(recent)+needed-5
            if over<=0: return
            time.sleep(max(.5,recent[over-1]+61-now))

    KEYBOARDS='local n=0;for _,w in ipairs(UI._window_stack) do if w.widget.name=="VirtualKeyboard" then n=n+1 end end;return tostring(n)'

    def sign_in_errors_touch(self):
        # M8C 0.12.1-preview.92: a tap beside the editor's field fell through to the form and
        # opened a second editor; its keyboard stayed over the form, so the sign-in result was
        # never drawn and the keyboard stayed up after the form closed. Every step is a real
        # Android tap; Lua only observes and fills disposable kit text into native InputText.
        self.call('Library.companion.setupLater();AccountView.open("account");AccountView.active:command("account.signOut",{});return true')
        self.account_done()
        self.call('local v=AccountView.active;assert(not v.state.signedIn);v:form("account");return true')
        for field,text in (('server','http://localhost:'+kit.ENV['BOFAULT_PORT']),('username',kit.ENV['E2E_USER'])):
            self.touch_editor(field,text)
            self.tap_account('done',editor=True)
            self.wait_ui('AccountView.active.editor==nil','touch Done did not close account editor')
        self.touch_editor('password','synthetic-wrong-password')
        editor=self.call('return tostring(AccountView.active.editor)')
        point=self.call('local e=AccountView.active.editor;local f=assert(e:getButtonById("field").dimen);'
            'local d=assert(e:getButtonById("done").dimen);assert(d.y-(f.y+f.h)>4,"no blank gap under the field");'
            'return math.floor(f.x+f.w/2)..","..math.floor((f.y+f.h+d.y)/2)')
        x,y=point.split(',')
        self.device.shell('input','tap',x,y)
        time.sleep(1)
        self.call('assert(tostring(AccountView.active.editor)=='+json.dumps(editor)+',"blank tap opened another editor");return true')
        assert self.call(self.KEYBOARDS)=='1', 'blank editor tap left a second keyboard'
        self.tap_account('done',editor=True)
        self.wait_ui('AccountView.active.editor==nil','touch Done did not close password editor')
        self.wait_ui('top()==AccountView.active.dialog','form is not the top window after its editor closed')
        assert self.call(self.KEYBOARDS)=='0', 'keyboard stayed open after the editor closed'
        self.login_budget(2)
        logins=sum(e['path'].endswith('/auth/login') for e in self.proxy.state.entries)
        self.tap_account('save')
        self.account_done()
        self.wait_ui('top()==AccountView.active.dialog','sign-in error was not drawn on the form')
        self.call('local v=AccountView.active;assert(not v.state.signedIn);assert(v.page=="form");'
            'assert(v.error and v.error[1]=="Wrong user name or password",v.error and v.error[1]);return true')
        assert self.call(self.KEYBOARDS)=='0', 'keyboard open over the sign-in error'
        self.device.shot(self.out/'sign-in-error.png')
        statuses=[e['status'] for e in self.proxy.state.entries if e['path'].endswith('/auth/login')][logins:]
        assert statuses==[401], f'wrong password must reach the server once: {statuses}'
        assert 'server.account.signIn outcome=unauthorized' in self.logs(), 'companion did not log the outcome class'
        assert 'account.result op=account.signIn outcome=unauthorized' in self.logs(), 'plugin did not log the outcome class'
        self.touch_editor('password',kit.ENV['E2E_PASSWORD'])
        self.tap_account('done',editor=True)
        self.wait_ui('AccountView.active.editor==nil','touch Done did not close password editor')
        self.tap_account('save')
        self.account_done()
        self.wait_ui('top()==AccountView.active.dialog','sign-in result was not drawn')
        self.call('local v=AccountView.active;assert(v.state.signedIn,v.error and v.error[1]);assert(v.page=="result");return true')
        assert self.call(self.KEYBOARDS)=='0', 'keyboard open over the sign-in result'
        self.device.shot(self.out/'sign-in-result.png')
        self.call('AccountView.active:close();HomeHost.show();return true')
        assert self.call(self.KEYBOARDS)=='0', 'keyboard left open after the form closed'
        assert 'server.account.signIn outcome=ok' in self.logs(), 'companion did not log a successful outcome'

    def stored_search(self, query, timeout=30):
        self.call('if AccountView.active then AccountView.active:close() end;HomeHost.show();HomeHost.active:showList("Search","search",{q='+json.dumps(query)+',sort="match"});return true')
        self.device.wait_projection(timeout)
        self.call('local r=HomeHost.active.list_result;assert(not r.error,r.error);assert(r.total>0,"stored catalog search found no books");assert(#r.items>0);return true')
        # Count actual Library calls, after the current native draw/publication settles.
        # No read double or paint replacement: observe the production timing spans.
        time.sleep(2)
        before=self.logs().count('BookSync library.window ')
        time.sleep(6)
        assert self.logs().count('BookSync library.window ')==before, 'idle Search repeatedly queried its window'

    def contract_case(self, name):
        self.name=name;started=time.monotonic()
        try:
            if name=='sign-in-touch':
                self.sign_in_touch()
            elif name=='sign-in-errors-touch':
                self.sign_in_errors_touch()
            elif name=='sign-in':
                self.call('Library.companion.setupLater();AccountView.open("account");return true')
                # Sign-out intentionally preserves independent logins. Remove those
                # explicitly so this case really starts signed out of all three.
                for kind in ('sync','opds'):
                    self.call('AccountView.active:command("login.remove",{kind='+json.dumps(kind)+'});return true')
                    self.account_done()
                self.call('AccountView.active:command("account.signOut",{});return true')
                self.account_done()
                self.call('AccountView.active:close();return true')
                self.submit_account('synthetic-wrong-password')
                self.call('assert(AccountView.active.error);assert(not AccountView.active.busy);AccountView.active:close();return true')
                self.submit_account(kit.ENV['E2E_PASSWORD'])
                self.call('assert(AccountView.active.state.signedIn,AccountView.active.error and AccountView.active.error[1]);AccountView.active:close();HomeHost.show();return true')
                # Exercise a real congested sync worker. Four bounded sync reads hold
                # the sync queue; the proxy answers nothing. Sign-in has its own lane
                # and must complete while they wait. No fake adapter, executor, clock,
                # callback or UI state is substituted.
                self.call('AccountView.open("account");AccountView.active:command("account.signOut",{});return true')
                self.account_done()
                self.call('AccountView.active:close();return true')
                self.proxy.state.set_rules([{'match':{'path':'^/api/v1/koreader/syncs/progress/'},'action':'timeout'}])
                try:
                    self.call('for i=1,4 do Library.syncPosition(string.rep("a",32),nil,function() end) end;return true')
                    self.submit_account(kit.ENV['E2E_PASSWORD'])
                    self.call('assert(AccountView.active.state.signedIn,AccountView.active.error and AccountView.active.error[1]);AccountView.active:close();HomeHost.show();return true')
                finally: self.proxy.state.set_rules(self.delays)
                assert 'server.account.signIn started waited ms=' in self.logs(), 'sign-in did not run on the account lane'

            elif name=='stored-search':
                if self.args.scenario=='stored-search':
                    self.legacy_upgrade()
                    self.stored_search('Synthetic book 10020')
                else:
                    manifest=json.loads((kit.STATE/'manifest.json').read_text())
                    self.stored_search(manifest['books'][0]['title'])
            elif name=='legacy-sign-in':
                self.legacy_upgrade(sign_in_first=True)
            else:
                self.legacy_upgrade()
            assert_clean(self.logs(),self.app_pids)
            self.rows.append({'scenario':name,'tags':['release'],'verdict':'PASS','seconds':round(time.monotonic()-started,1)})
        except Exception as error:
            self.rows.append({'scenario':name,'tags':['release'],'verdict':'FAIL','error':str(error),'seconds':round(time.monotonic()-started,1)})
            raise
        finally:
            (self.out/'results.json').write_text(json.dumps(self.rows,indent=2)+'\n')

    def legacy_upgrade(self, sign_in_first=False):
        import gzip,hashlib,sqlite3,tempfile
        import run as driver
        from upgrade import reset_profile
        args=self.args
        assert args.legacy_source and args.legacy_apk, 'real v0.11.4-rc.4 source and APK required'
        reset_profile(self.device)
        self.device.adb("uninstall",PACKAGE)
        current=driver.ROOT
        try:
            driver.ROOT=args.legacy_source.resolve()
            driver.setup(self.device,args.legacy_apk,args.koreader,args.apksigner,release=True)
        finally: driver.ROOT=current
        self.device.shell('am','force-stop','org.koreader.launcher')
        self.device.push(args.upstream/'koreader-plugin/bookorbit.koplugin','/sdcard/koreader/plugins/')
        base='http://localhost:'+kit.ENV['BOFAULT_PORT']+'/api/v1'
        user=kit.ENV['E2E_KOSYNC_USER'];key=hashlib.md5(kit.ENV['E2E_KOSYNC_PASSWORD'].encode()).hexdigest()
        # This catalog was written by the actual tagged companion. Only its
        # synthetic account namespace is rebound to this disposable server kit.
        with tempfile.TemporaryDirectory() as directory:
            db=Path(directory)/'orbit.db'
            db.write_bytes(gzip.decompress((HARNESS_ROOT/'shared/fixtures/upgrade-0.11.4/orbit.db.gz').read_bytes()))
            sql=sqlite3.connect(db)
            try:
                sql.execute("UPDATE meta SET v=? WHERE k='owner'",(user+'|'+base,));sql.commit()
                sql.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            finally: sql.close()
            self.device.shell('mkdir','-p','/sdcard/koreader/settings/orbit-cache')
            self.device.push(db,'/sdcard/koreader/settings/orbit-cache/orbit.db')
        self.device.shell('am','start','-n','org.koreader.launcher/.MainActivity')
        self.device.wait_driver(45);self.device.wait_companion(30)
        self.call('local p=assert(bookorbit(liveUI()));p.settings.server_url='+json.dumps(base)+';p.settings.username='+json.dumps(user)+';p.settings.userkey='+json.dumps(key)+';p.settings.catalog_detail_cache='+(LEGACY_DETAIL_CACHE if sign_in_first else '{description=string.rep("x",70000)}')+';G_reader_settings:saveSetting("bookorbit",p.settings);G_reader_settings:flush();assert(p:isLoggedIn());return true')
        # Give the legacy companion a real authenticated operation before replacing
        # its APK and the entire plugin folder. No credentials are logged.
        self.call('local p=assert(bookorbit(liveUI()));assert(p:isLoggedIn());return true')
        self.device.shot(self.out/'legacy-signed-in.png')
        setup(self.device,args.apk,args.koreader,args.apksigner,release=True)
        self.device.wait_driver(45);self.device.wait_companion(30);self.track_apps();self.attach()
        if sign_in_first:
            # Preview 91 on a device: signed out after the upgrade, KOReader resumes
            # (sync activation + catalog refresh) and the user signs in at once. The
            # sign-in must complete, not queue behind the upgrade's import.
            self.call('Library.companion.setupLater();S.news_012_pending=false;saveSettings();HomeHost.show();LibraryAdapter.networkRestored();return true')
            self.call('local a=Library.cachedAccountState();assert(not (a.account and a.account.set),"upgrade arrived signed in");return true')
            self.submit_account(kit.ENV['E2E_PASSWORD'])
            self.call('assert(AccountView.active.state.signedIn,AccountView.active.error and AccountView.active.error[1]);AccountView.active:close();HomeHost.show();return true')
            # 0.11.4's own sync login is still recovered from KOReader's settings.
            self.wait_ui('(function() local s=Library.cachedAccountState().sync;return s and s.available and s.origin=="user" end)()','upgrade lost the 0.11.4 sync login',timeout=30)
            return
        deadline=time.monotonic()+30
        while self.call('local a=Library.cachedAccountState();return a.sync and a.sync.available and "ready" or "pending"')!='ready':
            if time.monotonic()>=deadline: raise TimeoutError('upgrade lost the existing sync login')
            time.sleep(.2)
        self.call('Library.companion.setupLater();S.news_012_pending=false;saveSettings();HomeHost.show();return true')
        self.device.wait_projection(30)
        self.call('HomeHost.active:showList("Library","library/all",{});return true')
        self.device.wait_projection(30)
        self.call('assert(HomeHost.active.list_result.total==10020,"upgrade lost the stored catalog");return true')
        self.stored_search('Synthetic book 10020')
        self.call('Library.report.send("upgrade regression",{report="applied",conflicts=0});Library.companion.openSetup();return true')
        time.sleep(2)
        self.device.shell('uiautomator','dump','/sdcard/checklist.xml')
        checklist=self.device.shell('cat','/sdcard/checklist.xml')
        assert 'open KOReader once' not in checklist, 'reporting plugin still asks to open KOReader'
        assert 'Checking…' not in checklist, 'upgrade checklist is stuck checking'
        self.device.shot(self.out/'upgrade-checklist.png')
        self.device.shell('am','start','-n','org.koreader.launcher/.MainActivity')
        self.device.wait_driver(30)
        before=self.call('return LibraryAdapter.owner()')
        self.submit_account(kit.ENV['E2E_PASSWORD'])
        self.call('assert(AccountView.active.state.signedIn,AccountView.active.error and AccountView.active.error[1]);assert(LibraryAdapter.owner()=='+json.dumps(before)+',"optional account sign-in changed catalog identity");AccountView.active:close();HomeHost.show();HomeHost.active:showList("Library","library/all",{});return true')
        self.device.wait_projection(30)
        self.call('assert(HomeHost.active.list_result.total==10020,"account sign-in discarded the upgraded catalog");return true')

    def run(self, name):
        if name in catalog_performance.SCENARIOS:
            self.ensure_attached()
            return catalog_performance.run_scenario(self, name)
        if name in ('sign-in-touch','sign-in','sign-in-errors-touch','stored-search','legacy-upgrade','legacy-sign-in'):
            return self.contract_case(name)
        self.name = name
        started = time.monotonic()
        row = {'scenario': name, 'tags': ['release']}
        try:
            # The fresh-install fixture replaces both apps itself. It must not
            # depend on a surviving plugin owner from an earlier failed case.
            fixture='setup-fixture' in SCENARIOS.get(name,set())
            if not fixture: self.ensure_attached()
            before = {'finishes':0} if fixture else self.status()
            self.before_finishes = before['finishes']
            if name in responsiveness.SCENARIOS:
                if not getattr(self, 'responsiveness_attached', False):
                    responsiveness.attach(self)
                    self.responsiveness_attached = True
                if not getattr(self, 'responsiveness_catalog_ready', False):
                    self.proxy.state.set_rules([])
                    self.start();self.done(timeout=900)
                    self.responsiveness_catalog_ready = True
                row['metrics'] = responsiveness.run_scenario(self, name)
            elif name in parity.SCENARIOS:
                parity.SCENARIOS[name](self)
            else:
                metric = self.refresh(name, before)
                if metric: row['metrics'] = metric
            assert_clean(self.logs(), self.app_pids)
            row['verdict'] = 'PASS'
        except (Exception, SystemExit) as error:
            row.update(verdict='FAIL', error=safe_error(error))
            # Small, identifier-free state distinguishes a missed destination,
            # stale owner and unavailable sync handshake without dumping UI text.
            try:
                row['context']=json.loads(self.call('return ReleaseE2e.context()'))
            except Exception:
                pass  # The original failure remains the verdict if the driver is gone.
            if not getattr(self, 'threads_dumped', False):
                self.threads_dumped = True
                try:
                    dump_companion_threads(self, name)
                except Exception:
                    pass  # Diagnostics never replace the original failure.
            if isinstance(error, SystemExit):
                raise RuntimeError(safe_error(error)) from None
            raise
        finally:
            row['seconds'] = round(time.monotonic()-started, 1)
            self.rows.append(row)
            (self.out/'results.json').write_text(json.dumps(self.rows, indent=2)+'\n')
            print(f"{name}: {row.get('verdict','INTERRUPTED')} ({row['seconds']} s)",flush=True)
            root=getattr(self.device,'command_dir',None)
            root=root if isinstance(root,str) else '/sdcard/koreader'
            self.device.adb('pull', root+'/release-events.jsonl', self.out/f'native-events-{name}.jsonl')

    def refresh(self, name, before):
        metric = None
        if name == 'full-refresh-contention':
            # An installed reader already has cached Home/catalog rows. Warm
            # those through the real worker before measuring the next refresh.
            self.delays[0]['ms']=150;self.proxy.state.set_rules(self.delays)
            self.start();self.done(timeout=self.refresh_timeout(120))
            before=self.status();self.before_finishes=before['finishes']
            self.delays[0]['ms']=getattr(self, 'contention_delay_ms', 1800);self.proxy.state.set_rules(self.delays)
            self.call('ReleaseE2e.cacheOnly(true);ReleaseE2e.mark("measured-contention");return true')
            responsiveness.monitor_start(self)
            measured_at=time.monotonic()
        s = self.start()
        if name == 'full-refresh-contention':
            self.done(timeout=self.refresh_timeout(240),browse=True)
            metric=responsiveness.monitor_end(self)
            assert_no_pauses(self.logs())
            assert self.status()['browses']-before['browses'] >= 30, 'insufficient concurrent Home/catalog reads'
            assert time.monotonic()-measured_at >= 120, 'stress run must overlap readers for at least two minutes'
            native=[json.loads(line) for line in self.device.shell('cat','/sdcard/koreader/release-events.jsonl').splitlines()]
            marker=max(i for i,e in enumerate(native) if e['kind']=='mark' and e['value']=='measured-contention')
            assert sum(e['kind']=='cache.read' for e in native[marker+1:])>=30, 'concurrent browse did not read populated cache rows'
            self.call('ReleaseE2e.cacheOnly(false);return true')
        elif name == 'resume':
            checkpoint = self.wait(lambda s: 15 <= (s.get('pct') or 0) < 85, browse=True)
            manifests_before=sum(e['path'].endswith('/manifest') for e in self.proxy.state.entries)
            resumes_before=self.logs().count('bulk: start op=resume')
            self.events.write(json.dumps({'event':'kill-companion','checkpoint':checkpoint})+'\n');self.events.flush()
            # Keep KOReader alive: retiring its in-memory admission would mask
            # the very cross-process recovery path this scenario must exercise.
            self.stop_companion()
            self.device.shell('am', 'start', '-W', '-n', PACKAGE+'/.LauncherActivity')
            self.track_apps()
            self.device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
            self.track_apps()
            self.device.wait_driver(30)
            # Let the real liveness poll retire the dead admission before the
            # explicit retry. Do not clear plugin flags or restart KOReader.
            self.wait(lambda s: not s.get('active'), 105, allow_pause=True)
            self.call('ReleaseE2e.home();ReleaseE2e.full();return true')
            resumed = self.wait(lambda s: s.get('run') != checkpoint['run'] and s.get('running') and (s.get('pct') or 0) >= checkpoint['pct'], 30, allow_pause=True)
            assert resumed['pct'] > 0, 'saved progress was discarded'
            self.done(timeout=self.refresh_timeout(240),browse=True)
            assert self.logs().count('bulk: start op=resume') > resumes_before, 'worker did not resume durable checkpoint'
            assert sum(e['path'].endswith('/manifest') for e in self.proxy.state.entries)==manifests_before, 'resume fetched the saved manifest again'
        elif name == 'leave-return':
            self.device.shell('input', 'keyevent', 'KEYCODE_HOME')
            time.sleep(3)
            self.device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
            self.track_apps()
            self.device.wait_driver()
            self.call('ReleaseE2e.home();return true')
            current = self.status()
            assert current['run'] == s['run'], 'return started a second run'
            assert current['starts'] == s['starts'], 'return re-showed starting notice'
            end = self.done(timeout=self.refresh_timeout(240),browse=True)
            assert end['run'] == s['run'], 'run identity changed while away'
            assert self.status()['starts'] == s['starts'], 'starting notice re-shown'
        else:
            self.wait(lambda s: (s.get('pct') or 0) >= 15, browse=True)
            fault_at=len(self.proxy.state.entries)
            self.proxy.state.set_rules([{'match': {'path': '^/api/v1/koreader/plugin/catalog'}, 'action': 'drop'}])
            paused = self.wait(lambda s: s.get('pause_label') and s.get('retry_at'), 45, allow_pause=True)
            assert any(e['action']=='drop' for e in self.proxy.state.entries[fault_at:]), 'network fault did not reach a real request'
            assert paused['retry_at'] > time.time(), 'pause has no future retry time'
            assert "can't reach" in paused['pause_label'], 'pause omitted network reason'
            self.proxy.state.set_rules(self.delays)
            self.done(timeout=self.refresh_timeout(180), announce=False, browse=True, allow_pause=True)
        return metric

    def ensure_attached(self):
        # A restarted KOReader process keeps the command transport but loses the
        # release driver; load it again so the next case starts from its own state.
        if self.call('return ReleaseE2e and "attached" or "missing"')!='attached':
            self.attach()

    def attach(self):
        # Upgrade replaces the native plugin lifetime. Host-side flags must not
        # claim its previous observer or catalog preparation survived that restart.
        self.responsiveness_attached = False
        self.responsiveness_catalog_ready = False
        self.device.push(Path(__file__).with_name('release_driver.lua'), '/sdcard/koreader/release-driver.lua')
        self.call("local f=assert(loadfile('/sdcard/koreader/release-driver.lua'));setfenv(f,getfenv(1));return f()")

    def run_all(self, selected=None, *, phase=None):
        failed = any(row['verdict'] == 'FAIL' for row in self.rows)
        for name, tags in SCENARIOS.items():
            scenario_phase = next((tag for tag in tags if tag != 'release'), None)
            if 'release' not in tags or scenario_phase != phase or selected and name != selected:
                continue
            if self.group and GROUPS[name] != self.group:
                continue
            if name in catalog_performance.SCENARIOS and not self.large_catalog and not getattr(self, 'catalog_scaled', False):
                # The refresh performance gates need the ten-thousand-book shape;
                # seed it once, only before the first selected performance case.
                import catalog_scale
                shape = catalog_scale.seed()
                (self.out/'catalog-performance-shape.json').write_text(json.dumps(shape, indent=2)+'\n')
                self.catalog_scaled = True
            if name != 'full-refresh-contention':
                self.delays[0]['ms'] = 150
            self.proxy.state.set_rules(self.delays)
            try:
                self.run(name)
            except Exception:
                # Run each remaining case once, retaining every failed verdict.
                # This is not a retry and cannot turn the suite green.
                failed = True
                # A failed native surface may have left Android Settings in front.
                # Restore the harness's foreground, without replaying that case.
                try:
                    self.device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
                    try:
                        self.device.wait_driver(30)
                    except TimeoutError:
                        # A failed native-owner transition can leave no Reader,
                        # FileManager or Home for this transport. Restart once to
                        # arrange the next case; never re-execute the failed case.
                        self.device.shell('am','force-stop','org.koreader.launcher')
                        self.device.shell('am','start','-n','org.koreader.launcher/.MainActivity')
                        self.device.wait_driver(45);self.device.wait_companion(30)
                        self.track_apps();self.attach()
                        if self.rows:self.rows[-1]['cleanup']='reader restarted after missing owner'
                    # A failed download/confirmation may leave a native dialog
                    # above the owner. Dismiss that failed case's overlays once;
                    # otherwise later page-tap cases would test its stale modal.
                    self.call('local u=liveUI();local count=0;local w=UI:getTopmostVisibleWidget();while w and w~=u and w~=HomeHost.active and count<16 do UI:close(w);count=count+1;w=UI:getTopmostVisibleWidget() end;assert(count<16,"failed-case overlay cleanup exceeded its bound");return true')
                except Exception as error:
                    if self.rows:
                        self.rows[-1]['cleanup_error'] = type(error).__name__
                        (self.out/'results.json').write_text(json.dumps(self.rows, indent=2)+'\n')
        if failed:
            raise AssertionError('release scenarios failed; see results.json')


class LogcatCapture:
    """Continuous logcat that survives adbd restarts (adb root/unroot end the stream).

    Each reconnect resumes from the last written timestamp; lines already
    written at that timestamp are skipped, so nothing is lost or doubled."""

    def __init__(self, serial, log, popen=subprocess.Popen, run=subprocess.run):
        self.serial, self.log, self.popen, self.run = serial, log, popen, run
        self.last, self.at_last, self.stopped, self.process = None, set(), False, None
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def command(self):
        cmd = ['adb', '-s', self.serial, 'logcat', '-v', 'threadtime']
        return cmd + (['-T', self.last] if self.last else [])

    def write(self, line):
        m = LOGCAT_TIME.match(line)
        if m:
            if m.group(1) == self.last and line in self.at_last:
                return
            if m.group(1) != self.last:
                self.last, self.at_last = m.group(1), set()
            self.at_last.add(line)
        self.log.write(line)
        self.log.flush()

    def loop(self):
        while True:
            with self.lock:
                if self.stopped:
                    return
                self.process = self.popen(self.command(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
            for line in self.process.stdout:
                self.write(line)
            self.process.wait()
            with self.lock:
                if self.stopped:
                    return
            self.run(['adb', '-s', self.serial, 'wait-for-device'], timeout=120, check=False)

    def stop(self):
        with self.lock:
            self.stopped = True
            if self.process and self.process.poll() is None:
                self.process.terminate()
        self.thread.join(15)


def main():
    global ROOT
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--serial', required=True)
    p.add_argument('--out', type=Path, required=True)
    for arg in ('apk', 'koreader', 'apksigner', 'upstream'):
        p.add_argument('--'+arg, type=Path, required=True)
    p.add_argument('--tag', choices=['release'], default='release')
    p.add_argument('--scenario', choices=SCENARIOS)
    p.add_argument('--group', choices=sorted(set(GROUPS.values())), help='run only this stage-3 job group')
    p.add_argument('--source',type=Path,default=ROOT,help='candidate source matching --apk; permits baseline regression proof')
    p.add_argument('--legacy-source',type=Path)
    p.add_argument('--legacy-apk',type=Path)
    args = p.parse_args()
    import run as driver
    ROOT=driver.ROOT=args.source.resolve()
    if (not args.scenario or args.scenario in ('sign-in','stored-search','legacy-upgrade','legacy-sign-in')) and not (args.legacy_source and args.legacy_apk):
        p.error('release upgrade scenarios require --legacy-source and --legacy-apk from v0.11.4-rc.4')
    device = Emulator(args.serial)  # reject physical targets before any setup/server mutation
    args.out.mkdir(parents=True, exist_ok=True)
    proxy = bofault.serve(int(kit.ENV['BOFAULT_PORT']), kit.SERVER, log=args.out/'proxy.jsonl')
    # Manifest + scope/order requests stay real. Latency makes the collision window
    # reproducible on fast KVM runners without sleeping inside either database process.
    manifest=json.loads((kit.STATE/'manifest.json').read_text())
    large_catalog = len(manifest['books']) >= 10000
    delays, contention_ms = refresh_delays(large_catalog)
    proxy.state.set_rules(delays)
    device.adb('reverse', 'tcp:'+kit.ENV['BOFAULT_PORT'], 'tcp:'+kit.ENV['BOFAULT_PORT'])
    device.adb('logcat', '-c')
    device.shell('wm', 'size', '1404x1872')
    device.shell('wm', 'density', '300')
    if not args.scenario or args.scenario in ('sign-in-touch','sign-in','stored-search','legacy-upgrade','legacy-sign-in'):
        from upgrade import reset_profile
        reset_profile(device)
        if 'package:'+PACKAGE in device.shell('pm','list','packages').splitlines(): device.adb('uninstall',PACKAGE)
    setup(device, args.apk, args.koreader, args.apksigner, release=True)
    finish_reader_setup(device, ROOT, args.upstream)
    run = Release(device, args.out);run.proxy=proxy;run.delays=delays;run.args=args;run.contention_delay_ms=contention_ms;run.large_catalog=large_catalog
    run.koreader=args.koreader;run.apksigner=args.apksigner;run.group=args.group
    with (args.out/'logcat.txt').open('w') as log:
        capture = LogcatCapture(device.serial, log)
        try:
            run.track_apps()
            device.wait_driver(45);device.wait_companion(30)
            run.attach()
            try:
                run.run_all(args.scenario, phase='pre-auth')
            except AssertionError:
                pass  # Recorded failure stays fatal after the remaining cases run once.
            run.name='setup'
            # Without the sign-in cases in this run, sign in once through the reader's form.
            signs_in = (args.scenario in ('sign-in-touch','sign-in','sign-in-errors-touch','legacy-upgrade','legacy-sign-in') if args.scenario
                        else (args.group or 'core') == 'core')
            if (ROOT/'android/koreader/orbit.koplugin/ko/library.lua').exists() and not signs_in:
                run.call('Library.companion.setupLater();AccountView.open("account");return true')
                # These are stage-0 disposable credentials, never an account token.
                run.call('AccountView.active:command("account.signIn",{server='+json.dumps(('http://localhost:'+kit.ENV['BOFAULT_PORT']))+',username='+json.dumps(kit.ENV['E2E_USER'])+',password='+json.dumps(kit.ENV['E2E_PASSWORD'])+'});return true')
                deadline=time.monotonic()+30
                while run.call('return AccountView.active.busy and "busy" or "done"')=='busy':
                    if time.monotonic()>deadline: raise TimeoutError('real server sign-in')
                    time.sleep(.2)
                run.call('assert(AccountView.active.state.signedIn,AccountView.active.error and AccountView.active.error[1]);AccountView.active:close();HomeHost.show();return true')
            elif not (ROOT/'android/koreader/orbit.koplugin/ko/library.lua').exists():
                import hashlib
                key=hashlib.md5(kit.ENV['E2E_KOSYNC_PASSWORD'].encode()).hexdigest()
                run.call('local p=assert(bookorbit(liveUI()));p.settings.server_url='+json.dumps(('http://localhost:'+kit.ENV['BOFAULT_PORT'])+'/api/v1')+';p.settings.username='+json.dumps(kit.ENV['E2E_KOSYNC_USER'])+';p.settings.userkey='+json.dumps(key)+';G_reader_settings:saveSetting("bookorbit",p.settings);G_reader_settings:flush();p:openCatalogBrowser(true);return true')
            try:
                run.run_all(args.scenario)
            finally:
                run.run_all(args.scenario, phase='setup-fixture')
        finally:
            capture.stop()
            run.logs();run.events.close();proxy.shutdown()
            redact_evidence(args.out)

if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        raise SystemExit(safe_error(error)) from None
