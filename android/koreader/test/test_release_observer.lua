-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Emulator observers must not perturb production reads or invent cache evidence.
return function(test,eq,ok,here)
    local drivers=here.."/../../../tools/e2e/android/"
    local function harness(owned)
        local h={now=0,opens=0,events={},q={}}
        local e=setmetatable({Store={},Badge={start=function() end,finish=function() end},
            now_s=function() return h.now end,os={time=function() return 10 end},
            time={realtime=function() return 123.456 end,to_s=function(v) return v end},
            io={open=function()
                h.opens=h.opens+1;return {write=function() end,close=function() end}
            end},plugin={onSuspend=function() end},
            Companion={ACTION={PATCH="patch"},send=function() end},
            UIManager={scheduleIn=function(_,delay,fn) h.q[#h.q+1]=fn end},
            require=function(name)
                eq(name,"json");return {encode=function(v) h.events[#h.events+1]=v;return "{}" end}
            end}, {__index=_G})
        h.e=e;e.UI=e.UIManager
        setfenv(e.plugin.onSuspend,e)
        local function populated() return {items={{key="synthetic"},{key="synthetic-2"}}},27 end
        if owned then
            e.LibraryAdapter={read=populated}
            e.Store.library=function() error("owned observer touched Store") end
            e.HomeHost={active={paintTo=function() end,turn=function() e.LibraryAdapter.read();e.LibraryAdapter.read() end}}
        else
            e.Store.read=populated
            e.Mirror={catalog=function() return {loadDashboardRoot=function() e.Store.read() end} end}
        end
        function h.load(name) local f=assert(loadfile(drivers..name));setfenv(f,e);f() end
        return h
    end
    test("owned release observer counts ready memory rows without per-read IO",function()
        local h=harness(true);local e=h.e;local old=e.Store.library
        h.load("release_driver.lua")
        for _=1,5 do local result,bytes=e.LibraryAdapter.read();eq(#result.items,2);eq(bytes,27) end
        eq(h.opens,0);eq(e.Store.library,old)
        e.ReleaseE2e.browse(0)
        eq(h.opens,1);eq(#h.events,1)
        eq(h.events[1].kind,"cache.read");eq(h.events[1].value.reads,2);eq(h.events[1].value.rows,4)
        eq(e.ReleaseE2e.browses,1)
    end)
    test("legacy release observer retains its Store boundary without per-read IO",function()
        local h=harness(false);local e=h.e;h.load("release_driver.lua")
        e.Store.read();eq(h.opens,0)
        e.ReleaseE2e.browse(0)
        eq(h.opens,1);eq(h.events[1].kind,"cache.read");eq(h.events[1].value.reads,1)
    end)
    test("refresh observes and restores actual native drawing without journal IO",function()
        local h=harness(true);local e=h.e
        local draw=function() h.now=h.now+.04;return "painted" end
        e.HomeHost.active.paintTo=draw
        h.load("responsiveness_driver.lua")
        e.ResponsivenessE2e.begin("refresh")
        eq(e.HomeHost.active:paintTo(),"painted");eq(h.opens,0)
        e.ResponsivenessE2e.monitorEnd();table.remove(h.q,1)()
        eq(e.HomeHost.active.paintTo,draw)
        e.ResponsivenessE2e.status();local r=h.events[#h.events]
        eq(r.paints,1);eq(r.last_draw_ms,40);eq(r.max_draw_ms,40)
        eq(r.max_stall_context.last_draw_ms,40)
    end)
    test("responsiveness peak records time and safe native phase breadcrumbs",function()
        local h=harness(true);local e=h.e
        e.ReleaseE2e={phase="Manifest",last_action="page-list",browses=12,action_ms=40,action_at=.01}
        e.HomeHost.active.list_layout={}
        h.load("responsiveness_driver.lua")
        e.ResponsivenessE2e.begin("refresh")
        h.now=.16;table.remove(h.q,1)()
        e.ResponsivenessE2e.monitorEnd();h.now=.18;table.remove(h.q,1)()
        e.ResponsivenessE2e.status()
        local r=h.events[#h.events]
        ok(r.max_stall_ms>100);eq(r.max_stall_wall_ms,123456);eq(r.max_stall_elapsed_ms,160)
        eq(r.max_stall_context.phase,"Manifest");eq(r.max_stall_context.action,"page-list")
        eq(r.max_stall_context.surface,"list");eq(r.max_stall_context.browse,12)
        eq(r.max_stall_context.action_ms,40)
    end)
end
