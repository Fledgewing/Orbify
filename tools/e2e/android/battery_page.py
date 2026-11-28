#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Battery detail acceptance on an explicitly selected disposable M8C emulator.

The real companion bridge is checked first. Synthetic measured snapshots then
exercise the production renderer through LibraryAdapter, as in retained_metrics.
"""
import argparse
import json
from pathlib import Path
import time
from run import Emulator


def review(device, out):
    out.mkdir(parents=True, exist_ok=True)
    assert device.shell('wm', 'size').splitlines()[-1].endswith('1404x1872')
    assert device.shell('wm', 'density').splitlines()[-1].endswith(': 300')
    device.wait_companion()
    device.dismiss_color_notice()
    device.command('Library.companion.setupLater();Library.settings.write("news_012_pending",false);HomeHost.show();BatteryUI.show();return true')
    deadline=time.monotonic()+20
    while device.command('local p=Library.paint("battery");local d=p:battery();p:flush();return not d.pending and d.display and "ready" or "pending"') != 'ready':
        if time.monotonic()>deadline: raise TimeoutError('battery companion projection')
        time.sleep(.2)
    device.command('BatteryUI.active:rebuild();return true')
    device.shot(out/'battery-local.png')
    device.command('BatteryUI.active:onClose();Library._batteryReview=LibraryAdapter.read;return true')
    seed=r'''
local function detail(section,title,value,sub) return {section=section,title=title,value=value,sub=sub} end
local data={level=78,display={level="78%",page_estimate="≈ 2 d 6 h left at your usual use"}}
local d=data.display
local how="How the estimate is made"
d.overview_details={detail(how,"If you read text non-stop","19 h","78% ÷ reading 4.1 ± 0.3 %/h"),detail(how,"In standby only","5 d 22 h","78% ÷ standby 0.6 ± 0.1 %/h"),detail(how,"Your usual use","screen on 25% of the time","last 7 days: the share used to blend the two"),detail("Charging","Charging rate","38.0 ± 3.0 %/h","from your recorded charges"),detail("Modes · at your usual use","Battery saver","≈ 2 d 6 h","Measured Wi-Fi pattern"),detail("Modes · at your usual use","Balanced","≈ 2 d 6 h","Measured Wi-Fi pattern"),detail("Modes · at your usual use","Always up to date","≈ 1 d 7 h","Estimate · Wi-Fi pattern not measured; pooled rates")}
d.overview_details_count=#d.overview_details
local read="Reading · screen on, not charging";local standby="Standby · screen off, not charging"
d.rate_details={detail(read,"All reading","4.1 ± 0.3 %/h"),detail(read,"Text","3.9 ± 0.3 %/h"),detail(read,"Comics","6.8 ± 0.9 %/h"),detail(read,"Wi-Fi off while reading","3.8 ± 0.3 %/h"),detail(read,"Wi-Fi just in time","4.0 ± 0.4 %/h"),detail(read,"Front light on","4.9 ± 0.4 %/h"),detail(read,"Front light off","3.2 ± 0.3 %/h"),detail(standby,"All standby","0.6 ± 0.1 %/h"),detail(standby,"Wi-Fi always on","1.9 ± 0.2 %/h"),detail(standby,"Wi-Fi just in time","0.4 ± 0.1 %/h")};d.rate_details_count=#d.rate_details
local used={12,11,15,9,13,6,10,12,8,16,11,7,14,9};local screen={"2 h 40 m","2 h 25 m","3 h 30 m","2 h 00 m","2 h 55 m","1 h 05 m","2 h 15 m","2 h 45 m","1 h 35 m","3 h 40 m","2 h 30 m","1 h 20 m","3 h 05 m","2 h 10 m"};local names={"Today","Yesterday","Sun","Sat","Fri","Thu","Wed","Tue","Mon","Sun","Sat","Fri","Thu","Wed"}
d.daily={};for i=1,14 do d.daily[i]={day=names[i],used=used[i].."%",screen=screen[i],fraction=used[i]/100,graph_fraction=used[i]/16,charged=i==5 or i==10 or i==13} end;d.daily_count=14
local charges={{"Sun 21:10",12,100,"2 h 20 m"},{"Wed 07:45",31,92,"1 h 35 m"},{"Sat 22:30",8,100,"2 h 25 m"},{"Tue 19:05",40,85,"1 h 10 m"},{"Fri 23:15",15,100,"2 h 15 m"}}
d.charge_details={};for i,ch in ipairs(charges) do d.charge_details[i]={title=ch[1],from=ch[2].."%",to=ch[3].."%",duration=ch[4],from_fraction=ch[2]/100,to_fraction=ch[3]/100} end;d.charge_details_count=5
LibraryAdapter.read=function(raw,...) if Cache.decode(raw).op=="battery" then return data,#UIUtil.encode(data) end;return Library._batteryReview(raw,...) end
BatteryUI.show();return true
'''
    try:
        device.command(seed)
        for i, name in enumerate(('overview','rates','daily','charges'),1):
            device.command('click('+json.dumps(('Overview','Rates','Daily','Charges')[i-1])+');assert(BatteryUI.active.tab=='+str(i)+');return true')
            device.command('local p=BatteryUI.active;assert(p.metrics.rows==1 and p.metrics.roundTrips<=1 and p.metrics.spawns==0 and p.metrics.network==0);return true')
            device.command('UI:forceRePaint();return true');time.sleep(.3)
            device.shot(out/('battery-'+name+'.png'))
        device.command('click("Daily");click("›");assert(BatteryUI.active.page==2);return true')
        device.command('UI:forceRePaint();return true');device.shot(out/'battery-daily-2.png')
        device.command('BatteryUI.active:onClose();LibraryAdapter.read=function(raw,...) if Cache.decode(raw).op=="battery" then return {level=78,display={level="78%",page_estimate="Learning · estimate available after measured use"}},200 end;return Library._batteryReview(raw,...) end;BatteryUI.show();return true')
        device.command('UI:forceRePaint();return true');device.shot(out/'battery-learning.png')
        device.command('local p=BatteryUI.active;p.tab=3;p:rebuild();assert(p.page==1);return true')
        device.command('UI:forceRePaint();return true');device.shot(out/'battery-daily-empty.png')
        (out/'checks.json').write_text(json.dumps({'emulator':device.serial,'size':[1404,1872],'dpi':300,'checks':['real companion projection','four native tabs','one bounded snapshot per paint','no UI-thread network or subprocess','second daily page','learning and empty daily history'],'measurements':'synthetic approval values; unmeasured rows omitted'},indent=2)+'\n')
    finally:
        device.command('if BatteryUI.active then BatteryUI.active:onClose() end;LibraryAdapter.read=Library._batteryReview;Library._batteryReview=nil;return true')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--serial',required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();review(Emulator(a.serial),a.out)
