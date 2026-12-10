#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Walk fresh native Companion setup on a disposable emulator and count foreground contexts.

Requires setup_build.py's fixture APK. Only acquisition bytes and an already-connected
Tailscale precondition are simulated; permissions, workers, PackageInstaller, navigation,
account worker, recommendation handoff and first reader report are production paths.
"""
import argparse
import html
import json
from pathlib import Path
import re
import struct
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from run import Emulator, PACKAGE

class Walk:
    def __init__(self,device,out,*,record_native=True):
        self.d=device;self.out=out;out.mkdir(parents=True,exist_ok=True)
        self.record_native=record_native
        self.frames=[];self.contexts=[];self.stop=threading.Event();self.error=None;self.lock=threading.Lock();self.passed=False
    def context(self):
        state=self.d.shell('dumpsys','window')
        line=next((line for line in state.splitlines() if 'mCurrentFocus=' in line),'')
        match=re.search(r'\s([\w.]+)/([\w.$]+)',line)
        if not match:return None
        package,activity=match.groups()
        if package==PACKAGE:return 'Setup' if activity.endswith('SetupActivity') else 'Companion:'+activity.split('.')[-1]
        if package=='org.koreader.launcher':return 'KOReader'
        return 'Android:'+package
    def sample(self):
        with self.lock:
            value=self.context()
            if value and (not self.contexts or self.contexts[-1]['context']!=value):
                self.contexts.append({'context':value,'at':time.monotonic()})
            return value
    def monitor(self):
        while not self.stop.is_set():
            try:self.sample()
            except Exception as error:self.error=str(error);return
            self.stop.wait(.15)
    def ui(self):
        self.d.shell('uiautomator','dump','/sdcard/setup-ui.xml')
        return ET.fromstring(self.d.adb('shell','cat','/sdcard/setup-ui.xml'))
    def texts(self,tree=None):return [n.get('text','') for n in (tree if tree is not None else self.ui()).iter('node')]
    def wait(self,predicate,message,timeout=30):
        deadline=time.monotonic()+timeout
        while True:
            value=predicate()
            if value:return value
            if time.monotonic()>deadline:raise AssertionError(message)
            time.sleep(.2)
    def foreground(self,expected):
        return self.wait(lambda:self.sample()==expected,'Expected '+expected)
    def capture(self,label):
        tree=self.ui();texts=self.texts(tree)
        assert not any('BookOrbit' in text for text in texts),'backend name exposed in setup'
        if not self.record_native:return tree
        name=f'{len(self.frames):02d}-{re.sub("[^a-z0-9]+","-",label.lower()).strip("-")}.png'
        self.d.shot(self.out/name)
        assert struct.unpack('>II', (self.out/name).read_bytes()[16:24])==(1404,1872)
        (self.out/name.replace('.png','.xml')).write_bytes(ET.tostring(tree))
        self.frames.append({'label':label,'file':name,'context':self.sample()})
        return tree
    def tap_node(self,node):
        x,y,r,b=map(int,re.findall(r'\d+',node.get('bounds')))
        assert r>x and b>y
        self.d.shell('input','tap',str((x+r)//2),str((y+b)//2))
    @staticmethod
    def viewport(tree):
        """The largest scrolling container's on-screen bounds, or None."""
        containers=[]
        for n in tree.iter('node'):
            if n.get('scrollable')!='true':continue
            bounds=list(map(int,re.findall(r'\d+',n.get('bounds',''))))
            if len(bounds)==4 and bounds[2]-bounds[0]>200 and bounds[3]-bounds[1]>200:
                containers.append(bounds)
        return max(containers,key=lambda d:(d[2]-d[0])*(d[3]-d[1])) if containers else None
    def scroll(self,up=False,tree=None):
        # Android's gesture-navigation edge can consume x=20 swipes. Use the
        # observed scrolling viewport, with both endpoints inside its bounds.
        viewport=self.viewport(tree if tree is not None else self.ui())
        if viewport is None:return False
        x,y,r,b=viewport
        center=(x+r)//2; low=y+(b-y)*4//5; high=y+(b-y)//5
        start,end=(high,low) if up else (low,high)
        self.d.shell('input','swipe',str(center),str(start),str(center),str(end),'350')
        return True
    def find(self,label,scroll=True):
        for _ in range(24 if scroll else 1):
            tree=self.ui()
            context=self.context() or ''
            active=context.split(':',1)[1] if context.startswith('Android:') else PACKAGE
            nodes=[n for n in tree.iter('node') if n.get('text')==label and n.get('enabled')=='true' and n.get('package')==active]
            if nodes:return nodes[-1]
            if not scroll:break
            if not self.scroll(tree=tree):break
        raise AssertionError(f'No visible {label!r}')
    def tap(self,label,scroll=True):self.tap_node(self.find(label,scroll))
    def settings_tap(self,*labels,scroll=False,timeout=15,topmost=False):
        """Tap the first of `labels` on a Settings screen, waiting for it to paint.
        Matches text only: a Settings popup (the list filter) can hold focus without a package.
        `topmost` takes the highest match: a list filter's label can repeat as a row's summary."""
        deadline=time.monotonic()+timeout
        while True:
            tree=self.ui()
            nodes=[n for n in tree.iter('node') if n.get('text') in labels and n.get('enabled')=='true']
            if nodes and topmost:nodes=[min(nodes,key=lambda n:int(re.findall(r'\d+',n.get('bounds'))[1]))]
            if nodes:return self.tap_node(nodes[-1])
            if scroll and self.scroll(tree=tree):continue
            if time.monotonic()>deadline:raise AssertionError(f'Android battery settings: no {labels} in {self.texts(tree)}')
            time.sleep(.3)
    def optimize_from_app_info(self,app):
        """Android 11 has no battery page Settings opens for another app, so BookSync opens its
        App info (Pages.kt battery row). There the allowlist BatteryRow reads is set by:
        Advanced › Battery › Battery optimization › All apps › app › Don't optimize › Done."""
        if 'Battery' not in self.texts():self.settings_tap('Advanced',scroll=True)
        self.settings_tap('Battery',scroll=True)
        self.settings_tap('Battery optimization')
        # The filter reads "Not optimized"; so does the summary of every app already allowed (BookSync).
        self.settings_tap('Not optimized',topmost=True);self.settings_tap('All apps')
        self.settings_tap(app,scroll=True)
        self.settings_tap('Don\u2019t optimize',"Don't optimize");self.settings_tap('Done')
        for _ in range(6):
            if self.sample()=='Setup':break
            self.d.shell('input','keyevent','BACK');time.sleep(.8)
    def present(self,label):
        # The inline surface may be painted below the fold of a long checklist.
        try:self.find(label);return True
        except AssertionError:return False
    def top(self):
        tree=self.ui()
        for _ in range(5):
            if not self.scroll(up=True,tree=tree):break
    def reveal(self,tree,label):
        """Drag a row whose label is on screen but whose bottom reaches the viewport's edge up
        until the label sits near the viewport top. Returns whether it dragged.
        A flick (scroll()) flings ~50% past its drag, which can carry the label off the top;
        this drag is slow (250 px/s), so the view settles where the finger stops."""
        viewport=self.viewport(tree)
        if viewport is None:return False
        x,y,r,b=viewport;margin=(b-y)//10
        parents={child:parent for parent in tree.iter() for child in parent}
        for target in (n for n in tree.iter('node') if n.get('text')==label):
            row=parents.get(parents.get(target))
            bounds=list(map(int,re.findall(r'\d+',(row if row is not None else target).get('bounds',''))))
            top=int(re.findall(r'\d+',target.get('bounds'))[1])
            if len(bounds)!=4 or bounds[3]<b:continue
            distance=top-(y+margin)
            if distance<=0:return False
            start=b-margin;end=max(y+1,start-distance)
            self.d.shell('input','swipe',str((x+r)//2),str(start),str((x+r)//2),str(end),str(max(350,(start-end)*4)))
            return True
        return False
    def row_action(self,label,required=True):
        self.top()
        node=self.find(label)
        tree=self.ui()
        # find() stops at the first visible label. A row cut by the viewport's bottom edge has
        # its label on screen but its action below the fold, and uiautomator omits off-screen
        # nodes. Bring the whole row into view before reading its controls.
        if self.reveal(tree,label):self.find(label);tree=self.ui()
        targets=[n for n in tree.iter('node') if n.get('text')==label]
        # Click the row's action instead of assuming all verbs are unique.
        parents={child:parent for parent in tree.iter() for child in parent}
        # Ui.row owns a text column plus its action. Controls are TextViews in the
        # restored 0.11 style; never search the whole page for a similarly named verb.
        seen=[]
        for target in targets:
            row=parents.get(parents.get(target))
            if row is None:continue
            buttons=[n for n in row.iter('node') if n.get('clickable')=='true' and n.get('text') and n is not target and n.get('enabled')=='true']
            seen.append([n.get('text') for n in buttons])
            if len(buttons)==1:
                self.last_action=buttons[0].get('text');self.tap_node(buttons[0]);return True
        # Checklist labels only (no field values): which row shape was painted instead.
        if required:raise AssertionError(f'{label!r} row has no single action; rows {len(targets)}, actions {seen}')
        return False
    def back(self):self.d.shell('input','keyevent','BACK');self.foreground('Setup')
    def prefs(self,name):
        return ET.fromstring(self.d.adb('shell','run-as',PACKAGE,'cat','shared_prefs/'+name+'.xml'))
    def receipt(self):
        normalized=[]
        for c in self.contexts:
            value=c['context']
            # All companion setup surfaces are one context; unexpected detours still fail below.
            if value.startswith('Companion:'):value='Companion'
            if not normalized or normalized[-1]!=value:normalized.append(value)
        return normalized
    def finish(self):
        self.stop.set()
        if hasattr(self,'thread'):self.thread.join(timeout=5)
        receipt={'passed':self.passed,'source_head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=Path(__file__).resolve().parents[3],text=True).strip(),'count_scope':'first numbered plan through deliberate launch and optional final inspection','size':'1404x1872','dpi':300,'frames':self.frames,'observed_contexts':self.contexts,
                 'context_switches':max(0,len(self.receipt())-1),'context_sequence':self.receipt(),
                 'fixture':'Fresh Companion and KOReader; deterministic acquisition; connected Tailscale and preset KOReader storage-access preconditions; native Companion grants and reader report'}
        (self.out/'checks.json').write_text(json.dumps(receipt,indent=2)+'\n')
        cards=''.join(f'<figure><a href="{f["file"]}"><img loading="lazy" src="{f["file"]}"></a><figcaption>{html.escape(f["label"])}</figcaption></figure>' for f in self.frames)
        (self.out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>BookSync 0.12.1 · Setup</title><style>body{font:16px system-ui;margin:32px;background:#eee;color:#111}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:24px}figure{margin:0}img{width:100%;border:1px solid #999}figcaption{padding:12px}</style><h1>BookSync 0.12.1 · Setup</h1><p>Native emulator captures · 1404 × 1872 / 300 dpi · '+str(receipt['context_switches'])+' observed context switches, including deliberate reader launch and return. <a href="checks.json">Flow receipt and context ledger</a></p><p>'+html.escape(receipt['fixture'])+'</p><main>'+cards+'</main>')


def review(d,apk,out,*,record_native=True):
    w=Walk(d,out,record_native=record_native)
    d.shell('wm','size','1404x1872');d.shell('wm','density','300')
    d.shell('settings','put','system','screen_off_timeout','2147483647');d.shell('svc','power','stayon','true')
    d.shell('cmd','overlay','enable-exclusive','--category','com.android.internal.systemui.navbar.gestural')
    d.shell('am','force-stop',PACKAGE);d.shell('am','force-stop','org.koreader.launcher')
    # Fresh means no prior configuration or retained shared plugin files.
    if PACKAGE+'/' in d.shell('dumpsys','device_policy'):
        d.shell('dpm','remove-active-admin',PACKAGE+'/.AdminReceiver')
    for package in [PACKAGE,'org.koreader.launcher']:
        if 'package:'+package in d.shell('pm','list','packages',package):d.shell('pm','uninstall',package)
    d.shell('rm','-rf','/sdcard/koreader')
    d.adb('install','-t',apk)
    d.shell('am','start','-W','-n',PACKAGE+'/.StatusActivity')
    w.wait(lambda:'Use Full' in w.texts(),'Mode choice')
    w.tap('Use Full');w.foreground('Setup')
    w.wait(lambda:'Start' in w.texts(),'Complete numbered plan')
    initial_task=next(n.get('value') for n in w.prefs('setup_session') if n.get('name')=='task_id')
    w.capture('Whole plan · first screen')
    for part in range(1,7):
        if 'Details' in w.texts():break
        w.scroll();w.capture('Whole plan · part '+str(part+1))
    # Measure from the numbered checklist, excluding the preceding mode-choice return.
    w.contexts.clear();assert w.sample()=='Setup'
    w.thread=threading.Thread(target=w.monitor,daemon=True);w.thread.start()
    try:
        w.top();w.tap('Start')
        w.wait(lambda:(w.sample() or '').startswith('Android:'),'Install-app permission')
        w.capture('Android · allow installs')
        switch=next(n for n in w.ui().iter('node') if n.get('checkable')=='true')
        w.tap_node(switch);w.back();w.capture('Checklist · install permission ticked')
        w.row_action('Files access')
        w.wait(lambda:(w.sample() or '').startswith('Android:'),'Shared-files permission')
        w.capture('Android · shared files once for both plugins');w.tap('Allow',scroll=False);w.foreground('Setup')
        w.capture('Checklist · files allowed')
        w.row_action('KOReader')
        w.wait(lambda:(w.sample() or '').startswith('Android:com.google.android.packageinstaller'),'Native KOReader installer',60)
        w.capture('Android · KOReader installer');w.tap('Install',scroll=False)
        w.wait(lambda:'package:org.koreader.launcher' in d.shell('pm','list','packages','org.koreader.launcher'),'Installed KOReader',60)
        w.foreground('Setup');w.capture('Checklist · KOReader installed')
        w.row_action('Library plugin')
        w.wait(lambda:'installed library plugin' in d.shell('run-as',PACKAGE,'cat','shared_prefs/orbit.xml'),'Connector worker')
        w.row_action('BookSync plugin')
        w.wait(lambda:'installed v' in d.shell('run-as',PACKAGE,'cat','shared_prefs/orbit.xml'),'Matching plugin worker')
        w.capture('Checklist · both plugins installed without reader launch')
        w.row_action('Server account');w.wait(lambda:w.present('Server address'),f'Inline account form after {w.last_action!r}',60)
        assert 'Stop' in w.texts() and 'Start' not in w.texts(),'Inline account must keep setup navigation ownership'
        w.capture('Checklist · one optional account form')
        for hint,value in [('Server address','https://fixture.example.test'),('Username','reader'),('Password','fixture')]:
            w.tap(hint);d.shell('input','text',value)
        d.shell('input','keyevent','BACK');w.tap('Sign in')
        def signed_in():
            if 'e2e.xml' not in d.shell('run-as',PACKAGE,'ls','shared_prefs'):return False
            return any(n.get('name')=='signedIn' and n.get('value')=='true' for n in w.prefs('e2e'))
        w.wait(signed_in,'Inline sign-in success')
        w.wait(lambda:'Leave account off' not in w.texts(),'Successful sign-in collapses the one form')
        w.top();w.find('Server account');w.capture('Checklist · signed in once')
        w.row_action('Recommended settings');w.wait(lambda:'Save choices' in w.texts() or "Use BookSync's" in w.texts(),'Inline settings review')
        w.capture('Checklist · recommendation choices')
        w.tap('Keep mine')
        for part in range(1,12):
            if 'Save choices' in w.texts():break
            w.scroll();w.capture('Recommendation choices · part '+str(part+1))
        w.tap('Save choices');w.capture('Checklist · choices prepared, not applied')
        w.row_action('Home app');w.wait(lambda:(w.sample() or '').startswith('Android:'),'Home settings')
        w.capture('Android · choose Home');w.tap('BookSync Companion')
        w.foreground('Setup')
        assert next(n.get('value') for n in w.prefs('setup_session') if n.get('name')=='task_id')==initial_task,'Home must reuse the original checklist task'
        w.capture('Checklist · Home returns here')
        # Android 14 notification settings; this may already be granted for a legacy-target app.
        session_ids=next(n.text for n in w.prefs('setup_session') if n.get('name')=='ids')
        if 'notifications' in json.loads(session_ids):
            w.row_action('Notifications')
            if w.sample()!='Setup':
                w.capture('Android · notifications')
                switches=[n for n in w.ui().iter('node') if n.get('class')=='android.widget.Switch']
                if switches and switches[0].get('checked')=='false':w.tap_node(switches[0])
                w.back()
        # Every actually restricted app is requested once, through the merged Battery row.
        for name in ['BookSync','KOReader']:
            if not w.row_action('Battery',required=False):break
            w.wait(lambda:(w.sample() or '').startswith('Android:'),'Battery permission')
            if w.sample()!='Setup':
                w.capture('Android · battery '+name)
                tree=w.ui();texts=w.texts(tree)
                if 'Allow' in texts:w.tap('Allow',False)
                elif 'Unrestricted' in texts:w.tap('Unrestricted',False);w.back()
                elif 'App info' in texts:
                    label=[t for t in texts if t]
                    w.optimize_from_app_info(label[label.index('App info')+1])
                else:raise AssertionError('Unknown battery surface '+str(texts))
                w.foreground('Setup');w.capture('Checklist · battery return '+name)
        w.row_action('Screen lock');w.wait(lambda:(w.sample() or '').startswith('Android:'),'Admin permission')
        w.capture('Android · screen lock')
        tree=w.ui();label=next(t for t in w.texts(tree) if t.startswith('Activate this device admin'))
        w.tap(label);w.foreground('Setup');w.capture('Checklist · permissions complete')
        w.wait(lambda:any(n.get('name')=='saved' and n.get('value')=='true' for n in w.prefs('setup_session')),'Configuration saved after the last grant')
        w.top();w.wait(lambda:'Open KOReader' in w.texts(),'Setup saved before reader launch')
        w.top();w.capture('Setup saved · Checking, explicit Open KOReader')
        assert 'KOReader' not in w.receipt(),'Reader opened before configuration was saved'
        session=w.prefs('setup_session')
        assert any(n.get('name')=='saved' and n.get('value')=='true' for n in session)
        d.shell('mkdir','-p','/sdcard/koreader/patches')
        d.push(Path(__file__).with_name('driver.lua'),'/sdcard/koreader/patches/2-booksync-e2e.lua')
        d.shell('appops','set','org.koreader.launcher','MANAGE_EXTERNAL_STORAGE','allow')
        w.tap('Open KOReader');w.foreground('KOReader');d.wait_driver();d.wait_companion();d.dismiss_color_notice()
        w.capture('KOReader · first deliberate launch')
        d.shell('am','start','-W','-n',PACKAGE+'/.StatusActivity')
        w.wait(lambda:w.sample() in ('Setup','Companion:StatusActivity'),'App-icon return stays in the companion')
        if w.sample()!='Setup':
            w.wait(lambda:any(t.startswith('Setup:') for t in w.texts()),'Setup summary on app entry')
            w.tap(next(t for t in w.texts() if t.startswith('Setup:')))
        w.foreground('Setup')
        w.wait(lambda:'All set' in w.texts(),'Matching first reader report produces All set')
        w.capture('Checklist · confirmed All set')
        first_reader=next(i for i,c in enumerate(w.contexts) if c['context']=='KOReader')
        assert not any(c['context'].startswith('Companion:') for c in w.contexts[:first_reader]),w.contexts
        assert not any('AttentionActivity' in c['context'] for c in w.contexts),w.contexts
        assert w.receipt().count('KOReader')==1
        assert not w.error,w.error
        w.passed=True
    finally:w.finish()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serial',required=True);p.add_argument('--apk',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();review(Emulator(a.serial),a.apk,a.out)
