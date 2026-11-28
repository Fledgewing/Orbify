#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""NAV acceptance: real Android Home keys and bottom-zone taps on a guarded emulator."""
import argparse
import json
from pathlib import Path
import time
from run import Emulator, PACKAGE
from home import seed


def review(device, out):
    out.mkdir(parents=True, exist_ok=True)
    device.shell('wm', 'size', '1404x1872')
    device.shell('wm', 'density', '300')
    device.shell('settings', 'put', 'system', 'screen_off_timeout', '2147483647')
    device.shell('svc', 'power', 'stayon', 'true')
    device.shell('input', 'keyevent', '224')
    device.wait_companion()
    device.dismiss_color_notice()
    seed(device)
    device.command('ReaderPanel.close();local w=top();if w and type(w.text)=="string" and w.text:find("BookSync Companion needs",1,true) then click("Later") end;return true')
    device.command('Library.companion.setupLater();Library.settings.write("news_012_pending",false);HomeHost.show();AccountView.open();AccountView.active:command("account.signIn",{server="https://fixture.example.test",username="reader",password="fixture"});return true')
    def wait(code):
        deadline=time.monotonic()+30
        while device.command(code) != 'ready':
            if time.monotonic()>deadline: raise TimeoutError(code)
            time.sleep(.2)
    wait('return AccountView.active.state.signedIn and "ready" or "pending"')
    device.command('AccountView.active:close();Library.retry();Library.settings.set("home_button","booksync");Library.settings.write("home_screen","booksync");G_reader_settings:saveSetting("activate_menu","swipe");Library.settings.set("clean_menus",true);HomeHost.show();return true')
    device.wait_projection()
    # Open the app icon first: this retained task root used to share HOME's affinity.
    device.shell('am', 'start', '-W', '-n', PACKAGE+'/.StatusActivity')
    device.shell('cmd', 'package', 'set-home-activity', PACKAGE+'/.HomeActivity')
    device.shell('am', 'start', '-W', '-n', 'org.koreader.launcher/.MainActivity')
    device.wait_driver()
    def book():
        device.command('ReaderPanel.close();if HomeHost.active then UI:close(HomeHost.active) end;Library.open({local_path="/storage/emulated/0/Books/001 Seedfall.epub"});return true')
        wait('local ui=liveUI();return ui and ui.document and ui.document.file:find("001 Seedfall",1,true) and "ready" or "pending"')
        # ReaderUI inhibits input briefly after opening a document.
        time.sleep(.8)
    def launcher(name):
        deadline=time.monotonic()+10
        while '.LauncherActivity' not in device.shell('dumpsys', 'activity', 'activities').split('topResumedActivity=')[-1].splitlines()[0]:
            if time.monotonic()>deadline: raise AssertionError('double Home did not resume LauncherActivity')
            time.sleep(.2)
        # Resumed precedes the first committed frame; wait for the native launcher UI.
        device.shell('uiautomator', 'dump', '/sdcard/nav-ui.xml')
        assert 'Open KOReader' in device.shell('cat', '/sdcard/nav-ui.xml')
        time.sleep(.5)
        device.shot(out/name)
    device.adb('logcat', '-c')
    book()
    device.shot(out/'book.png')
    device.shell('input', 'keyevent', 'KEYCODE_HOME')
    wait('return HomeHost.foreground() and "ready" or "pending"')
    device.command('local w=top();if w and type(w.text)=="string" and w.text:find("BookSync Companion needs",1,true) then click("Later") end;Library.retry();return true')
    device.wait_projection()
    wait('local n=0;local function visit(w) if type(w)~="table" then return end;if w.coverExpected and not w.coverReady then n=n+1 end;for _,c in ipairs(w) do visit(c) end end;visit(HomeHost.active);return n==0 and "ready" or "pending"')
    device.command("UI:forceRePaint();return true")
    time.sleep(.8)
    device.shot(out/'single-home.png')
    time.sleep(2.2)
    book()
    device.shell('sh', '-c', "'input keyevent KEYCODE_HOME; sleep 0.5; input keyevent KEYCODE_HOME'")
    launcher('double-home-book.png')
    device.shell('am', 'start', '-W', '-n', 'org.koreader.launcher/.MainActivity')
    device.wait_driver()
    device.command('HomeHost.show();return true')
    time.sleep(2.2)
    device.shell('sh', '-c', "'input keyevent KEYCODE_HOME; sleep 0.5; input keyevent KEYCODE_HOME'")
    launcher('double-home-home.png')
    device.shell('am', 'start', '-W', '-n', 'org.koreader.launcher/.MainActivity')
    device.wait_driver()
    book()
    device.command('local ui=liveUI();assert(ui.config.activation_menu=="tap");assert(G_reader_settings:readSetting("activate_menu")=="swipe");return true')
    # Real touch input, not an invocation of onTapShowConfigMenu.
    device.shell('input', 'tap', '702', '1685')
    wait('return ReaderPanel.sheet and ReaderPanel.sheet.screen=="reader-bottom-panel" and "ready" or "pending"')
    device.command('log("NAV: physical bottom-zone tap -> reader-bottom-panel; saved activate_menu=swipe");return true')
    device.shot(out/'bottom-tap.png')
    device.command('ReaderPanel.close();return true')
    device.shell('input', 'swipe', '702', '1850', '702', '1250', '400')
    device.command('assert(not ReaderPanel.sheet);log("NAV: bottom-edge swipe did not open a reader menu");return true')
    (out/'logcat.txt').write_bytes(device.adb('logcat', '-d'))
    (out/'tasks.txt').write_text(device.shell('dumpsys', 'activity', 'activities'))
    (out/'receipt.json').write_text(json.dumps({'serial':device.serial,'size':'1404x1872','dpi':300,'checks':['single Home from book -> BookSync Home','double Home from book -> companion LauncherActivity','double Home from BookSync Home -> companion LauncherActivity','bottom-zone tap -> reader-bottom-panel with saved activate_menu=swipe','bottom-edge swipe -> no reader menu']},indent=2)+'\n')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial',required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    review(Emulator(args.serial),args.out)
