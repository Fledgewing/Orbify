#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""M8C native acceptance for the approved compact companion launcher."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from run import Emulator, PACKAGE


def review(device,out):
    out.mkdir(parents=True,exist_ok=True)
    device.shell('wm','size','1404x1872');device.shell('wm','density','300')
    device.shell('settings','put','system','screen_off_timeout','2147483647')
    device.shell('svc','power','stayon','true')
    device.shell('cmd','overlay','enable-exclusive','--category','com.android.internal.systemui.navbar.gestural')
    # Seed only the local last-sync display record, preserving all fixture preferences.
    # run-as is available only in this disposable debug APK; no production test API exists.
    device.shell('am','force-stop',PACKAGE)
    prefs=ET.fromstring(device.adb('shell','run-as',PACKAGE,'cat','shared_prefs/orbit.xml'))
    values={'last_sleep_sync_at':('long',str(int(datetime.now().replace(hour=9,minute=12,second=0,microsecond=0).timestamp()*1000))),
            'last_sleep_sync_ok':('boolean','true'),'last_sleep_sync_s':('string','4')}
    for key,(kind,value) in values.items():
        for old in list(prefs):
            if old.get('name')==key:prefs.remove(old)
        child=ET.SubElement(prefs,kind,name=key)
        if kind=='string':child.text=value
        else:child.set('value',value)
    subprocess.run(['adb','-s',device.serial,'shell','run-as',PACKAGE,'tee','shared_prefs/orbit.xml'],
                   input=ET.tostring(prefs,encoding='utf-8',xml_declaration=True),
                   stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True)
    device.shell('am','start','-W','-n',PACKAGE+'/.LauncherActivity')
    device.shell('am','start','-W','-n','org.koreader.launcher/.MainActivity')
    device.wait_driver();device.wait_companion()
    device.command('local w=top();if w and type(w.text)=="string" and w.text:find("BookSync Companion needs",1,true) then click("Later") end;Library.companion.setupLater();Library.settings.set("home_button","booksync");Library.open({local_path="/storage/emulated/0/Books/001 Seedfall.epub"});return true')
    device.shell('cmd','package','set-home-activity',PACKAGE+'/.HomeActivity')
    time.sleep(2.2)
    device.adb('logcat','-c')

    def resumed(name):
        deadline=time.monotonic()+15
        while name not in device.shell('dumpsys','activity','activities').split('topResumedActivity=')[-1].splitlines()[0]:
            if time.monotonic()>deadline:raise AssertionError('expected resumed '+name)
            time.sleep(.2)
    def ui():
        device.shell('uiautomator','dump','/sdcard/navr1-ui.xml')
        return ET.fromstring(device.adb('shell','cat','/sdcard/navr1-ui.xml'))
    def tap(tree,label):
        node=next(n for n in tree.iter('node') if n.get('text')==label)
        x,y,r,b=map(int,re.findall(r'\d+',node.get('bounds')))
        device.shell('input','tap',str((x+r)//2),str((y+b)//2))
    def launcher():
        device.shell('sh','-c',"'input keyevent KEYCODE_HOME; sleep 0.5; input keyevent KEYCODE_HOME'")
        resumed('.LauncherActivity')
        tree=ui();labels=[n.get('text','') for n in tree.iter('node')]
        assert all(t in labels for t in ('Open KOReader','Other apps','Companion','Network','Last sleep sync'))
        assert all(t not in labels for t in ('Settings','Wi-Fi','Tailscale','Service','Home pressed twice.'))
        setup=[n for n in tree.iter('node') if n.get('text','').startswith('Setup:')]
        assert len(setup)<=1
        if setup:
            _,y,_,b=map(int,re.findall(r'\d+',setup[0].get('bounds')))
            assert b-y<=120,'setup must be one compact row'
        return tree

    tree=launcher()
    assert any(n.get('text')=='opens on BookSync Home' for n in tree.iter('node'))
    device.shot(out/'launcher.png')
    (out/'launcher-ui.xml').write_bytes(ET.tostring(tree))
    tap(tree,'Companion');resumed('.CompanionActivity')
    detail=ui();texts=[n.get('text','') for n in detail.iter('node')]
    assert 'Settings' in texts and 'Service' in texts
    device.shot(out/'companion.png')
    tap(detail,'Settings');resumed('.SettingsActivity')
    device.shell('input','keyevent','BACK');resumed('.CompanionActivity')
    device.shell('input','keyevent','BACK');resumed('.LauncherActivity')
    tree=ui();tap(tree,'Other apps');resumed('.AppsActivity')
    device.shell('input','keyevent','BACK');resumed('.LauncherActivity')
    tree=ui();tap(tree,'Open KOReader');resumed('org.koreader.launcher/.MainActivity')
    device.wait_driver()
    assert device.command('return HomeHost.foreground() and "home" or "other"')=='home'
    device.command('Library.settings.set("home_button","smart");return true')
    deadline=time.monotonic()+15
    while True:
        values=ET.fromstring(device.adb('shell','run-as',PACKAGE,'cat','shared_prefs/orbit_settings.xml'))
        if any(n.get('name')=='home_button' and n.text=='smart' for n in values):break
        if time.monotonic()>deadline:raise TimeoutError('Home setting echo')
        time.sleep(.2)
    time.sleep(2.2)
    tree=launcher()
    assert any(n.get('text')=='back to your book' for n in tree.iter('node'))
    device.shot(out/'launcher-smart.png')
    (out/'logcat.txt').write_bytes(device.adb('logcat','-d'))
    (out/'checks.json').write_text(json.dumps({'serial':device.serial,'size':'1404x1872','dpi':300,'checks':['actual double Home from book opens compact launcher','only hero, Other apps, Companion, two-line status and one needed-setup row','Companion opens detailed status; Settings stays accessible; Back returns','Other apps tile opens AppsActivity','hero opens BookSync Home','smart Home subtitle says back to your book']},indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serial',required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();review(Emulator(a.serial),a.out)
