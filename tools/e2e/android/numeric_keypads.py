#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""PIN slice: physical-screen docking proof on a verified 1404×1872 emulator.

Run the normal fake-adapter setup and home.seed first. --baseline records the
unfixed build without accepting its geometry. PNGs are unmodified screencaps;
lowest ink is measured only inside the last key's native bounds, never the
sheet border, Android navigation bar or an unrelated screen element.
"""
import argparse
import json
from pathlib import Path
import re
import sys
import time
import xml.etree.ElementTree as ET
from PIL import Image
sys.dont_write_bytecode = True
from run import Emulator, PACKAGE


def review(d, out, baseline=False, pin_only=False, companion_only=False):
    out.mkdir(parents=True, exist_ok=True)
    assert d.shell('wm','size').splitlines()[-1].endswith('1404x1872')
    assert d.shell('wm','density').splitlines()[-1].endswith(': 300')
    results=json.loads((out/"measurements.json").read_text()) if (pin_only or companion_only) else []
    if pin_only: results=[r for r in results if not r["screen"].startswith("pin-")]
    def wait(code):
        end=time.monotonic()+30
        while d.command(code)!='ready':
            if time.monotonic()>end: raise TimeoutError(code)
            time.sleep(.2)
    def shot(name, bounds=None):
        time.sleep(.3)
        path=out/(name+'.png');d.shot(path)
        im=Image.open(path).convert('RGB');assert im.size==(1404,1872)
        entry={'screen':name}
        if bounds:
            x,y,w,h=map(int,bounds)
            assert w>0 and h>0 and y>=0 and y+h<=1872, bounds
            pixels=im.load()
            lowest=max(yy for yy in range(y,y+h) if any(max(pixels[xx,yy])<160 for xx in range(x,x+w)))
            entry.update(bounds=[x,y,w,h],lowest_pixel=lowest,bottom_gap=1871-lowest)
            if not baseline: assert entry['bottom_gap']<=24,entry
        results.append(entry)
        (out/'measurements.json').write_text(json.dumps(results,indent=2)+'\n')
    def control(code):
        return [int(n) for n in d.command('local b='+code+';return b.dimen.x..","..b.dimen.y..","..b.dimen.w..","..b.dimen.h').split(',')]
    def paint(): d.command('UI:forceRePaint();return true')
    def home():
        d.command('if RemindersUI.timeDialog then RemindersUI.timeDialog:onClose() end;ReaderPanel.close();while SettingsView.active do SettingsView.active:close() end;local ui=liveUI();if ui and ui.document then ui:onClose() end;HomeHost.show();Library.companion.setupLater();return true')
    if not pin_only and not companion_only:
        d.shell('settings','put','system','screen_off_timeout','2147483647')
        d.shell('input','keyevent','224')
        d.shell('am','force-stop','org.koreader.launcher')
        d.shell('am','start','-n','org.koreader.launcher/.MainActivity')
        d.wait_driver();d.wait_companion();d.dismiss_color_notice();home()
        for twelve in (False,True):
            d.command('RemindersUI.timePicker(1260,'+str(twelve).lower()+',function(value) Library._pinTime=value end);return true')
            paint();shot('time-'+('12h' if twelve else '24h'),control('RemindersUI.timeDialog:getButtonById("key-0")'))
            d.command('local t=RemindersUI.timeDialog;t:getButtonById("hour").callback();t:getButtonById("key-1").callback();t:getButtonById("key-0").callback();t:getButtonById("key-3").callback();t:getButtonById("key-0").callback();assert(t:getInputText():find("10:30",1,true));assert(t:submit());assert(Library._pinTime:find("10:30",1,true));return true')
        home()
        def goal(value):
            d.command('Library._pinGoal=nil;Library.localReadingGoal('+('nil' if value is None else json.dumps(value))+',function(r) Library._pinGoal=r end);return true')
            wait('return Library._pinGoal and "ready" or "pending"')
            d.command('assert(not Library._pinGoal.error);LocalReadingSettings.open();return true')
            wait('return not SettingsView.active.make()[1].pending and "ready" or "pending"')
            d.command('SettingsView.active.dialog:getButtonById("setting-1"):onKitTap();return true')
        goal(None);paint();shot('goal-off');d.command('top():onClose();return true');home()
        goal('12');paint()
        assert d.command('return top():getButtonById("goal-number").text')=='12'
        shot('goal-saved-12')
        d.command('top():getButtonById("goal-number"):onKitTap();return true');paint()
        dims=[int(n) for n in d.command('local input;for _,entry in ipairs(UI._window_stack) do if entry.widget._input_widget then input=entry.widget end end;assert(input);Library._pinInput=input;local b=input._input_widget:getKeyboardDimen();assert(b.y+b.h==Device.screen:getHeight());return b.x..","..b.y..","..b.w..","..b.h').split(',')]
        shot('goal-keyboard',dims)
        d.command('local t=Library._pinInput;t:setInputText("999");t.buttons[1][2].callback();assert(top():getButtonById("goal-number").text=="999");top():getButtonById("goal-save"):onKitTap();return true')
        wait('local p=Library.paint("settings-reading-statistics");local r=p:localReading();p:flush();return r.target==999 and "ready" or "pending"')
        home()
        d.command('Library.open({local_path="/storage/emulated/0/Books/001 Seedfall.epub"});return true')
        wait('return liveUI() and liveUI().document and liveUI().document.file:find("001 Seedfall",1,true) and "ready" or "pending"')
        for percent in (False,True):
            d.command('ReaderPanel.goDialog(liveUI());local s=ReaderPanel.sheet;s.go_percent='+str(percent).lower()+';s.go_value="12";s.go_replace=false;s:build();return true')
            paint()
            bounds=[int(n) for n in d.command('local s=ReaderPanel.sheet;for _,b in ipairs(s.focus_controls) do if b.text=="0" then return b.dimen.x..","..b.dimen.y..","..b.dimen.w..","..b.dimen.h end end;error("zero key missing")').split(',')]
            shot('goto-'+('percent' if percent else 'page'),bounds)
            d.command('local s=ReaderPanel.sheet;s.go_edit("back");s.go_edit("3");assert(s.go_value=="13");ReaderPanel.close();return true')
        home()
    def nodes():
        d.shell('uiautomator','dump','/sdcard/pin-ui.xml')
        return list(ET.fromstring(d.shell('cat','/sdcard/pin-ui.xml')).iter('node'))
    def native_bounds(label):
        node=next(n for n in nodes() if n.get('text')==label)
        a,b,c,e=map(int,re.findall(r'\d+',node.get('bounds')))
        return [a,b,c-a,e-b]
    def tap(label):
        x,y,w,h=native_bounds(label);d.shell('input','tap',x+w//2,y+h//2);time.sleep(.3)
    if not companion_only:
        # Settings PIN: real exported activity, real touch callbacks, real persistence.
        d.shell('am','broadcast','-a',PACKAGE+'.action.RESET_PIN','-n',PACKAGE+'/.PinResetReceiver')
        def launch(mode):
            d.shell('am','start','-n',PACKAGE+'/.PinActivity','--es','mode',mode,'--es','guarded','com.android.settings')
            time.sleep(.4)
        launch('SET');shot('pin-set',native_bounds('0'))
        for _ in range(4): tap('1')
        tap('OK');shot('pin-confirm',native_bounds('0'))
        for _ in range(4): tap('1')
        tap('OK')
        for mode in ('UNLOCK','GUARD'):
            d.shell('am','force-stop',PACKAGE);launch(mode)
            shot('pin-'+mode.lower(),native_bounds('0'))
            if mode=='UNLOCK':
                if baseline: tap('2')  # Android's pre-existing empty-PBKDF2 crash; after tests empty OK.
                tap('OK');shot('pin-error',native_bounds('0'))
            d.shell('input','keyevent','4')
        d.shell('am','broadcast','-a',PACKAGE+'.action.RESET_PIN','-n',PACKAGE+'/.PinResetReceiver')
    if not baseline:
        from final_gallery import native_tap, nodes as native_nodes
        d.shell('am','start','-f','0x10008000','-n',PACKAGE+'/.StatusActivity')
        if any(n.get('text')=='Use Full' for n in native_nodes(d)):
            native_tap(d,'Use Full');d.shell('am','start','-f','0x10008000','-n',PACKAGE+'/.StatusActivity')
        native_tap(d,'Settings');native_tap(d,'Reading and Home');native_tap(d,'Reading statistics')
        native_tap(d,'Local reading goal')
        shot('companion-goal-keyboard',native_bounds('0'))
        tap('Done');shot('companion-goal')
        native_tap(d,'Off');native_tap(d,'Local reading goal')
        shot('companion-goal-off',native_bounds('0'))
    print(json.dumps(results,indent=2),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serial',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--baseline',action='store_true');p.add_argument('--pin-only',action='store_true');p.add_argument('--companion-only',action='store_true')
    a=p.parse_args();review(Emulator(a.serial),a.out,a.baseline,a.pin_only,a.companion_only)
