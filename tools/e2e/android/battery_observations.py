#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Accelerated recorder → stats.db → worker → native Battery acceptance on an emulator.

Requires the test-only BatteryObservationFixture added by build.py. No display
snapshot adapter is replaced. The fixture uses real StatsRecorder batches with
controlled observation clocks/battery readings, never KOReader pages as battery time.
"""
import argparse
import json
from pathlib import Path
import time
from run import Emulator


def review(d,out):
    out.mkdir(parents=True,exist_ok=True)
    assert d.shell('wm','size').splitlines()[-1].endswith('1404x1872')
    assert d.shell('wm','density').splitlines()[-1].endswith(': 300')
    d.wait_driver();d.wait_companion();d.dismiss_color_notice()
    d.command('Library.companion.setupLater();ReaderPanel.close();if BatteryUI.active then BatteryUI.active:onClose() end;local ui=liveUI();if ui and ui.document then ui:onHome() end;return true')
    d.wait_driver()
    d.command('HomeHost.show();return true')
    marker='/sdcard/koreader/settings/orbit-cache/battery-observation-fixture.lua'
    def wait(code):
        end=time.monotonic()+30
        while d.command(code)!='ready':
            if time.monotonic()>end: raise TimeoutError('battery observation publication')
            time.sleep(.2)
    def fixture(name):
        d.shell('rm','-f',marker)
        d.shell('am','broadcast','-n','net.fledgewing.orbitcompanion/.BatteryObservationFixture','--es','scenario',name)
        wait('local raw=Store.readFile(Store.dir().."/battery-observation-fixture.lua",65536);local r=raw and Cache.decode(raw);assert(not r or r.state~="failed",r and r.reason);return r and r.state=="ready" and "ready" or "pending"')
    def snapshot_check(predicate):
        return 'local p=Library.paint("battery");local d=p:battery();p:flush();local t=d.pct_used_per_day and d.pct_used_per_day[#d.pct_used_per_day];return ('+predicate+') and "ready" or "pending"'
    def shot(name):
        d.command('UI:forceRePaint();return true');time.sleep(.2);d.shot(out/(name+'.png'))
    def power(plugged):
        for key,value in [('ac','0'),('usb','1' if plugged else '0'),('wireless','0'),('level','90')]:
            d.shell('cmd','battery','set',key,value)
    try:
        power(False);fixture('empty')
        d.command('BatteryUI.show();return true')
        wait(snapshot_check('d.display~=nil'))
        shot('before-overview')
        d.command('click("Daily");return true');shot('before-daily')
        d.command('BatteryUI.active:onClose();return true')
        fixture('session')
        # Preserve the previously ready, stale Battery blob, then open over a real book.
        d.command('Library.open({local_path="/storage/emulated/0/Books/001 Seedfall.epub"});return true')
        wait('local u=require("apps/reader/readerui").instance;return u and u.document and reading() and "ready" or "pending"')
        d.command('local u=liveUI();Library._batteryObservationPage=u.document:getCurrentPage();assert(reading());BatteryUI.show();assert(not reading());return true')
        wait(snapshot_check('t and t.screen_on_minutes>=90 and t.used_pct>=6 and d.hours_usual_use~=nil'))
        # Check the actual visible hero too: repainting a ready stale blob once is not enough.
        wait('local p=Library.paint("battery");local d=p:battery();p:flush();local found=false;local function visit(w) if type(w)~="table" then return end;if d.display and w.text==d.display.page_estimate and not w.text:find("Learning",1,true) then found=true end;for _,v in ipairs(w) do visit(v) end end;visit(BatteryUI.active);return found and "ready" or "pending"')
        shot('after-overview')
        d.command('click("Daily");return true');shot('after-daily')
        d.command('click("Rates");return true');shot('after-rates')
        measured=d.command('local p=Library.paint("battery");local d=p:battery();p:flush();local t=d.pct_used_per_day[#d.pct_used_per_day];return t.screen_on_minutes.."|"..t.used_pct.."|"..d.hours_usual_use')
        d.command('local late=BatteryUI.active.changed;BatteryUI.active:onClose();late({kind="library"});assert(reading());assert(liveUI().document:getCurrentPage()==Library._batteryObservationPage);return true')
        shot('returned-to-book')
        d.command('liveUI():onHome();return true')
        d.wait_driver()
        d.command('HomeHost.show();return true')
        power(True);fixture('plugged')
        d.command('BatteryUI.show();return true')
        wait(snapshot_check('t and t.screen_on_minutes>=90 and t.used_pct==0 and d.charging==true and d.hours_usual_use==nil'))
        d.command('click("Daily");return true');shot('plugged-reading-daily')
        (out/'checks.json').write_text(json.dumps({'emulator':d.serial,'size':[1404,1872],'dpi':300,
            'path':'StatsRecorder → stats.db → LibraryReadModel → real native Battery',
            'accelerated_reading_minutes':90,'unplugged_published':dict(zip(['screen_minutes','used_percent','usual_use_hours'],map(float,measured.split('|')))),
            'checks':['unplugged reading recorded without battery callbacks','multi-day measured history produces usual-use estimate','ready stale hero replaced on publication','Battery opened over actual foreground book releases worker gate','closing restores reading and exact page; late event stays closed','plugged reading counts screen time without inventing drain or discharge estimates']},indent=2)+'\n')
    finally:
        try:
            d.wait_driver()
            d.command('if BatteryUI.active then BatteryUI.active:onClose() end;Library._batteryObservationPage=nil;return true')
        finally:d.shell('cmd','battery','reset')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serial',required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();review(Emulator(a.serial),a.out)
