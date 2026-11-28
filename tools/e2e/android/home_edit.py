#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""HOMEED: native edit exit, unchanged publication, empty placements and header proof."""
import argparse
import json
from pathlib import Path
import time
from run import Emulator


def capture(device, out):
    out.mkdir(parents=True, exist_ok=True)
    def shot(name):
        device.command('UI:forceRePaint();return true')
        time.sleep(.3)
        device.shot(out / (name + '.png'))
    def covers():
        deadline=time.monotonic()+20
        code=('local count,missing=0,0;local function visit(w) if type(w)~="table" then return end;'
              'if w.coverExpected then count=count+1;if not w.coverReady then missing=missing+1 end end;'
              'for _,c in ipairs(w) do visit(c) end end;visit(HomeHost.active);'
              'return missing==0 and count>0 and "ready" or "pending"')
        while device.command(code)!='ready':
            if time.monotonic()>deadline:raise TimeoutError('Home covers did not paint')
            time.sleep(.2)
    print('Capturing edit exits', flush=True)
    for how in ('done','back'):
        device.command('assert(HomeEditor.save(Layout.default()));HomeHost.show();return true')
        device.wait_projection();shot('home-'+how+'-before');covers()
        device.command('HomeEditor.show(HomeHost.active);local e=top();e.model.selected="resume";e:rebuild();click("Size");return true')
        shot('editor-selected')
        if how=='done':device.command('click("Done");assert(top()==HomeHost.active);return true')
        else:
            device.shell('input','keyevent','4')
            device.command('assert(top().name=="booksync_home_editor" and top().model.selected==nil);return true')
            device.shell('input','keyevent','4')
            device.command('assert(top()==HomeHost.active);return true')
        device.wait_projection();shot('home-'+how);covers()
        # Observe the same path as a companion notification, after native paint.
        device.command('HomeHost.active.e2ePaintedTree=HomeHost.active[1];HomeHost.active:invalidate();return true')
        device.command('local h=HomeHost.active;assert(h[1]==h.e2ePaintedTree,"unchanged publication replaced painted input/cover tree");h.e2ePaintedTree=nil;return true')
        covers()
        # Real Android tap, rather than invoking the exposed callback.
        device.shell('input','tap','925','76')
        device.command('local dialog;for _,entry in ipairs(UI._window_stack) do if entry.widget.title=="Search library" then dialog=entry.widget end end;assert(dialog,"Home did not receive Search tap");UI:close(dialog);return true')
        shot('home-'+how+'-after-tap')
    print('Capturing empty widgets and edit bar', flush=True)
    device.command('assert(HomeEditor.save(Layout.default()));HomeHost.show();return true')
    device.wait_projection();covers()
    device.command('HomeEditor.show(HomeHost.active);return true');shot('editor-bar')
    device.command('click("Done");return true');device.wait_projection()
    # Only the presentation port is faked; use normal placement resolution and cards.
    device.command('HomeHost.active.e2eAdapter=LibraryAdapter;local original=LibraryAdapter;local env=getmetatable(getfenv(1)).__index;env.LibraryAdapter=setmetatable({read=function(raw) local q=Cache.decode(raw);if q.op=="capabilities" then local r,b=original.read(raw);r.lists={read=false};r.wantToRead=false;return r,b end;return original.read(raw) end},{__index=original});HomeHost.active:rebuild();UI:setDirty(HomeHost.active,"ui");return true')
    try:
        shot('home-empty')
        device.command('local h=HomeHost.active;assert(h.presentation.lists.snapshot.state=="empty");assert(h.presentation.want.snapshot.state=="empty");return true')
    finally:
        device.command('local h=HomeHost.active;getmetatable(getfenv(1)).__index.LibraryAdapter=h.e2eAdapter;h.e2eAdapter=nil;h:rebuild();UI:setDirty(h,"ui");return true')
    device.wait_projection();covers();shot('header-after')
    device.shell('input','tap','1192','76')
    device.command('assert(top()~=HomeHost.active,"gear did not open settings");return true')
    shot('settings-from-gear')
    device.shell('input','keyevent','4')
    device.command('HomeHost.show();HomeHost.active:menu();local w=top();for _,r in ipairs(w.buttons) do for _,b in ipairs(r) do assert(b.text~="BookSync settings") end end;return true')
    shot('home-menu')
    device.command('click("Cancel");return true')
    (out/'checks.json').write_text(json.dumps({'size':[1404,1872],'dpi':300,'checks':[
        'Done and Android Back release editor input','unchanged publication retains painted tree',
        'covers ready before and after edit exit and unchanged publication','real Android Search tap after both exits',
        'placed unavailable Lists and Want to read render empty','real Android gear tap opens settings',
        'overflow omits BookSync settings'],'server':'fake ServerAdapter','render':'native KOReader'},indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--serial',required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();capture(Emulator(a.serial),a.out)
