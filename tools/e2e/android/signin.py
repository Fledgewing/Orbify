#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""SIGNIN native draft/submit proof on a disposable M8C-sized emulator."""
import argparse
import json
from pathlib import Path
import time
from run import Emulator


def review(device, out):
    out.mkdir(parents=True, exist_ok=True)
    device.wait_companion()
    device.dismiss_color_notice()
    device.command('Library.companion.setupLater();local w=top();if w and type(w.text)=="string" and w.text:find("setup steps",1,true) then click("Later") end;AccountView.open("account");return true')
    def shot(name):
        time.sleep(.4)
        device.shot(out / (name + '.png'))
    device.command('local v=AccountView.active;v.state={signedIn=false};v.server="";v.username="";v.password=nil;v:paint();assert(v.dialog.covers_fullscreen);return true')
    shot('empty-form')
    for field, value in [('server', 'https://fixture.example.test'), ('username', 'reader'), ('password', 'wrong')]:
        device.command('AccountView.active:edit(' + json.dumps(field) + ');AccountView.active.editor:setInputText(' + json.dumps(value) + ');return true')
        shot('editing-' + field)
        device.command('local e=AccountView.active.editor;local f=e:getButtonById("field").dimen;local d=e:getButtonById("done").dimen;local k=e._input_widget.keyboard.dimen;assert(f.h==BookSyncUI.new().px(52));assert(f.y+f.h<=k.y and d.y+d.h<=k.y,"editor actions overlap keyboard");return true')
        device.command('AccountView.active.editor:onCloseDialog();assert(AccountView.active.' + field + '==' + json.dumps(value) + ');return true')
    shot('filled-form')
    # Hold only the fixture completion callback so the real in-flight page can
    # be captured deterministically; dispatch still calls the normal worker port.
    device.command('local original=Library.accountCommand;Library.accountCommand=function(op,args,done) return original(op,args,function(result) AccountView.active.fixtureRelease=function() done(result) end end) end;local v=AccountView.active;assert(v.dialog:getButtonById("save").enabled);v.dialog:getButtonById("save").callback();Library.accountCommand=original;assert(v.busy);return true')
    shot('signing-in')
    deadline=time.monotonic()+20
    while device.command('return AccountView.active.fixtureRelease and "ready" or "pending"') == 'pending':
        if time.monotonic() > deadline: raise TimeoutError('fixture completion')
        time.sleep(.2)
    device.command('AccountView.active.fixtureRelease();AccountView.active.fixtureRelease=nil;return true')
    deadline = time.monotonic()+20
    while device.command('return AccountView.active.busy and "busy" or "done"') == 'busy':
        if time.monotonic() > deadline: raise TimeoutError('sign-in completion')
        time.sleep(.2)
    device.command('assert(AccountView.active.error);return true')
    shot('error')
    for code in ('unavailable', 'too-old', 'two-step'):
        device.command('local v=AccountView.active;v.error=AccountPlan.error(' + json.dumps(code) + ');v:paint();return true')
        shot('error-' + code)
    device.command('AccountView.active:edit("password");AccountView.active.editor:setInputText("fixture");AccountView.active.editor:onCloseDialog();AccountView.active.dialog:getButtonById("save").callback();return true')
    deadline=time.monotonic()+20
    while device.command('return AccountView.active.busy and "busy" or "done"') == 'busy':
        if time.monotonic() > deadline: raise TimeoutError('sign-in success')
        time.sleep(.2)
    device.command('assert(AccountView.active.state.signedIn);assert(AccountView.active.page=="result");return true')
    shot('signed-in-result')
    device.command('local v=AccountView.active;v.fixtureState=v.state;v.state={signedIn=true,server="https://fixture.example.test",username="reader",sync={set=true,origin="user"},opds={set=true,origin="account",outcome="created"}};v:paint();return true')
    shot('result-kept-created')
    device.command('local v=AccountView.active;v.state=v.fixtureState;v.fixtureState=nil;return true')
    device.command('AccountView.active.dialog:getButtonById("done").callback();return true')
    shot('signed-in')
    # Native rendering of the adapter's public upgrade contract. JVM adoption tests
    # establish the real encrypted import; this fixture must not invent account tokens.
    device.command('local v=AccountView.active;v.state={signedIn=false,server="https://fixture.example.test/api/v1",username="reader",sync={set=true,available=true,origin="user"}};v:form("account");assert(v.password==nil);return true')
    shot('adopted-sync-prefill')
    (out/'checks.json').write_text(json.dumps({'size':[1404,1872],'dpi':300,'drafts':'native editor Back commits each field','submit':'native save button to fixture ServerAdapter','editor':'single visible line; field and Done above docked keyboard','upgrade':'native public-state rendering; encrypted import/idempotency/redaction verified by JVM tests'},indent=2)+'\n')

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--serial',required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    review(Emulator(a.serial),a.out)
