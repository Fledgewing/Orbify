# SPDX-License-Identifier: MIT
"""Production-adapter parity cases, dispatched only by release.py's existing harness.

Navigation entry points may arrange a precondition. A control under test is always
activated by Android input at its painted bounds, never by a Lua callback.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path


# jdb reports an exception event as its class, where it will be caught and the
# throwing frame. Keep only those names and line numbers: never a message,
# value or thread name.
EXCEPTION_EVENT = re.compile(r'Exception occurred: ([\w.$]+) \((?:to be caught at: ([\w.$<>-]+)\(\), line=(-?\d+)[^)]*|uncaught)\)'
                             r'"thread=[^"]*", ([\w.$<>-]+)\(\), line=(-?\d+)')
COMPANION = 'net.fledgewing.orbitcompanion'


def exception_event(line):
    m = EXCEPTION_EVENT.search(line)
    if not m or COMPANION not in (m.group(2) or '')+m.group(4):
        return None
    short = lambda name: name.removeprefix(COMPANION+'.')
    caught = f'{short(m.group(2))}:{m.group(3)}' if m.group(2) else 'uncaught'
    return f'{m.group(1).rsplit(".",1)[-1]} at {short(m.group(4))}:{m.group(5)} caught {caught}'


class CompanionExceptions:
    """Records where the debuggable companion throws during one step.

    Swallowed exceptions surface only as a generic error kind; the location is
    the evidence that separates a product defect from a harness problem. The
    watcher (ExceptionTrace.java) never suspends a companion thread: jdb's
    suspend-all catch once left orbit-bulk parked at a throw for the rest of a run."""

    def __init__(self, run):
        self.run, self.found, self.process, self.port = run, [], None, None

    def __enter__(self):
        home = os.environ.get('JAVA_HOME')
        java = (home and shutil.which(os.path.join(home, 'bin', 'java'))) or shutil.which('java')
        pid = (self.run.device.shell('pidof', COMPANION) or '').split()
        if not java or not pid:
            self.found.append('trace unavailable')
            return self
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            self.port = s.getsockname()[1]
        self.run.device.adb('forward', f'tcp:{self.port}', f'jdwp:{pid[0]}')
        self.process = subprocess.Popen([java, str(Path(__file__).with_name('ExceptionTrace.java')), str(self.port)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        armed = threading.Event()

        def read():
            for line in self.process.stdout:
                if 'Set all java.lang.Throwable' in line:
                    armed.set()
                event = exception_event(line)
                if event and event not in self.found:
                    self.found.append(event)
            armed.set()
        threading.Thread(target=read, daemon=True).start()
        if not armed.wait(30):
            self.found.append('trace not armed')
        return self

    def send(self, command):
        try:
            self.process.stdin.write(command+'\n')
            self.process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass

    def __exit__(self, *exc):
        if self.process:
            self.send('exit')
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        if self.port:
            try:
                self.run.device.adb('forward', '--remove', f'tcp:{self.port}')
            except subprocess.CalledProcessError:
                pass
        return False

    def summary(self):
        return '; '.join(self.found[:8]) or 'none'


def quoted(value):
    # Lua 5.1 accepts UTF-8 source strings, but not JSON Unicode escapes.
    return json.dumps(value, ensure_ascii=False)


def call(run, code):
    return run.call(code)


def wait(run, code, message, timeout=30):
    deadline = time.monotonic() + timeout
    while call(run, code) != 'ready':
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        time.sleep(.2)


def tap(run, *, id=None, text=None):
    point=locate(run, id=id, text=text)
    # Readiness polling emits no input. There is exactly one native tap.
    run.device.shell('input', 'tap', str(point['x']), str(point['y']))
    delivered(run, point['input'], 'tap')


def tap_open_book(run, text, message, timeout=30):
    # A book tap retires Home before KOReader's reader coroutine has a document,
    # so for that moment no plugin owner exists and the driver answers
    # "plugin not loaded" (driver.lua:34). That state means the reader is still
    # loading; any other driver failure is real. One native tap, no retry.
    # "Ready" means the driver itself resolved the new reader's own plugin: a
    # document alone was seen before that owner existed, and the next call
    # then hit the gap (parity run 48743147976). Delivery is awaited across the
    # same gap.
    point=locate(run, text=text)
    run.device.shell('input', 'tap', str(point['x']), str(point['y']))
    wait_reader(run, READER_OWNED, message, timeout)
    wait_reader(run, 'return ReleaseE2e.settled('+str(int(point['input']))+')', 'KOReader did not receive the tap', 10)


READER_OWNED=('local R=require("apps/reader/readerui").instance;'
              'return R and R.document and plugin==R.orbit and "ready" or "pending"')


def wait_reader(run, code, message, timeout=30):
    """[wait] across a book opening. Home has retired and the reader has no document yet, so
    no plugin owner exists and the driver answers "plugin not loaded" (driver.lua:34): the
    reader is still loading, which is "pending". Any other driver failure is real."""
    deadline=time.monotonic()+timeout
    while True:
        try:
            if call(run, code)=='ready':return
        except RuntimeError as error:
            if not str(error).endswith('plugin not loaded'):raise
        if time.monotonic()>=deadline:raise AssertionError(message)
        time.sleep(.2)


def locate(run, *, id=None, text=None):
    deadline=time.monotonic()+15
    while True:
        try:
            point = json.loads(call(run, 'return ReleaseE2e.control(' +
                (quoted(id) if id else 'nil') + ',' + (quoted(text) if text else 'nil') + ')'))
            break
        except RuntimeError as error:
            if not str(error).endswith('missing painted control'):raise
            if time.monotonic()>=deadline:
                raise AssertionError('painted control did not become available') from None
            time.sleep(.2)
    return point


def delivered(run, before, what):
    # adb input returns before KOReader dispatches the event. Wait until the
    # dispatcher has handled it and its deferred callbacks have run, so a
    # following assertion observes the result instead of racing it.
    wait(run, 'return ReleaseE2e.settled('+str(int(before))+')', 'KOReader did not receive the '+what, 10)


def inputs(run):
    return int(call(run, 'return ReleaseE2e.input.count'))


def press(run, x, y, what='tap'):
    before = inputs(run)
    run.device.shell('input', 'tap', str(int(x)), str(int(y)))
    delivered(run, before, what)


def key(run, code):
    before = inputs(run)
    run.device.shell('input', 'keyevent', code)
    delivered(run, before, code)


def swipe_left(w, h):
    # A leftward swipe across the visible screen; fixed coordinates fall outside small emulators.
    return [str(int(w*.85)), str(int(h*.5)), str(int(w*.15)), str(int(h*.5)), '350']


def turn_page(run):
    # KOReader's default forward tap zone: right side, vertical middle.
    size = json.loads(call(run, 'return require("json").encode({w=Device.screen:getWidth(),h=Device.screen:getHeight()})'))
    press(run, size['w']*.9, size['h']*.5, 'page tap')


def home(run):
    call(run, 'if AccountView.active then AccountView.active:close() end;'
         'while SettingsView.active do local v=SettingsView.active;v.onBack=nil;v:close() end;'
         'ReaderPanel.close();FinishUI.closeSheet();PositionPrompt.close();if StorageUI.active then StorageUI.active:onClose() end;'
         'local u=liveUI();if u and u.document then u:onClose() end;ReleaseE2e.home();return true')
    run.device.wait_projection()


def catalog(run, page=False, immediate=False):
    call(run, 'HomeHost.active:showList("Library","all",{sort="title"});return true')
    if immediate:
        call(run, 'local r=HomeHost.active.list_result;assert(not r.pending and r.items and #r.items>0,"cached first paint waited for transport");return true')
    run.device.wait_projection()
    state = json.loads(call(run, 'return ReleaseE2e.list()'))
    assert state['keys'] and state['total'] >= 400, 'connected catalog is empty or incomplete'
    if page:
        assert state['next'], 'catalog has no next page'
        tap(run, text='Next')
        run.device.wait_projection()
        following = json.loads(call(run, 'return ReleaseE2e.list()'))
        assert following['keys'] and following['keys'] != state['keys'], 'page tap did not advance catalog'
        assert following['offset'] > state['offset'], 'page offset did not advance'
        return following
    return state


def connect_library(run):
    home(run)
    call(run, 'local a=AccountView.read();assert(a.signedIn,"account not connected");return true')
    # The explicit refresh command must be reachable through a real control.
    previous=run.status()
    call(run,'plugin:showSettings("library");return true')
    id=call(run,'for i,r in ipairs(SettingsView.active.make()) do if r.text=="Full refresh" then return "setting-"..i end end;error("Full refresh control missing")')
    tap(run,id=id)
    run.wait(lambda s: s.get('run') and s['run']!=previous.get('run') and s.get('running')
        and s['starts']>previous['starts'],30)
    run.done()
    home(run)
    catalog(run, page=True)


def cache_first(run):
    home(run)
    expected = catalog(run, page=True)
    call(run, 'HomeHost.active:onClose();return true')
    run.proxy.state.set_rules([{'match': {'path': '^/'}, 'action': 'delay', 'ms': 10000}])
    try:
        started = time.monotonic()
        actual = catalog(run, page=True, immediate=True)
        elapsed = time.monotonic() - started
        assert actual['keys'] == expected['keys'], 'cached last page changed'
        run.events.write(quoted({'scenario': run.name, 'event': 'list-open', 'seconds': round(elapsed, 3)})+'\n')
        run.events.flush()
    finally:
        run.proxy.state.set_rules(run.delays)


def offline_library(run):
    home(run)
    before = catalog(run, page=True)
    run.proxy.state.set_rules([{'match': {'path': '^/'}, 'action': 'drop'}])
    try:
        home(run)
        after = catalog(run, page=True)
        assert after['keys'] == before['keys'], 'offline navigation lost saved catalog'
        assert after['total'] == before['total'], 'offline catalog count changed'
    finally:
        run.proxy.state.set_rules(run.delays)


def normal_refresh(run):
    home(run)
    before = catalog(run)
    stamp=int(call(run,'return Library.catalogSnapshot().at or 0'))
    starts = run.status()['starts']
    old_run = run.status().get('run')
    call(run, 'assert(Library.refreshCatalog("refresh",false));return true')
    run.wait(lambda s: s.get('run') and s['run'] != old_run, 30)
    run.done(announce=False)
    after = catalog(run)
    assert after['keys'] == before['keys'], 'incremental refresh discarded saved page'
    assert after['total'] == before['total'], 'incremental refresh lost books'
    assert run.status()['starts'] == starts, 'incremental refresh announced Full refresh'
    call(run,'assert(tonumber(Library.catalogSnapshot().at or 0)>'+str(stamp)+',"catalog publication stamp did not advance");return true')


def home_touch(run):
    home(run)
    old=call(run,'local s=Library.settings.read("last_sleep_sync") or {};return tostring(s.at)..":"..tostring(s.reason)')
    tap(run,id='home-refresh')
    wait(run,'local s=Library.settings.read("last_sleep_sync") or {};return s.reason=="menu_sync" and tostring(s.at)..":"..tostring(s.reason)~='+quoted(old)+' and "ready" or "pending"','Home sync tap did not complete',35)
    call(run,'assert(Library.settings.read("last_sleep_sync").ok,"Home sync reported failure");return true')
    wait(run,'return UI:getTopmostVisibleWidget()==HomeHost.active and "ready" or "pending"','Home sync did not restore Home',10)
    # More -> Browse library proves both real hit regions, not merely their callbacks.
    tap(run, text='⋯')
    tap(run, text='Browse library')
    wait(run,'return StorageUI.active and StorageUI.active.mode=="browse" and "ready" or "pending"','Browse tap did not open library roots')
    tap(run,text='All books')
    run.device.wait_projection()
    call(run, 'assert(HomeHost.active.list_layout,"All books tap ignored");return true')
    home(run)
    before = int(call(run, 'return HomeHost.active.index'))
    swiped = inputs(run)
    size = json.loads(call(run, 'return require("json").encode({w=Device.screen:getWidth(),h=Device.screen:getHeight()})'))
    run.device.shell('input', 'swipe', *swipe_left(size['w'], size['h']))
    delivered(run, swiped, 'Home swipe')
    wait(run, 'return HomeHost.active.index~='+str(before)+' and "ready" or "pending"', 'Home swipe ignored')
    tap(run, text='BookSync settings')
    call(run, 'assert(SettingsView.active and top()==SettingsView.active.dialog,"settings tap ignored");return true')
    tap(run, id='back')
    call(run, 'assert(top()==HomeHost.active,"settings Back did not restore Home");return true')


def swipe_up_from_bottom(w, h):
    # Starts inside the bottom eighth (HomePlan.EDGE) and ends mid-screen.
    return [str(int(w*.5)), str(int(h*.95)), str(int(w*.5)), str(int(h*.45)), '350']


def settings_touch(run):
    # Fixed stress sequence, not retries: any failed tap aborts the case.
    for _ in range(3):
        settings_pass(run)
    # A bottom-edge swipe up goes Home from Settings and from a Settings subpage (one shared rule).
    size = json.loads(call(run, 'return require("json").encode({w=Device.screen:getWidth(),h=Device.screen:getHeight()})'))
    for group in ('nil', quoted('sync')):
        home(run)
        call(run, 'plugin:showSettings('+group+');assert(SettingsView.active and top()==SettingsView.active.dialog,"settings did not open");return true')
        swiped = inputs(run)
        run.device.shell('input', 'swipe', *swipe_up_from_bottom(size['w'], size['h']))
        delivered(run, swiped, 'bottom-edge swipe up')
        wait(run, 'return top()==HomeHost.active and "ready" or "pending"', 'bottom-edge swipe up did not go Home from Settings', 10)
    home(run)


def settings_pass(run):
    home(run)
    for screen in ('sync','library','reading','home','sleep','updates','about'):
        call(run, 'plugin:showSettings();return true')
        # Setup and About both use the info icon. Resolve the group's actual
        # label, then locate that label in the painted page, not a live re-read
        # whose optional setup row can shift the numeric indices.
        label=call(run,'for _,r in ipairs(plugin:menuItems()) do if r.settings_group=='+quoted(screen)+' then return r.text end end;error("group absent")')
        for _page in range(4):
            id=call(run,'local d=SettingsView.active.dialog;for i=1,12 do local id="setting-"..i;local b=d:getButtonById(id);if b and b.text=='+quoted(label)+' then return id end end;return "absent"')
            if id!='absent':break
            call(run,'local b=SettingsView.active.dialog:getButtonById("next");assert(b and b.enabled,"settings group not on any page");return true')
            offset=int(call(run,'return SettingsView.active.offset'))
            tap(run,id='next')
            wait(run,'return SettingsView.active.offset>'+str(offset)+' and "ready" or "pending"','settings root next ignored',5)
        else:raise AssertionError('settings group absent from four bounded pages')
        tap(run, id=id)
        wait(run,'return SettingsView.active and SettingsView.active.screen=="settings-'+screen+'" and "ready" or "pending"','settings '+screen+' tap did not open its group',5)
        while call(run, 'local b=SettingsView.active.dialog:getButtonById("next");return b and b.enabled and "more" or "done"') == 'more':
            before = int(call(run, 'return SettingsView.active.offset'))
            tap(run, id='next')
            call(run, 'assert(SettingsView.active.offset>'+str(before)+',"settings next ignored");return true')
        tap(run, id='back')
        call(run, 'assert(SettingsView.active.screen=="settings","Back did not return to settings");return true')
    tap(run, id='back')


def update_channels(run):
    call(run, 'plugin:showSettings("updates");return true')
    original = call(run, 'return Library.settings.read("update_channel")')
    labels = {'stable':'Stable','rc':'RC','preview':'Preview'}
    try:
        for index, (value, label) in enumerate(labels.items(), 1):
            tap(run, id='setting-2')
            tap(run, id='setting-'+str(index))
            call(run, 'assert(Library.settings.read("update_channel")=='+quoted(value)+',"channel tap ignored");return true')
        tap(run, id='back')
        home(run)
        run.device.shell('am','force-stop','org.koreader.launcher')
        run.device.shell('am','start','-n','org.koreader.launcher/.MainActivity')
        run.device.wait_driver(45);run.device.wait_companion(30)
        run.track_apps();run.attach()
        call(run, 'plugin:showSettings("updates");assert(Library.settings.read("update_channel")=="preview","changed channel was lost on restart");return true')
    finally:
        call(run, 'Library.settings.write("update_channel",'+quoted(original)+');return true')
    tap(run, id='back')
    tap(run, id='back')


def open_reader(run, path="/storage/emulated/0/Books/001 Seedfall.epub"):
    home(run)
    # Generated by run.setup from Stage 0's fixed EPUB bytes, not a real user's file.
    call(run, 'local h=HomeHost.active;assert(Library.open({local_path='+quoted(path)+'}));if h and HomeHost.active==h then UI:close(h) end;return true')
    wait_reader(run, 'local u=liveUI();return u and u.document and u.document.file=='+quoted(path)+' and u.document.info and (u.document.info.number_of_pages or 0)>1 and "ready" or "pending"', 'book did not open')


def reader_restart(run):
    open_reader(run)
    before = call(run, 'return liveUI().document:getXPointer()')
    turn_page(run)
    wait(run, 'return liveUI().document:getXPointer()~='+quoted(before)+' and "ready" or "pending"', 'page tap ignored')
    position = call(run, 'return liveUI().document:getXPointer()')
    call(run, 'liveUI():onClose();ReleaseE2e.home();return true')
    run.device.shell('am', 'force-stop', 'org.koreader.launcher')
    run.device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
    run.device.wait_driver(45)
    run.device.wait_companion(30)
    run.track_apps()
    run.attach()
    open_reader(run)
    call(run, 'assert(liveUI().document:getXPointer()=='+quoted(position)+',"saved reading position lost");liveUI():onClose();ReleaseE2e.home();return true')
    home(run)


def refresh_reading(run):
    home(run)
    started=run.start()
    open_reader(run, '/storage/emulated/0/Books/019 Standalone 08.epub')
    assert run.status().get('running'), 'refresh did not overlap foreground reading'
    position = call(run, 'return liveUI().document:getXPointer()')
    # Android's approved BulkWork checkpoint pauses transfers while reading;
    # catalog snapshots are memo-only then. Prove actual reader work and quiet
    # focus, then require the original run to finish after foreground departure.
    for _ in range(2):
        turn_page(run)
        wait(run,'return liveUI().document:getXPointer()~='+quoted(position)+' and "ready" or "pending"','refresh blocked a page turn')
        position=call(run,'return liveUI().document:getXPointer()')
        call(run,'assert(UI:getTopmostVisibleWidget()==liveUI() and not Badge.widget,"refresh took reader focus");return true')
    time.sleep(2)
    call(run, 'local u=liveUI();assert(u and u.document,"refresh closed book");assert(u.document:getXPointer()=='+quoted(position)+',"refresh moved reading position");assert(not Badge.widget,"refresh covered reader");assert(UI:getTopmostVisibleWidget()==u,"refresh took reader focus");u:onClose();ReleaseE2e.home();return true')
    home(run)
    finished=run.done(announce=False)
    assert finished['run']==started['run'], 'reader departure replaced the refresh run'


def signout_touch(run):
    home(run)
    call(run, 'AccountView.open();return true')
    wait(run, 'local a=AccountView.active;return a and not a.state.pending and a.state.signedIn and "ready" or "pending"', 'signed-in summary not available')
    tap(run, id='signout')
    tap(run, id='keep')
    call(run, 'assert(AccountView.active.state.signedIn and AccountView.active.page=="summary","cancel signed reader out");return true')
    tap(run, id='signout')
    tap(run, id='confirm')
    wait(run, 'local a=AccountView.active;return a and not a.busy and not a.state.signedIn and "ready" or "pending"', 'sign-out did not finish')
    call(run, 'AccountView.active:close();return true')
    open_reader(run, '/storage/emulated/0/Books/023 Standalone 12.epub')
    call(run, 'assert(liveUI().document,"sign-out lost downloaded book");liveUI():onClose();ReleaseE2e.home();return true')
    home(run)


def file_shape(record):
    # Shape only: counts and path classes, never a title, path, hash or address.
    import re
    hashes=re.findall(rb'\["fileHash"\]="([^"]*)"',record)
    paths=re.findall(rb'\["devicePath"\]="([^"]*)"',record)
    def kind(p):
        if p.startswith((b'/',b'\\')):return 'absolute'
        if re.match(rb'^[A-Za-z]:',p):return 'drive'
        parts=[x for x in re.split(rb'[/\\]',p) if x]
        if any(x in (b'.',b'..') for x in parts):return 'dot'
        if any(len(x)>255 for x in parts):return 'long'
        return 'relative'
    return {'format_fields':len(re.findall(rb'\["format"\]=',record)),
            'formats':sorted({f.decode('latin-1').lower()[:8] for f in re.findall(rb'\["format"\]="([^"]*)"',record)}),
            'hashes':len(hashes),'valid_hashes':sum(bool(re.fullmatch(rb'[0-9a-fA-F]{32}',h)) for h in hashes),
            'paths':sorted({kind(p) for p in paths}),'path_count':len(paths)}


def cached_files(run, target):
    import sqlite3
    import subprocess
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        source='/storage/emulated/0/koreader/settings/orbit-cache/orbit.db'
        try:
            run.device.adb('pull',source,root/'orbit.db')
        except subprocess.CalledProcessError:
            return {'cache':'unreadable'}
        for suffix in ('-wal','-shm'):
            try:run.device.adb('pull',source+suffix,root/('orbit.db'+suffix))
            except subprocess.CalledProcessError:pass
        db=sqlite3.connect(root/'orbit.db')
        try:
            needle=('["title"]='+json.dumps(target)).encode('latin-1')
            rows=[(item or b'',detail) for item,detail in db.execute('SELECT item,detail FROM books')
                  if needle in (item or b'') or needle in (detail or b'')]
        finally:db.close()
    if len(rows)!=1:return {'rows':len(rows)}
    item,detail=rows[0]
    return {'detail':None if detail is None else file_shape(detail),'item':file_shape(item)}


def acquire_book(run, target):
    home(run)
    # Raw files seeded by setup are not account-owned downloads. Acquire one
    # through the real library first so the On device projection has a real row.
    call(run,'HomeHost.active:showList("Library","all",{sort="title"});return true')
    run.device.wait_projection()
    for _ in range(8):
        if call(run,'for _,r in ipairs(HomeHost.active.list_result.items or {}) do if r.title=='+quoted(target)+' then return "found" end end;return "absent"')=='found':break
        call(run,'assert(HomeHost.active.list_result.next,"download fixture absent from catalog");return true')
        tap(run,text='Next');run.device.wait_projection()
    else:raise AssertionError('download fixture absent from bounded catalog pages')
    call(run,'local h=HomeHost.active;for _,r in ipairs(h.list_result.items) do if r.title=='+quoted(target)+' then ReleaseE2e.acquisition={key=r.key,available=h.caps.download,login=AccountPlan.login(h.account or {},"opds").available,local_file=not not r.local_path};return true end end;error("acquisition row disappeared")')
    with CompanionExceptions(run) as trace:
        tap(run,text=target)
        try:
            wait(run,'local w=top();return type(w.title)=="string" and w.title:find("Download",1,true)==1 and w.buttons and "ready" or "pending"','book tap did not open download choices')
        except AssertionError as error:
            failure=error
        else:
            failure=None
    if failure:
        raise AssertionError(f'{failure}; cached record {cached_files(run,target)}; companion exceptions {trace.summary()}') from None
    point=json.loads(call(run,'assert(top().buttons[1][1].text:lower():find("epub",1,true));return ReleaseE2e.control(nil,top().buttons[1][1].text)'))
    run.device.shell('input','tap',str(point['x']),str(point['y']))
    delivered(run,point['input'],'format tap')
    wait(run,'local u=liveUI();return u and u.document and u.doc_props and u.doc_props.title=='+quoted(target)+' and "ready" or "pending"','download did not open the acquired EPUB',60)
    return call(run,'return liveUI().document.file')


def book_open_touch(run):
    target="Standalone 100"
    acquire_book(run,target)
    home(run)
    call(run, 'HomeHost.active:showList("On device","on-device",{sort="title"});return true')
    run.device.wait_projection()
    call(run, 'local found=false;for _,r in ipairs(HomeHost.active.list_result.items or {}) do if r.title=='+quoted(target)+' and r.local_path then found=true end end;assert(found,"On device lost the acquired book");return true')
    tap_open_book(run, target, 'book card tap did not open EPUB')
    call(run, 'assert(UI:getTopmostVisibleWidget()==liveUI(),"book tap left a covering screen");liveUI():onClose();ReleaseE2e.home();return true')
    home(run)


def home_editor_touch(run):
    for how in ('done', 'back'):
        home(run)
        tap(run, text='⋯')
        tap(run, text='Edit Home')
        call(run, 'assert(top().name=="booksync_home_editor","Edit Home tap ignored");return true')
        if how == 'done':
            tap(run, text='Done')
        else:
            key(run, 'KEYCODE_BACK')
        call(run, 'assert(top()==HomeHost.active,"editor exit retained focus");return true')
        run.device.wait_projection()
        tap(run, text='Search')
        call(run, 'local found=false;for _,e in ipairs(UI._window_stack) do if e.widget.title=="Search library" then found=true end end;assert(found,"Home lost touch after editor exit");return true')
        key(run, 'KEYCODE_BACK')
        key(run, 'KEYCODE_BACK')
    home_editor_controls(run)



def home_editor_controls(run):
    home(run)
    call(run,'ReleaseE2e.editor_layout=Layout.copy(HomeHost.document());assert(HomeEditor.save(Layout.default()));return true')
    try:
        home(run)
        trips=int(call(run,'return HomeHost.active.metrics.roundTrips'))
        tap(run,text='⋯');tap(run,text='Edit Home')
        tap(run,text='Add widget')
        call(run,'assert(top().picker==1,"widget picker tap ignored");return true')
        tap(run,text='Close')
        call(run,'assert(not top().picker,"picker Close tap ignored");return true')
        point=json.loads(call(run,'local p=Layout.editorPage(top().model.document,1).placements[1];return ReleaseE2e.control(nil,HomeEditor.title(p).." · "..p.w.."×"..p.h)'))
        run.device.shell('input','tap',str(point['x']),str(point['y']))
        delivered(run,point['input'],'widget tap')
        wait(run,'return top().model.selected=="resume" and "ready" or "pending"','widget selection tap ignored')
        revision=int(call(run,'return top().model.document.revision'))
        tap(run,text='↓')
        wait(run,'return top().model.document.revision=='+str(revision+1)+' and "ready" or "pending"','editor Down tap ignored')
        tap(run,text='↑')
        wait(run,'return top().model.document.revision=='+str(revision+2)+' and "ready" or "pending"','editor Up tap ignored')
        tap(run,text='Size')
        wait(run,'local p=Layout.editorPage(top().model.document,1).placements[1];return p.w==4 and p.h==2 and "ready" or "pending"','editor Size tap did not select its next legal span')
        call(run,'assert(top().metrics.network==0 and top().metrics.roundTrips==0 and HomeHost.active.metrics.roundTrips=='+str(trips)+',"editor controls performed background reads");return true')
        tap(run,text='Done')
        run.device.wait_projection()
        call(run,'assert(Layout.editorPage(HomeHost.document(),1).placements[1].h==2,"editor Done lost resized widget");return true')
    finally:
        call(run,'local w=top();if w and w.name=="booksync_home_editor" then UI:close(w) end;assert(HomeEditor.save(ReleaseE2e.editor_layout));ReleaseE2e.editor_layout=nil;return true')
        home(run)


def partial_refresh_saved_pages(run):
    home(run)
    before = catalog(run, page=True)
    run.delays[0]['ms'] = 1800
    run.proxy.state.set_rules(run.delays)
    run.before_finishes = run.status()['finishes']
    checkpoint=run.start()
    run.wait(lambda s: 15 <= (s.get('pct') or 0) < 85, 90)
    run.stop_companion()
    run.proxy.state.set_rules([{'match': {'path': '^/'}, 'action': 'drop'}])
    try:
        run.device.shell('am', 'start', '-n', 'net.fledgewing.orbitcompanion/.LauncherActivity')
        run.device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
        run.device.wait_driver(30)
        home(run)
        saved = catalog(run, page=True)
        assert saved['keys'] == before['keys'], 'interrupted refresh discarded saved page'
        assert saved['total'] == before['total'], 'partial generation replaced complete catalog'
    finally:
        run.delays[0]['ms'] = 150
        run.proxy.state.set_rules(run.delays)
    # Retire the dead admission before explicitly resuming, as in the original
    # resume case. Cached navigation above must work during that liveness window.
    run.wait(lambda s:not s.get('active'),105,allow_pause=True)
    call(run, 'Library.networkRestored();return true')
    run.wait(lambda s:s.get('run')!=checkpoint.get('run') and s.get('running'),30,allow_pause=True)
    run.done(announce=False, allow_pause=True)


def sync_progress(run):
    open_reader(run, '/storage/emulated/0/Books/020 Standalone 09.epub')
    turn_page(run)
    count = len(run.proxy.state.entries)
    completed=int(call(run,'return ReleaseE2e.sync_completed'))
    call(run,'assert(ReaderPanel.show(liveUI(),"reader-top-panel"));return true')
    tap(run,text='Sync')
    wait(run,'return ReleaseE2e.sync_completed>'+str(completed)+' and "ready" or "pending"','Sync control did not complete',35)
    call(run,'assert(ReleaseE2e.sync_ok,"position delivery failed");return true')
    assert any(e['method'] == 'PUT' and '/syncs/progress' in e['path'] and e['status'] == 200
               for e in run.proxy.state.entries[count:]), 'position was not accepted by Stage 0'
    key(run, 'KEYCODE_BACK')
    call(run, 'assert(UI:getTopmostVisibleWidget()==liveUI(),"Sync did not retain the reader");liveUI():onClose();ReleaseE2e.home();return true')
    home(run)


def sleep_sync(run, offline=False, quick=False, path="/storage/emulated/0/Books/021 Standalone 10.epub", move=None):
    open_reader(run, path)
    if move: call(run, move+';return true')
    turn_page(run)
    before = call(run, 'return liveUI().document:getXPointer()')
    count = len(run.proxy.state.entries)
    if offline:
        run.device.shell('svc', 'wifi', 'disable')
        run.device.shell('svc', 'data', 'disable')
        wait(run, 'return not NetworkMgr:isConnected() and "ready" or "pending"', 'emulator did not go offline')
    try:
        with CompanionExceptions(run) as trace:
            run.device.shell('input', 'keyevent', 'KEYCODE_SLEEP')
            if not quick:time.sleep(2)
            run.device.shell('input', 'keyevent', 'KEYCODE_WAKEUP')
            run.device.shell('input', 'keyevent', 'KEYCODE_MENU')
            run.device.wait_driver(30)
            call(run, 'assert(liveUI().document:getXPointer()=='+quoted(before)+',"sleep lost reading position");return true')
            # Read the sole lifecycle owner's persisted snapshot, including while offline.
            try:
                wait(run, 'local u=liveUI();local s=Library.positionCached(u.document.file);return s and "ready" or "pending"',
                     'suspend did not persist position')
            except AssertionError as error:
                failure=error
            else:
                failure=None
        if failure:
            raise AssertionError(f'{failure}; companion exceptions {trace.summary()}') from None
    finally:
        if offline:
            run.device.shell('svc', 'wifi', 'enable')
            run.device.shell('svc', 'data', 'enable')
    call(run, 'ReleaseE2e.syncResult=nil;Library.syncCurrent(function(ok) ReleaseE2e.syncResult=ok and "ok" or "failed" end);return true')
    wait(run, 'return ReleaseE2e.syncResult and "ready" or "pending"', 'wake did not finish position delivery', 35)
    assert any(e['method'] == 'PUT' and '/syncs/progress' in e['path'] and e['status'] == 200
               for e in run.proxy.state.entries[count:]), 'sleep position was not delivered'
    call(run, 'assert(not PositionPrompt.current,"sleep replayed consent");liveUI():onClose();ReleaseE2e.home();return true')
    home(run)


def sleep_picker(run):
    home(run)
    saved = call(run, 'return Library.settings.read("sleep_from")')
    try:
        call(run, 'SettingsView.sleepChoices("sleep_from","libraries");return true')
        wait(run, 'local rows=SettingsView.active.make();return not (rows[2] and rows[2].pending) and "ready" or "pending"', 'sleep library choices did not publish')
        call(run, 'local v=SettingsView.active;assert(#v.make()<=8,"unbounded sleep choices");return true')
        # The first category row and six choices share the normal settings pager.
        before = call(run, 'return Library.settings.read("sleep_from")')
        tap(run, id='setting-2')
        call(run, 'assert(Library.settings.read("sleep_from")~='+quoted(before)+',"sleep choice tap ignored");return true')
        tap(run, id='back')
        run.proxy.state.set_rules([{'match': {'path': '^/'}, 'action': 'drop'}])
        call(run, 'SettingsView.sleepChoices("sleep_from","libraries");return true')
        wait(run, 'local rows=SettingsView.active.make();return not (rows[2] and rows[2].pending) and "ready" or "pending"', 'offline sleep choices lost cache')
        call(run, 'assert(#SettingsView.active.make()>1);return true')
        tap(run, id='back')
    finally:
        run.proxy.state.set_rules(run.delays)
        call(run, 'Library.settings.set("sleep_from",'+quoted(saved)+');return true')
    home(run)


def end_of_book(run):
    acquire_book(run,'Gearwind')
    wait(run,'local b=Library.nativeReader(liveUI());return b and b.key and "ready" or "pending"','acquired reader identity did not publish',30)
    call(run, 'local u=liveUI();assert(Library.readerGo(u,tostring(u.document:getPageCount()),false));return true')
    # Trigger the native end event with a real page tap, not FinishUI.showSheet.
    turn_page(run)
    wait(run, 'return FinishUI.sheet and not FinishUI.sheet.model.pending and "ready" or "pending"', 'end-of-book sheet did not appear')
    call(run, 'assert(FinishUI.sheet.model.series_key,"end card lost series");return true')
    # Mark/Undo are real bounded controls; their companion checkpoint outlives this sheet.
    # The shipping default automatically marks the book at EOF. Prove that
    # first, then exercise Undo -> Mark -> Undo through their real hit regions.
    wait(run,'return FinishUI.sheet.model.undo and "ready" or "pending"','automatic end-of-book finish did not persist')
    tap(run,text='Undo')
    wait(run,'return not FinishUI.sheet.model.undo and "ready" or "pending"','automatic finish Undo did not persist')
    tap(run,text='Mark as finished')
    wait(run, 'return FinishUI.sheet.model.undo and "ready" or "pending"', 'finish tap did not persist')
    tap(run, text='Undo')
    wait(run, 'return not FinishUI.sheet.model.undo and "ready" or "pending"', 'finish Undo did not persist')
    tap(run, text='View series')
    run.device.wait_projection()
    call(run, 'assert(HomeHost.active.series_key,"end-card Series tap ignored");return true')
    home(run)


def position_decision(run, accept, number, variant=None):
    path = '/storage/emulated/0/Books/'+f'{11+number:03d} Standalone {number:02d}.epub'
    open_reader(run,path)
    original_mode = call(run, 'return Library.settings.read("sync_mode")')
    try:
        call(run, 'Library.settings.set("sync_mode","orbismart");assert(Library.readerGo(liveUI(),"80",true));return true')
        # Capture valid native locators, rather than inventing engine-specific page offsets.
        remote = json.loads(call(run, 'local u=liveUI();return require("json").encode({document=u.doc_settings:readSetting("partial_md5_checksum"),progress=u.document:getXPointer(),percentage=.8,device="another reader",device_id="synthetic-peer",timestamp=os.time()+60})'))
        call(run, 'assert(Library.readerGo(liveUI(),"1",false));return true')
        before = call(run, 'return liveUI().document:getXPointer()')
        run.proxy.state.set_rules([{'match': {'method':'GET', 'path':'/syncs/progress/'+remote['document']+'$'},
            'action':'status','status':200,'body':quoted(remote)}])
        seen = len(run.proxy.state.entries)
        with CompanionExceptions(run) as trace:
            call(run, 'Library.syncCurrent(function() end);return true')
            try:
                wait(run, 'return PositionPrompt.current and "ready" or "pending"', 'remote-ahead consent never appeared', 35)
            except AssertionError as error:
                failure=error
            else:
                failure=None
        if failure:
            # Book-content digests only: which document the rule served versus what was asked.
            asked = [e['path'].rsplit('/',1)[-1][:8]+':'+e['action'] for e in run.proxy.state.entries[seen:]
                if e['method']=='GET' and '/syncs/progress/' in e['path']]
            raise AssertionError(f'{failure}; rule document {remote["document"][:8]}, progress reads {asked}; '
                f'companion exceptions {trace.summary()}') from None
        tap(run, text='Yes' if accept else 'No')
        wait(run, 'return not PositionPrompt.current and "ready" or "pending"', 'consent tap ignored')
        if accept:
            wait(run, 'return liveUI().document:getXPointer()~='+quoted(before)+' and "ready" or "pending"', 'accepted remote position was not applied')
        else:
            call(run, 'assert(liveUI().document:getXPointer()=='+quoted(before)+',"declined position moved reader");return true')
            call(run, 'ReleaseE2e.checked=false;Library.syncCurrent(function() ReleaseE2e.checked=true end);return true')
            wait(run, 'return ReleaseE2e.checked and "ready" or "pending"', 'repeat position check did not finish', 35)
            call(run, 'assert(not PositionPrompt.current,"declined consent replayed");return true')
            if variant == 'superseded':
                remote['timestamp'] += 120
                run.proxy.state.set_rules([{'match': {'method':'GET', 'path':'/syncs/progress/'+remote['document']+'$'},
                    'action':'status','status':200,'body':quoted(remote)}])
                call(run, 'ReleaseE2e.checked=false;Library.syncCurrent(function() ReleaseE2e.checked=true end);return true')
                wait(run, 'return ReleaseE2e.checked and "ready" or "pending"', 'redated position check did not finish', 35)
                call(run, 'assert(not PositionPrompt.current,"redating a declined place replayed consent");assert(Library.readerGo(liveUI(),"90",true));return true')
                remote['progress'] = call(run, 'return liveUI().document:getXPointer()')
                remote['percentage'] = .9
                remote['timestamp'] += 120
                call(run, 'assert(Library.readerGo(liveUI(),"1",false));return true')
                run.proxy.state.set_rules([{'match': {'method':'GET', 'path':'/syncs/progress/'+remote['document']+'$'},
                    'action':'status','status':200,'body':quoted(remote)}])
                call(run, 'Library.syncCurrent(function() end);return true')
                wait(run, 'return PositionPrompt.current and "ready" or "pending"', 'newer remote place did not supersede declined decision', 35)
                tap(run, text='No')
            elif variant == 'offline':
                run.device.shell('svc', 'wifi', 'disable')
                run.device.shell('svc', 'data', 'disable')
                # The server is gone too, not just the radio: the JIT sleep sync below turns Wi-Fi
                # back on by design, and must find no server rather than the future-dated place
                # that would retire the override as stale before the reconnect check.
                run.proxy.state.set_rules(json.loads((Path(__file__).resolve().parents[3]/'shared/fixtures/e2e/faults/offline.json').read_text())['rules'])
                wait(run, 'return not NetworkMgr:isConnected() and "ready" or "pending"', 'override fixture did not go offline')
                call(run, 'assert(Library.readerGo(liveUI(),"2",false));Library.readFromHere("e2e");return true')
                wait(run, 'return not ReadingSync.busy and "ready" or "pending"', 'offline override was not checkpointed', 35)
                call(run, 'ReleaseE2e.pending=nil;Library.positionCommand("sync.drain",{online=false},function(r) ReleaseE2e.pending=r.remaining end);return true')
                wait(run, 'return ReleaseE2e.pending and ReleaseE2e.pending>0 and "ready" or "pending"', 'offline override lost its durable lifecycle intent')
                run.device.shell('input', 'keyevent', 'KEYCODE_SLEEP')
                time.sleep(2)
                run.device.shell('input', 'keyevent', 'KEYCODE_WAKEUP')
                run.device.shell('input', 'keyevent', 'KEYCODE_MENU')
                run.device.wait_driver(30)
                chosen = call(run, 'return liveUI().document:getXPointer()')
                count = len(run.proxy.state.entries)
                remote['timestamp'] = int(time.time())-3600
                run.proxy.state.set_rules([{'match': {'method':'GET', 'path':'/syncs/progress/'+remote['document']+'$'},
                    'action':'status','status':200,'body':quoted(remote)}])
                run.device.shell('svc', 'wifi', 'enable')
                run.device.shell('svc', 'data', 'enable')
                wait(run, 'return NetworkMgr:isConnected() and "ready" or "pending"', 'override fixture did not reconnect')
                call(run, 'ReleaseE2e.checked=false;Library.syncCurrent(function() ReleaseE2e.checked=true end);return true')
                wait(run, 'return ReleaseE2e.checked and "ready" or "pending"', 'saved override did not drain', 35)
                assert any(e['method']=='PUT' and '/syncs/progress' in e['path'] and e['status']==200
                    for e in run.proxy.state.entries[count:]), 'offline override was not accepted after reconnect'
                call(run, 'local s=Library.positionCached(liveUI().document.file);assert(s and s.marker and s.marker.position=='+quoted(chosen)+',"drain lost chosen offline position");return true')
    finally:
        if variant == 'offline':
            run.device.shell('svc', 'wifi', 'enable')
            run.device.shell('svc', 'data', 'enable')
        run.proxy.state.set_rules(run.delays)
        # Closing the reader that open_reader left alone exits KOReader unless Home returns
        # in the same command (as home() does).
        call(run, 'Library.settings.set("sync_mode",'+quoted(original_mode)+');PositionPrompt.close();if liveUI() and liveUI().document then liveUI():onClose() end;ReleaseE2e.home();return true')
    home(run)


def copy_sleep_sync(run):
    # Server mutation is fixture preparation through the existing Stage-0 kit.
    # Device traffic still goes exclusively through Library and the real adapter.
    import kit
    path = acquire_book(run,'Frost Graft')
    turn_page(run)
    position = call(run, 'return liveUI().document:getXPointer()')
    call(run, 'liveUI():onClose();HomeHost.show();return true')
    rewritten = kit.rewrite('copy_refresh')
    call(run, 'Library.settings.set("keep_copies_current",true);return true')
    run.before_finishes = run.status()['finishes']
    run.start()
    run.done()
    call(run, 'Library.copiesTick("full refresh");return true')
    # Polling happens on the host, never on a KOReader paint or through file IO in Lua.
    target = run.out/'copy-refresh.epub'
    deadline = time.monotonic()+120
    while True:
        run.device.adb('pull', path, target)
        if kit.partial_md5(target.read_bytes()) == rewritten['new_hash']:
            break
        if time.monotonic() >= deadline:
            raise AssertionError('changed library copy was not replaced')
        time.sleep(.5)
    open_reader(run,path)
    call(run, 'assert(liveUI().document:getXPointer()=='+quoted(position)+',"copy replacement lost saved position");return true')
    # The server carries this reader's earlier place to the new hash (write-and-rename keeps the
    # book's history). One page is within the policy's 1% tolerance of it, so the companion rightly
    # treats it as the same place and sends nothing (PositionPolicy rule1). Read on well past it.
    sleep_sync(run, path=path, move='local u=liveUI();(u.paging or u.rolling):onGotoPage(math.floor(u.document:getPageCount()/2))')


def position_reading_gate(run):
    open_reader(run, '/storage/emulated/0/Books/017 Standalone 06.epub')
    import threading
    count = len(run.proxy.state.entries)
    document=call(run,'return liveUI().doc_settings:readSetting("partial_md5_checksum")')
    incoming=threading.Event()
    pick=run.proxy.state.pick
    def observe(method,path,query):
        rule=pick(method,path,query)
        if method=='GET' and path.endswith('/syncs/progress/'+document):incoming.set()
        return rule
    run.proxy.state.pick=observe
    run.proxy.state.set_rules([{'match': {'method': 'GET', 'path': '/syncs/progress/'+document+'$'},
                               'action': 'delay', 'ms': 5000}])
    try:
        call(run, 'ReleaseE2e.checked=false;Library.syncCurrent(function() ReleaseE2e.checked=true end);return true')
        assert incoming.wait(15),'late-result precondition never reached the proxy'
        call(run,'assert(not ReleaseE2e.checked,"position request settled before departure");liveUI():onClose();HomeHost.show();return true')
        wait(run, 'return ReleaseE2e.checked and "ready" or "pending"', 'departed position check never completed', 35)
        assert any(e['method'] == 'GET' and '/syncs/progress/' in e['path']
                   for e in run.proxy.state.entries[count:]), 'late-result test never reached transport'
        call(run, 'assert(not PositionPrompt.current,"late position consent covered Home");assert(UI:getTopmostVisibleWidget()==HomeHost.active,"late sync took focus");return true')
    finally:
        run.proxy.state.pick=pick
        run.proxy.state.set_rules(run.delays)


def first_run(run):
    # Reuse the native setup-flow UI reader without its acquisition/test adapter.
    from setup_flow import Walk
    w = Walk(run.device, run.out/'first-run')
    run.device.shell('am', 'start', '-W', '-n',
                     'net.fledgewing.orbitcompanion/.StatusActivity')
    w.wait(lambda: 'Use Full' in w.texts() or any(t.startswith('Setup:') for t in w.texts()),
           'companion entry did not expose mode/setup')
    if 'Use Full' in w.texts():
        w.tap('Use Full')
    else:
        w.tap(next(t for t in w.texts() if t.startswith('Setup:')))
    w.foreground('Setup')
    w.wait(lambda: 'Start' in w.texts(), 'fresh numbered setup plan')
    w.tap('Start')
    w.wait(lambda: (w.sample() or '').startswith('Android:') or 'Stop' in w.texts(), 'setup did not advance')
    if (w.sample() or '').startswith('Android:'):
        switch = next(n for n in w.ui().iter('node') if n.get('checkable') == 'true')
        if switch.get('checked') != 'true':
            w.tap_node(switch)
        w.back()
    w.wait(lambda: 'Stop' in w.texts(), 'Start tap did not start setup')
    saved_ids=next(n.text for n in w.prefs('setup_session') if n.get('name')=='ids')
    w.tap('Stop')
    w.wait(lambda: 'Fix next' in w.texts() and 'Stop' not in w.texts(), 'Stop tap did not return to the resumable checklist')
    stopped=w.prefs('setup_session')
    assert next(n.text for n in stopped if n.get('name')=='ids')==saved_ids, 'Stop discarded the setup plan'
    assert any(n.get('name')=='active' and n.get('value')=='false' for n in stopped), 'Stop kept setup navigation ownership'
    run.device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
    run.device.wait_driver(30)
    run.device.wait_companion(30)


def sleep_cover_pool(run):
    home(run)
    path='/sdcard/koreader/settings/orbit-sleep/pool.json'
    before=int(call(run,'return ReleaseE2e.sleep_count'))
    at=len(run.proxy.state.entries)
    call(run,'Library.sleepRefresh({reason="e2e",from="library",rules="",every="1",storage_limit_mb="512"});return true')
    wait(run,'return ReleaseE2e.sleep_count>'+str(before)+' and "ready" or "pending"','sleep cover worker did not finish',120)
    # Pool metadata includes account fields. Keep it in memory and never emit it
    # into release receipts, screenshots, XML or exception messages.
    pool=json.loads(run.device.shell('cat',path))
    items=pool.get('items',[])
    assert pool.get('source')=='library' and 1<=len(items)<=24, 'sleep worker did not publish its bounded library batch'
    for item in items:
        file=item.get('file','')
        assert file.startswith('covers/') and '..' not in file, 'sleep cover escaped its owned directory'
        run.device.shell('test','-s','/sdcard/koreader/settings/orbit-sleep/'+file)
    members=[e for e in run.proxy.state.entries[at:] if e['path'].endswith('/plugin/catalog/books')
        and e.get('query',{}).get('sort')=='recently_added']
    assert 1<=len(members)<=5, 'sleep cover selection repeated whole-library paging'
    expected=[(i['id'],i['file']) for i in items]
    run.proxy.state.set_rules([{'match':{'path':'^/'},'action':'drop'}])
    try:
        before=int(call(run,'return ReleaseE2e.sleep_count'))
        call(run,'Library.sleepRefresh({reason="e2e-offline",from="library",rules="",every="1",storage_limit_mb="512"});return true')
        wait(run,'return ReleaseE2e.sleep_count>'+str(before)+' and "ready" or "pending"','offline sleep cover work did not settle',60)
        retained=json.loads(run.device.shell('cat',path))
        assert [(i['id'],i['file']) for i in retained.get('items',[])]==expected, 'offline acquisition discarded the saved sleep pool'
    finally:
        run.proxy.state.set_rules(run.delays)


def restore_reverse(device, reverses):
    for remote, local in reverses:
        device.adb('reverse', remote, local)


def storage_full(run):
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    device = run.device
    source = Path(__file__).with_name('driver.lua').read_text()
    cache = '/dev/booksync-e2e'
    # Fill the data volume directly: /sdcard is a FUSE view of it that does not
    # implement fallocate.
    filler = '/data/local/tmp/.booksync-enospc'
    tail = '/data/user/0/net.fledgewing.orbitcompanion/cache/enospc-tail'
    enforcing = None
    rooted = False
    reverses = []
    try:
        # The existing Emulator has already rejected physical serials and checked
        # QEMU. Recheck after adbd changes before any privileged mutation.
        # adb root restarts adbd, which drops every adb reverse mapping and cuts
        # later scenarios off the local server. Keep them and put them back.
        reverses=[line.split()[1:3] for line in device.adb('reverse','--list').decode().splitlines() if len(line.split())>=3]
        device.adb('root');rooted=True
        device.adb('wait-for-device')
        restore_reverse(device,reverses)
        assert device.shell('getprop','ro.kernel.qemu') == '1', 'storage fault requires QEMU'
        data = device.shell('stat','-f','-c','%a:%S:%i','/data').split(':')
        data_device = device.shell('stat','-c','%d','/data')
        command_device = device.shell('stat','-c','%d','/dev')
        assert len(data)==3 and data_device != command_device, 'storage fault needs a separate RAM filesystem for the driver'
        # Guest fallocate reserves unwritten extents; only the small final dd
        # writes data to the sparse AVD image. Keep host headroom for metadata.
        assert shutil.disk_usage(run.out).free > 1024**3, 'host lacks room for the disposable AVD storage fault'
        enforcing = device.shell('getenforce')
        device.shell('setenforce','0')
        device.shell('mkdir','-p',cache)
        device.shell('chmod','777',cache)
        device.shell('run-as','net.fledgewing.orbitcompanion','test','-x',cache)
        # Move this same file-command transport to Android's existing RAM filesystem.
        # Otherwise ENOSPC would destroy the oracle before testing the companion.
        with tempfile.TemporaryDirectory() as directory:
            staged=Path(directory)/'driver.lua'
            needle='local base="/sdcard/koreader/e2e-"'
            assert source.count(needle)==1
            staged.write_text(source.replace(needle,'local base="'+cache+'/e2e-"'))
            device.push(staged,'/sdcard/koreader/patches/2-booksync-e2e.lua')
        device.shell('am','force-stop','org.koreader.launcher')
        device.command_dir=cache
        device.shell('am','start','-n','org.koreader.launcher/.MainActivity')
        device.wait_driver(45);device.wait_companion(30);run.track_apps();run.attach()
        home(run)
        before=catalog(run,page=True)
        # Re-sample after startup and publication; leave the final allocation to
        # dd so there is an observed ENOSPC rather than an assumed free-space size.
        free,block=map(int,device.shell('stat','-f','-c','%a:%S','/data').split(':'))
        device.shell('fallocate','-l',str(max(0,free*block-1024**2)),filler)
        try:
            device.shell('run-as','net.fledgewing.orbitcompanion','dd',
                         'if=/dev/zero','of='+tail,'bs=4096','count=512')
        except subprocess.CalledProcessError as error:
            details=(error.output or b'')+(error.stderr or b'')
            assert b'No space left' in details, 'storage fault did not produce ENOSPC'
        else:
            raise AssertionError('storage fault did not exhaust the disposable data volume')
        call(run,'Library.fullRefresh();return true')
        wait(run, 'local s=Library.catalogSnapshot();local w=top();local t=tostring(s.pause_label or w and w.text or ""):lower();return (t:find("space",1,true) or t:find("storage",1,true)) and "ready" or "pending"',
             'full storage did not report a bounded storage failure',45)
        # Free the fault files before asking SQLite to reopen a cached window.
        device.shell('rm','-f',filler,tail)
        home(run)
        after=catalog(run,page=True)
        assert after['keys']==before['keys'] and after['total']==before['total'], 'storage failure discarded saved catalog'
    finally:
        if rooted:
            device.shell('rm','-f',filler,tail)
            if device.command_dir==cache:
                try:
                    device.adb('pull',cache+'/release-events.jsonl',run.out/'storage-full-native-events.jsonl')
                except subprocess.CalledProcessError:
                    # Evidence collection must not prevent restoring the AVD.
                    run.events.write(quoted({'scenario':run.name,'event':'storage-native-evidence-unavailable'})+'\n')
                    run.events.flush()
            with tempfile.TemporaryDirectory() as directory:
                staged=Path(directory)/'driver.lua';staged.write_text(source)
                device.push(staged,'/sdcard/koreader/patches/2-booksync-e2e.lua')
            device.shell('am','force-stop','org.koreader.launcher')
            device.command_dir='/sdcard/koreader'
            device.shell('rm','-rf',cache)
            if enforcing=='Enforcing':device.shell('setenforce','1')
            device.adb('unroot');device.adb('wait-for-device')
            restore_reverse(device,reverses)
            assert device.shell('getprop','ro.kernel.qemu')=='1', 'lost QEMU after storage cleanup'
            device.shell('am','start','-n','org.koreader.launcher/.MainActivity')
            device.wait_driver(45);device.wait_companion(30);run.track_apps();run.attach()
            call(run,'ReleaseE2e.mark("storage-fault-cleaned");return true')


def fresh_setup_install(run):
    from setup_build import prepare
    from setup_flow import review
    # Reuse the existing disposable acquisition fixture and native checklist.
    # No screenshot/XML dump of account fields enters release evidence.
    apk = prepare(run.out.parent/'android-setup-fixture', run.koreader, run.apksigner)
    review(run.device, apk, run.out/'fresh-setup-install', record_native=False)
    run.device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
    run.device.wait_driver(30)
    run.attach()
    call(run, 'ReleaseE2e.mark("fresh-setup-complete");return true')


SCENARIOS = {
    'first-run': first_run,
    'connect-library': connect_library,
    'normal-refresh': normal_refresh,
    'partial-refresh-saved-pages': partial_refresh_saved_pages,
    'cache-first': cache_first,
    'offline-library': offline_library,
    'home-touch': home_touch,
    'home-editor-touch': home_editor_touch,
    'book-open-touch': book_open_touch,
    'settings-touch': settings_touch,
    'update-channels': update_channels,
    'reader-restart': reader_restart,
    'refresh-reading': refresh_reading,
    'copy-sleep-sync': copy_sleep_sync,
    'sync-progress': sync_progress,
    'sleep-sync': sleep_sync,
    'sleep-sync-quick-wake': lambda run: sleep_sync(run,quick=True,path='/storage/emulated/0/Books/024 Standalone 13.epub'),
    'sleep-sync-offline': lambda run: sleep_sync(run, offline=True, path='/storage/emulated/0/Books/022 Standalone 11.epub'),
    'sleep-picker': sleep_picker,
    'sleep-cover-pool': sleep_cover_pool,
    'end-of-book': end_of_book,
    'position-accept': lambda run: position_decision(run, True, 2),
    'position-decline': lambda run: position_decision(run, False, 3),
    'position-reading-gate': position_reading_gate,
    'position-superseded': lambda run: position_decision(run, False, 4, 'superseded'),
    'position-offline': lambda run: position_decision(run, False, 5, 'offline'),
    # Destructive account state change runs last, after refresh cases.
    'storage-full': storage_full,
    'signout-touch': signout_touch,
    'fresh-setup-install': fresh_setup_install,
}
