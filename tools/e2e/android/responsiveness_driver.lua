-- SPDX-License-Identifier: MIT
-- Emulator-only observation of production UI calls and elapsed main-loop time.
-- Never replaces data, transport, scheduling, query plans or the production clock.
local P={}
local json=require('json')
local function encode(v) return json.encode(v) end
local function count(name,object,key)
    if not object or type(object[key])~='function' then return end
    local original=object[key]
    object[key]=function(...)
        if P.active then P.active[name]=(P.active[name] or 0)+1 end
        return original(...)
    end
end
count('reads',LibraryAdapter,'read')
count('sqlite_reads',Store,'library')
count('store_reads',Store,'read')
count('store_file_reads',Store,'readFile')
local send=Companion.send
Companion.send=function(action,...)
    if P.active and action==Companion.ACTION.PATCH then P.active.patches=P.active.patches+1 end
    return send(action,...)
end
count('lookups',OC,'lookup')
count('probes',OC,'probe')
-- Attribute socket/hex and event dispatch work too; paint spans alone cannot
-- explain a scheduler gap. These wrappers preserve the single return value and
-- record scalars only while a measurement is active, with no logging or file IO.
local function timeCall(name,object,key)
    if not object or type(object[key])~='function' then return end
    local original=object[key]
    object[key]=function(...)
        if not P.active then return original(...) end
        local s=P.active;local began=now_s()
        local result=original(...)
        s[name]=math.max(s[name] or 0,(now_s()-began)*1000)
        return result
    end
end
timeCall('max_channel_drain_ms',Channel,'drain')
timeCall('max_event_dispatch_ms',Library,'receiveEvents')
timeCall('max_snapshot_delivery_ms',Library,'receiveSnapshot')
local function homeReady()
    local h=HomeHost.active
    if not h or topWidget()~=h then return false end
    if h.list_layout then
        return h.list_result and not h.list_result.pending and #h.list_result.items>0
    end
    if not h.signatures or not next(h.signatures) then return false end
    for _,body in pairs(h.signatures) do
        local v=Cache.decode(body)
        if type(v)=='table' and v.pending then return false end
    end
    return true
end
function P.homeReady() return homeReady() and (HomeHost.active.library_total or 0)>=10000 end
local function ready(op)
    if op=='details' then return ReaderPanel.sheet and ReaderPanel.sheet.model.key~=nil end
    if op=='collections' then return StorageUI.active and StorageUI.active.data and not StorageUI.active.data.pending end
    return homeReady()
end
local function breadcrumb(now,s)
    local e=ReleaseE2e or {};local h=HomeHost and HomeHost.active
    return {phase=e.phase,action=e.last_action,browse=e.browses,
        action_ms=e.action_ms,action_age_ms=e.action_at and (now-e.action_at)*1000,
        last_draw_ms=s.last_draw_ms,max_draw_ms=s.max_draw_ms,
        max_channel_drain_ms=s.max_channel_drain_ms,max_event_dispatch_ms=s.max_event_dispatch_ms,
        max_snapshot_delivery_ms=s.max_snapshot_delivery_ms,
        surface=ReaderPanel and ReaderPanel.sheet and "details" or StorageUI and StorageUI.active and "collections"
            or h and (h.series_key and "series" or h.list_layout and "list" or "home") or "other"}
end
-- Each open is measured cold, as on its first visit: drop the reader's memory
-- snapshots and sent markers (a restarted KOReader has neither), so the open
-- waits for the companion's projection exactly as the first sample does.
function P.cold()
    LibraryAdapter.snapshots,LibraryAdapter.snapshot_order={},{}
    LibraryAdapter.reset()
end
function P.begin(op)
    assert(not P.active,'measurement already active')
    local s={operation=op,started=now_s(),max_stall_ms=0,reads=0,sqlite_reads=0,store_reads=0,lookups=0,probes=0,paints=0,store_file_reads=0,patches=0,max_draw_ms=0}
    P.active=s;P.result=nil
    local expected=s.started+.01
    local function pulse()
        if P.active~=s then return end
        local now=now_s()
        local lag=(now-expected)*1000
        if lag>s.max_stall_ms then
            s.max_stall_ms=lag;s.max_stall_elapsed_ms=(now-s.started)*1000
            s.max_stall_wall_ms=time and time.realtime and time.to_s(time.realtime())*1000 or os.time()*1000
            s.max_stall_context=breadcrumb(now,s)
        end
        if s.finished or (op=='idle' and now-s.started>=5) or (op~='idle' and op~='refresh' and s.paints>0 and ready(op)) then
            s.elapsed_ms=(now-s.started)*1000;s.started=nil
            if s.target then s.target.paintTo=s.original_paint;s.target=nil;s.original_paint=nil end
            P.result=s;P.active=nil;return
        end
        if op~="refresh" and now-s.started>30 then
            s.error='projection did not become ready';s.elapsed_ms=(now-s.started)*1000;s.started=nil
            if s.target then s.target.paintTo=s.original_paint;s.target=nil;s.original_paint=nil end
            P.result=s;P.active=nil;return
        end
        expected=now+.01;UIManager:scheduleIn(.01,pulse)
    end
    UIManager:scheduleIn(.01,pulse)
    if op=='home' then HomeHost.show()
    elseif op=='all' then HomeHost.active:showList('Library','all',{sort='title'})
    elseif op=='authors' then HomeHost.active:showList('Authors','all',{group='author'})
    elseif op=='series' then HomeHost.active:showList('Series','all',{group='series'})
    elseif op=='search' then HomeHost.active:showList('Search','search',{q='Synthetic',sort='match'})
    elseif op=='collections' then StorageUI.show('collections',function(row) HomeHost.active:showList(row.title,{kind='collection',key=row.key}) end)
    elseif op=='details' then
        local h=assert(HomeHost.active)
        local row=assert(h.list_result and h.list_result.items and h.list_result.items[1],'open a populated list before Details')
        ReaderPanel.details(assert(row.key))
    elseif op~='idle' and op~='refresh' then error('unknown responsiveness operation') end
    if op~='idle' then
        local target=op=='details' and ReaderPanel.sheet or op=='collections' and StorageUI.active or HomeHost.active
        s.target=assert(target);s.original_paint=assert(target.paintTo)
        local draw=s.original_paint
        target.paintTo=function(self,...)
            local began=now_s()
            local result=draw(self,...)
            local ended=now_s()
            if P.active==s then
                s.paints=s.paints+1;s.last_draw_ms=(ended-began)*1000
                if s.last_draw_ms>s.max_draw_ms then
                    s.max_draw_ms=s.last_draw_ms;s.max_draw_elapsed_ms=(ended-s.started)*1000
                    s.max_draw_context=breadcrumb(ended,s)
                end
            end
            return result
        end
    end
    return true
end
function P.monitorEnd() assert(P.active and P.active.operation=="refresh");P.active.finished=true;return true end
function P.status() return encode(P.result or {pending=true}) end
local method=plugin.onSuspend;if type(method)=='table' then method=method.f end
getfenv(method).ResponsivenessE2e=P
return true
