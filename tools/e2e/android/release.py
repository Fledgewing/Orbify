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
import time

sys.dont_write_bytecode = True
from run import Emulator, PACKAGE, ROOT, setup
sys.path.insert(0, str(ROOT / 'tools/e2e'))
import kit
import bofault

SCENARIOS = {name: {'release'} for name in ('full-refresh-contention', 'resume', 'leave-return', 'network-drop')}
LOCK = re.compile(r'SQLITE_BUSY|database (?:is )?locked|SQLiteDatabaseLockedException', re.I)
APP_PACKAGES = (PACKAGE, 'org.koreader.launcher')
THREADTIME = re.compile(r'^\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d+\s+(\d+)\s+\d+\s+[VDIWEF]\s+')


def assert_no_locks(log):
    hits = [line for line in log.splitlines() if LOCK.search(line)]
    assert not hits, 'SQLITE_BUSY shared-cache contention: ' + '\n'.join(hits[:12])


def assert_clean(log, app_pids):
    assert_no_locks('\n'.join(line for line in log.splitlines()
        if (match := THREADTIME.match(line)) and int(match[1]) in app_pids))


def assert_no_pauses(log):
    assert not re.search(r'bulk: paused|mirror: Refresh paused',log), 'unexpected paused retry during Full refresh'


class Release:
    def __init__(self, device, out):
        self.device, self.out = device, out
        out.mkdir(parents=True, exist_ok=True)
        self.rows = []
        self.app_pids = set()
        self.events = (out / 'events.jsonl').open('a')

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

    def run(self, name):
        self.name = name
        started = time.monotonic()
        before = self.status()
        self.before_finishes = before['finishes']
        try:
            if name == 'full-refresh-contention':
                # An installed reader already has cached Home/catalog rows. Warm
                # those through the real worker before measuring the next refresh.
                self.delays[0]['ms']=150;self.proxy.state.set_rules(self.delays)
                self.start();self.done(timeout=120)
                before=self.status();self.before_finishes=before['finishes']
                self.delays[0]['ms']=1800;self.proxy.state.set_rules(self.delays)
                self.call('ReleaseE2e.cacheOnly(true);ReleaseE2e.mark("measured-contention");return true')
                measured_at=time.monotonic()
            s = self.start()
            if name == 'full-refresh-contention':
                self.done(browse=True)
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
                self.done(browse=True)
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
                end = self.done(browse=True)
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
                self.done(timeout=180, announce=False, browse=True, allow_pause=True)
            assert_clean(self.logs(), self.app_pids)
            self.rows.append({'scenario': name, 'tags': ['release'], 'verdict': 'PASS', 'seconds': round(time.monotonic()-started, 1)})
        except Exception as error:
            self.rows.append({'scenario': name, 'tags': ['release'], 'verdict': 'FAIL', 'error': str(error), 'seconds': round(time.monotonic()-started, 1)})
            raise
        finally:
            (self.out/'results.json').write_text(json.dumps(self.rows, indent=2)+'\n')
            self.device.adb('pull', '/sdcard/koreader/release-events.jsonl', self.out/'native-events.jsonl')

    def attach(self):
        self.device.push(Path(__file__).with_name('release_driver.lua'), '/sdcard/koreader/release-driver.lua')
        self.call("local f=assert(loadfile('/sdcard/koreader/release-driver.lua'));setfenv(f,getfenv(1));return f()")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--serial', required=True)
    p.add_argument('--out', type=Path, required=True)
    for arg in ('apk', 'koreader', 'apksigner', 'upstream'):
        p.add_argument('--'+arg, type=Path, required=True)
    p.add_argument('--tag', choices=['release'], default='release')
    p.add_argument('--scenario', choices=SCENARIOS)
    args = p.parse_args()
    device = Emulator(args.serial)  # reject physical targets before any setup/server mutation
    args.out.mkdir(parents=True, exist_ok=True)
    proxy = bofault.serve(int(kit.ENV['BOFAULT_PORT']), kit.SERVER, log=args.out/'proxy.jsonl')
    # Manifest + scope/order requests stay real. Latency makes the collision window
    # reproducible on fast KVM runners without sleeping inside either database process.
    delays = [{'match': {'path': '^/api/v1/koreader/plugin/catalog(?!/books/[^/]+/thumbnail)'}, 'action': 'delay', 'ms': 1800}]
    proxy.state.set_rules(delays)
    device.adb('reverse', 'tcp:'+kit.ENV['BOFAULT_PORT'], 'tcp:'+kit.ENV['BOFAULT_PORT'])
    device.adb('logcat', '-c')
    device.shell('wm', 'size', '1404x1872')
    device.shell('wm', 'density', '300')
    setup(device, args.apk, args.koreader, args.apksigner, release=True)
    device.shell('am', 'force-stop', 'org.koreader.launcher')
    # Main uses the pinned upstream plugin; 0.12 owns the client and retires it.
    if not (ROOT/'android/koreader/orbit.koplugin/ko/library.lua').exists():
        device.push(args.upstream/'koreader-plugin/bookorbit.koplugin', '/sdcard/koreader/plugins/')
    device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
    run = Release(device, args.out);run.proxy=proxy;run.delays=delays
    with (args.out/'logcat.txt').open('w') as log:
        capture = subprocess.Popen(['adb', '-s', device.serial, 'logcat', '-v', 'threadtime'], stdout=log, stderr=subprocess.STDOUT)
        try:
            run.track_apps()
            device.wait_driver(45);device.wait_companion(30)
            run.name='setup'
            if (ROOT/'android/koreader/orbit.koplugin/ko/library.lua').exists():
                run.call('Library.companion.setupLater();AccountView.open("account");return true')
                # These are stage-0 disposable credentials, never an account token.
                run.call('AccountView.active:command("account.signIn",{server='+json.dumps(('http://localhost:'+kit.ENV['BOFAULT_PORT']))+',username='+json.dumps(kit.ENV['E2E_USER'])+',password='+json.dumps(kit.ENV['E2E_PASSWORD'])+'});return true')
                deadline=time.monotonic()+30
                while run.call('return AccountView.active.busy and "busy" or "done"')=='busy':
                    if time.monotonic()>deadline: raise TimeoutError('real server sign-in')
                    time.sleep(.2)
                run.call('assert(AccountView.active.state.signedIn,AccountView.active.error and AccountView.active.error[1]);AccountView.active:close();HomeHost.show();return true')
            else:
                import hashlib
                key=hashlib.md5(kit.ENV['E2E_KOSYNC_PASSWORD'].encode()).hexdigest()
                run.call('local p=assert(bookorbit(liveUI()));p.settings.server_url='+json.dumps(('http://localhost:'+kit.ENV['BOFAULT_PORT'])+'/api/v1')+';p.settings.username='+json.dumps(kit.ENV['E2E_KOSYNC_USER'])+';p.settings.userkey='+json.dumps(key)+';G_reader_settings:saveSetting("bookorbit",p.settings);G_reader_settings:flush();p:openCatalogBrowser(true);return true')
            run.attach()
            for name, tags in SCENARIOS.items():
                if name!='full-refresh-contention':
                    delays[0]['ms']=150;proxy.state.set_rules(delays)
                if args.tag in tags and (not args.scenario or args.scenario==name): run.run(name)
        finally:
            capture.terminate();capture.wait(timeout=10)
            run.logs();run.events.close();proxy.shutdown()

if __name__ == '__main__':
    main()
