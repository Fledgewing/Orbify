#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""LOOK visual review: four production screens on a disposable M8C emulator."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import time
from run import Emulator, ROOT
from home import seed

FILES=("ko/ui/kit.lua","ko/ui/settings_page.lua","ko/settings_view.lua","ko/home_widgets.lua")

def review(d,out,phase,base,seed_books):
    out.mkdir(parents=True,exist_ok=True)
    d.shell("wm","size","1404x1872");d.shell("wm","density","300")
    d.shell("am","force-stop","org.koreader.launcher")
    with tempfile.TemporaryDirectory() as folder:
        for name in FILES:
            dest=Path(folder)/Path(name).name
            source=ROOT/"android/koreader/orbit.koplugin"/name
            dest.write_bytes(subprocess.check_output(["git","show",base+":android/koreader/orbit.koplugin/"+name],cwd=ROOT) if phase=="before" else source.read_bytes())
            d.push(dest,"/sdcard/koreader/plugins/orbit.koplugin/"+name)
    if seed_books:seed(d)
    d.shell("settings","put","system","screen_off_timeout","2147483647")
    d.shell("svc","power","stayon","true")
    d.shell("am","start","-n","org.koreader.launcher/.MainActivity")
    d.wait_driver();d.wait_companion();d.dismiss_color_notice()
    d.command('local w=top();if w and type(w.text)=="string" and w.text:find("BookSync Companion needs",1,true) then click("Later") end;Library.companion.setupLater();Library.settings.write("news_012_pending",false);local ui=liveUI();if ui and ui.document then ui:onClose() end;HomeHost.show();return true')
    d.command('AccountView.open();AccountView.active:command("account.signIn",{server="https://fixture.example.test",username="reader",password="fixture"});return true')
    deadline=time.monotonic()+20
    while d.command('return AccountView.active.state.signedIn and "ready" or "pending"')!="ready":
        if time.monotonic()>deadline:raise TimeoutError("fixture sign-in")
        time.sleep(.2)
    d.command('AccountView.active:close();assert(HomeEditor.save(Layout.default()));Library.settings.write("last_sleep_sync",{at=os.time()-720,ok=true});Library.retry();HomeHost.show();return true')
    capture(d,out,phase,base)

def capture(d,out,phase,base):
    out.mkdir(parents=True,exist_ok=True)
    d.wait_projection()
    native_covers=None
    retained_covers=None
    if phase=="after":
        native_covers=d.command('local h=assert(HomeHost.active);h:rebuild();local n=0;local function visit(w) if type(w)~="table" then return end;if w.coverExpected then n=n+1;assert(w.coverReady,"refresh blanked a published disk cover") end;for _,child in ipairs(w) do visit(child) end end;visit(h);assert(n>0,"fixture has no disk covers");return n')
        retained_covers=d.command('local before={};for key,e in pairs(HomeWidgets.coverImages) do if e.refs>0 and e.image then before[key]=e.image end end;for i=1,3 do HomeHost.active:rebuild();for key,image in pairs(before) do assert(HomeWidgets.coverImages[key].image==image,"unchanged refresh replaced a bitmap") end end;local n=0;for _ in pairs(before) do n=n+1 end;return n')
    # Compare settled production screens; first-paint/refresh behavior has separate assertions.
    time.sleep(2)
    d.command('UI:forceRePaint();return true');d.shot(out/"home.png")
    checks={"phase":phase,"base":base,"sourceCommit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),"size":[1404,1872],"dpi":300,"server":"fake ServerAdapter","nativeCoversReadyBeforeRepaint":native_covers,"unchangedBitmapsRetainedAcrossThreeRefreshes":retained_covers,"screens":{}}
    for name,group in (("settings",None),("sync","sync"),("reading","reading")):
        d.command('while SettingsView.active do local v=SettingsView.active;v.onBack=nil;v:close() end;plugin:showSettings('+ (json.dumps(group) if group else '')+');return true')
        time.sleep(.4);d.command('UI:forceRePaint();return true');d.shot(out/(name+".png"))
        checks["screens"][name]=d.command('local v=SettingsView.active;local out={};for _,r in ipairs(v.dialog.buttons) do for _,b in ipairs(r) do out[#out+1]=b.text end end;return table.concat(out," | ")')
    (out/"checks.json").write_text(json.dumps(checks,indent=2)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--serial",required=True);p.add_argument("--out",required=True,type=Path)
    p.add_argument("--phase",choices=("before","after"),required=True)
    p.add_argument("--base",default="fec53955");p.add_argument("--seed",action="store_true")
    p.add_argument("--capture-only",action="store_true",help="Capture an already initialized fixture without restaging")
    a=p.parse_args()
    if a.capture_only:capture(Emulator(a.serial),a.out,a.phase,a.base)
    else:review(Emulator(a.serial),a.out,a.phase,a.base,a.seed)
