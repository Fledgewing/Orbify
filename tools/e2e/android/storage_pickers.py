#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""STORE acceptance on a dedicated emulator; holds only the reply presentation for evidence."""
import argparse
import json
from pathlib import Path
import time
from run import Emulator
from home import seed


def review(d, out):
    out.mkdir(parents=True, exist_ok=True)
    assert d.shell('wm', 'size').splitlines()[-1].endswith('1404x1872')
    d.dismiss_color_notice()
    d.command('if type(top().text)=="string" and top().text:find("BookSync Companion needs",1,true) then click("Later") end;Library.companion.setupLater();return true')
    d.wait_companion()
    seed(d)
    d.command('AccountView.open();AccountView.active:command("account.signIn",{server="https://fixture.example.test",username="reader",password="fixture"});return true')
    d.wait_projection()
    d.command('assert(AccountView.active.state.signedIn);AccountView.active:close();HomeHost.show();return true')
    d.command('if type(top().text)=="string" and top().text:find("BookSync Companion needs",1,true) then click("Later") end;Library.companion.setupLater();Library.storeInit=false;Library.storageCommand("storage.folder",{folder="Books"},function(r) assert(not r.error);Library.storeInit=true end);return true')
    deadline=time.monotonic()+20
    while d.command('return Library.storeInit and "ready" or "pending"')!='ready':
        if time.monotonic()>deadline:raise TimeoutError('initial folder')
        time.sleep(.2)
    d.wait_projection()
    evidence=[]

    def shot(name, code='return true', wait=True):
        result=d.command(code)
        if wait:
            d.wait_projection()
        time.sleep(.3)
        d.shot(out / (name+'.png'))
        evidence.append({'frame':name,'result':result})
        (out/'checks.json').write_text(json.dumps(evidence,indent=2)+'\n')
        print(name,flush=True)

    # Seed then reopen: these assertions run synchronously before the worker can reply.
    d.command('HomeHost.active:showList("Library","all");return true')
    d.wait_projection()
    shot('library-first-paint', 'local h=HomeHost.active;assert(#h.list_result.items>0);h:onClose();h:showList("Library","all");assert(not h.list_result.pending and #h.list_result.items>0 and h.list_result.total==59);return "saved page on first rebuild"', False)
    shot('filter-first-paint','HomeHost.active.filter:show();assert(HomeHost.active.filter.total==59);return "saved count on first paint"',False)
    d.command('HomeHost.active.filter:close();HomeHost.active:onClose();plugin:showSettings("library");return true')
    shot('parent-before','local v=SettingsView.active;v:paint();assert(v.make()[2].detail=="/Books");return true')
    shot('storage-parent','StorageUI.show();return true')
    # Storage has its own pending flag; allow its bounded publication to complete.
    deadline=time.monotonic()+20
    while d.command('return StorageUI.active.data.pending and "pending" or "ready"')!='ready':
        if time.monotonic()>deadline: raise TimeoutError('storage summary')
        time.sleep(.2)
    shot('storage-parent','StorageUI.active:rebuild();return StorageUI.cacheValue()')
    shot('cache-picker','StorageUI.cacheLimit();return true')
    d.command('top():onClose();StorageUI.active:onClose();return true')
    shot('folder-picker','StorageUI.show("folder");return true')
    # The actual worker runs normally. Delay callback adoption to make every dependent
    # surface reviewable during the same in-flight operation, without a production delay.
    shot('change-01-picker','''Library.storeReview={page=StorageUI.active,command=LibraryAdapter.command}
LibraryAdapter.command=function(op,args,done,options)
    if op=="storage.folder" then return Library.storeReview.command(op,args,function(result) Library.storeReview.reply=function() done(result) end end,options) end
    return Library.storeReview.command(op,args,done,options)
end
Library.storeReview.page:run("storage.folder",{folder="BookSync"},true)
assert(Library.storeReview.page.data.folder=="Books" and Library.storeReview.page.busy);return "old folder retained; actual command dispatched"''',False)
    shot('change-02-parent','plugin:showSettings("library");local v=SettingsView.active;assert(v.make()[2].detail=="/Books");return v.make()[1].detail',False)
    shot('change-03-home','while SettingsView.active do local v=SettingsView.active;v.onBack=nil;v:close() end;HomeHost.active:rebuild();UI:show(HomeHost.active);return true',False)
    shot('change-04-library','HomeHost.active:showList("Library","all");assert(not HomeHost.active.list_result.pending and #HomeHost.active.list_result.items>0);return true',False)
    shot('change-05-storage','Library.storeReview.storage=StorageUI.create();UI:show(Library.storeReview.storage);assert(Library.storeReview.storage.data.folder=="Books");assert(Library.storeReview.storage.data.free_label~="Space unavailable");return Library.storeReview.storage.data.folder_label',False)
    d.command('Library.storeReview.storage:onClose();HomeHost.active:onClose();UI:show(Library.storeReview.page);return true')
    deadline=time.monotonic()+20
    while d.command('return Library.storeReview.reply and "ready" or "pending"')!='ready':
        if time.monotonic()>deadline:raise TimeoutError('folder reply')
        time.sleep(.2)
    shot('change-06-applied','LibraryAdapter.command=Library.storeReview.command;Library.storeReview.reply();plugin:showSettings("library");assert(SettingsView.active.make()[2].detail=="/BookSync");return "new folder applied atomically"')
    shot('folder-picker-applied','StorageUI.show("folder");assert(StorageUI.active.data.folder=="BookSync");return true')
    d.command('StorageUI.active:onClose();Library.storeReview=nil;return true')
    return evidence


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--serial',required=True)
    p.add_argument('--out',required=True,type=Path)
    a=p.parse_args()
    review(Emulator(a.serial),a.out)
