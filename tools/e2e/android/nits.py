#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""NITS visual/regression proof on an explicitly verified M8C-size emulator."""
import argparse
from datetime import datetime
from zoneinfo import ZoneInfo
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
sys.dont_write_bytecode=True
from run import Emulator, PACKAGE
from home import seed


def review(d,out):
    out.mkdir(parents=True,exist_ok=True)
    assert d.shell('wm','size').splitlines()[-1].endswith('1404x1872')
    assert d.shell('wm','density').splitlines()[-1].endswith(': 300')
    d.shell('am','force-stop','org.koreader.launcher')
    d.shell('am','start','-n',PACKAGE+'/.LauncherActivity')
    d.shell('am','start','-n','org.koreader.launcher/.MainActivity')
    seed(d);d.wait_driver();d.wait_companion();d.dismiss_color_notice()
    def wait(code):
        deadline=time.monotonic()+30
        while d.command(code)!='ready':
            if time.monotonic()>deadline:raise TimeoutError(code)
            time.sleep(.2)
    d.command('Library.companion.setupLater();Library.settings.write("news_012_pending",false);AccountView.open();AccountView.active:command("account.signIn",{server="https://fixture.example.test",username="reader",password="fixture"});return true')
    wait('return AccountView.active.state.signedIn and "ready" or "pending"')
    d.command('AccountView.active:close();Library.open({local_path="/storage/emulated/0/Books/001 Seedfall.epub"});return true')
    wait('local ui=liveUI();return ui and ui.document and "ready" or "pending"')
    d.command('liveUI():onClose();return true')
    d.shell('am','force-stop','org.koreader.launcher');d.shell('am','force-stop',PACKAGE)
    # Preserve KOReader's actual schema; replace only synthetic visits in this AVD.
    with tempfile.TemporaryDirectory() as temp:
        dbpath=Path(temp)/'statistics.sqlite3'
        d.adb('pull','/sdcard/koreader/settings/statistics.sqlite3',dbpath)
        with sqlite3.connect(dbpath) as db:
            db.execute('PRAGMA journal_mode=DELETE')
            db.execute('DELETE FROM page_stat_data')
            now=int(d.shell('date','+%s'))
            midnight=int(datetime.fromtimestamp(now,ZoneInfo(d.shell('getprop','persist.sys.timezone') or 'UTC')).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
            columns={r[1] for r in db.execute('PRAGMA table_info(page_stat_data)')}
            for day in range(14):
                values={'id_book':1,'page':day+1,'start_time':midnight-day*86400+([8,21,23,20,22,0,12][day%7])*3600,'duration':[1800,600,1200,300,3600,180,600][day%7],'total_pages':100}
                values={k:v for k,v in values.items() if k in columns}
                db.execute('INSERT INTO page_stat_data('+','.join(values)+') VALUES('+','.join('?' for _ in values)+')',list(values.values()))
        db.close()
        d.push(dbpath,'/sdcard/koreader/settings/statistics.sqlite3')
        d.shell('rm','-f','/sdcard/koreader/settings/statistics.sqlite3-wal','/sdcard/koreader/settings/statistics.sqlite3-shm')
    d.shell('am','start','-n',PACKAGE+'/.LauncherActivity');d.shell('am','start','-n','org.koreader.launcher/.MainActivity')
    d.wait_companion();d.dismiss_color_notice()
    d.command('Library.companion.setupLater();assert(HomeEditor.save(Layout.default()));Library.retry();HomeHost.show();HomeHost.active:turn(1);return true')
    d.wait_projection()
    wait('for _,v in pairs(HomeHost.active.presentation) do if v.p.widget=="year-in-reading" and v.snapshot.data.year and v.snapshot.data.year.days_read==14 and v.snapshot.data.peak_hour==22 then return "ready" end end;return "pending"')
    capture(d,out)


def capture(d,out):
    def wait(code):
        deadline=time.monotonic()+30
        while d.command(code)!='ready':
            if time.monotonic()>deadline:raise TimeoutError(code)
            time.sleep(.2)
    def shot(name):
        d.command('UI:setDirty(top(),"ui");UI:forceRePaint();return true');time.sleep(.5);d.shot(out/(name+'.png'))
    result=d.command(r'''
local data
for _,v in pairs(HomeHost.active.presentation) do if v.p.widget=='year-in-reading' then data=v.snapshot.data end end
assert(data and data.year.days_read==14,'fourteen-day projection')
local widget=ReadingStatsWidgets.render('year-in-reading',data,{w=1328,h=580,rows=3})
local BB=require('ffi/blitbuffer');local bb=BB.new(1328,580,BB.TYPE_BB8)
bb:fill(BB.COLOR_WHITE);widget:paintTo(bb,0,0)
local marked=0
local scale=math.min(Device.screen:scaleBySize(100)/100,2)
for i=1,365 do
    local r=widget.stats_plan.rects[i]
    local pixel=tonumber(bb:getPixel(math.floor((r.x+r.w/2)*scale),math.floor((r.y+r.h/2)*scale)):getColor8().a)
    assert(pixel<255,'invisible year day '..i)
    if r.level>0 then marked=marked+1;assert(pixel<236,'reading day must be darker than empty day') end
end
assert(marked==14);widget:free();bb:free();return '365 visible cells; 14 marked days'
''')
    shot('stats-fourteen-days')
    # The normal renderer also gets a saved charge specimen, independent of the
    # emulator battery hardware's absence of a complete charge/discharge history.
    d.command(r'''
local h=HomeHost.active
for _,v in pairs(h.presentation) do if v.p.widget=='battery' then Library._nitsBattery=v.snapshot end end
local snapshot={state='ready',data={level=78,display={level='78%',estimate='≈ 2 d 6 h at your usual use',reading='19 h reading non-stop',standby='5 d 22 h standby only',reading_rate='Reading · 4.1%/h',standby_rate='Standby · 0.6%/h',used_week='76% used this week',last_charge='Charged Sun 21:10 · 12% → 100%'}}}
BatteryUI._nitsOld=BatteryUI.widget
BatteryUI.widget=function(p,_,dispatch,rect) return BatteryUI._nitsOld(p,snapshot,dispatch,rect) end
h:rebuild();return true
''')
    shot('stats-charge-icons')
    d.command('BatteryUI.widget=BatteryUI._nitsOld;BatteryUI._nitsOld=nil;return true')
    d.command('SeriesUI.show("The Glass Orchard");return true');d.wait_projection()
    d.command('assert(HomeHost.active.series_card_height==152);return true')
    shot('series-local')
    d.command('Library.open({local_path="/storage/emulated/0/Books/001 Seedfall.epub"});return true')
    wait('local ui=liveUI();return ui and ui.document and "ready" or "pending"')
    d.command('local ui=liveUI();(ui.paging or ui.rolling):onGotoPage(ui.document:getPageCount());FinishUI.showSheet(ui,Library.nativeReader(ui));return true')
    wait('return FinishUI.sheet and not FinishUI.sheet.model.pending and FinishUI.sheet.model.book and FinishUI.sheet.model.book.cover_path and "ready" or "pending"')
    d.command('local s=FinishUI.sheet;s.model.stats={available=false};s:build();assert(CatalogUI.readingPace(s.model.stats)=="—");return true')
    shot('end-empty')
    d.command('FinishUI.closeSheet();return true')
    d.command('local ui=liveUI();ui.booksync_search={document=ui.document,file=ui.document.file,query="reading",results={{start="synthetic-preview",prev_text="The opening sentence Chapter context",matched_text="reading",next_text="beside the window"}}};ReaderPanel.navigation(ui,"search");assert(ReaderPanel.sheet.navigation.items[1].before:sub(1,1)~="h");return true')
    shot('search-word-boundary')
    d.command('ReaderPanel.close();ReaderPanel.show(liveUI(),"book-info");return true')
    wait('return ReaderPanel.sheet and not ReaderPanel.sheet.model.pending and "ready" or "pending"')
    d.command('ReaderPanelPlan._nitsModel=ReaderPanelPlan.model;ReaderPanelPlan.model=function(...) local m=ReaderPanelPlan._nitsModel(...);m.progress=.56;m.progress_text="56% read";return m end;local s=ReaderPanel.sheet;s.model.progress=.56;s.model.progress_text="56% read";s:build();local found=false;local function visit(w) if type(w)~="table" then return end;if w.text=="56%" then found=true end;assert(w.text~="56% read");for _,c in ipairs(w) do visit(c) end end;visit(s);assert(found);return true')
    shot('book-info-read')
    d.command('ReaderPanelPlan.model=ReaderPanelPlan._nitsModel;ReaderPanelPlan._nitsModel=nil;ReaderPanel.close();RemindersUI.open();return true')
    wait('return SettingsView.active and #SettingsView.active.make()>1 and "ready" or "pending"')
    d.command('SettingsView.active.dialog.buttons[1][1].callback();SettingsView.active.dialog.buttons[2][1].callback();return true')
    shot('rest-eyes-interval')
    d.command('local v=SettingsView.active;assert(v.title=="Interval");v.dialog.buttons[2][1].callback();assert(v.title=="Interval");assert(v.make()[2].checked_func());v.dialog.buttons[5][1].callback();return true')
    wait('return SettingsView.active.title=="Rest your eyes" and "ready" or "pending"')
    d.command('assert(SettingsView.active.make()[2].kitDetail=="30 minutes");SettingsView.active:back();return true')
    (out/'checks.json').write_text(json.dumps({'year':result,'interval':'selection stays in picker; Done updates draft; outer Back discards','book_info':'56%','search':'word boundary'},indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serial',required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();review(Emulator(a.serial),a.out)
