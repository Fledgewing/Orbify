-- SPDX-License-Identifier: MIT
-- Loaded through the existing emulator command driver. Observes real production
-- methods; never replaces an adapter, database, network transport or clock.
local E={starts=0,finishes=0,browses=0,catalog_duplicates=0}
local json=require('json')
-- Companion Lua snapshots carry byte strings. Emit ASCII JSON so native labels
-- containing a middle dot cannot corrupt the host's UTF-8 command envelope.
local function encode(v)
    return json.encode(v):gsub('[\128-\255]',function(c) return string.format('\\u%04x',string.byte(c)) end)
end
local function event(kind,value)
    local f=assert(io.open('/sdcard/koreader/release-events.jsonl','a'))
    f:write(encode({kind=kind,value=value,at=os.time()}),'\n');f:close()
end
-- Observe accepted catalog invalidations; the real interface still decides
-- whether the completion poll and companion event describe one publication.
if Library and Library.changed then
    local changed=Library.changed
    local owner,seen,order=nil,{},{}
    Library.changed=function(ev)
        if ev and ev.refresh_run and (ev.kind=='catalog' or ev.kind=='library_source') then
            if owner~=ev.owner then owner,seen,order=ev.owner,{},{} end
            local key=ev.refresh_run..':'..tostring(ev.refresh_outcome or '')..':'..tostring(ev.refresh_percent or '')
            if seen[key] then E.catalog_duplicates=E.catalog_duplicates+1
            else
                seen[key]=true;order[#order+1]=key
                if #order>8 then seen[table.remove(order,1)]=nil end
            end
        end
        return changed(ev)
    end
end
-- Observe the production UI boundary in memory. The owned client no longer
-- reads Store at all. The legacy source still exposes its cached Store read.
-- Journal only once after a browse; observing a row never performs file IO.
E.cache_reads,E.cache_rows=0,0
local reader=LibraryAdapter and LibraryAdapter.read and LibraryAdapter or Store
local read_name=reader==LibraryAdapter and 'read' or Store.library and 'library' or 'read'
local read=reader[read_name]
reader[read_name]=function(...)
    local result,bytes=read(...)
    local body=type(result)=='table' and (result.body or result)
    if type(body)=='table' and type(body.items)=='table' and #body.items>0 then
        E.cache_reads=E.cache_reads+1;E.cache_rows=E.cache_rows+#body.items
    end
    return result,bytes
end
function E.mark(name) event('mark',name) end
function E.cacheOnly(enabled)
    -- Legacy UI already uses this shipping guard for cached-only navigation.
    -- The companion's HTTP executor remains online throughout the stress run.
    if OC then OC.cache_only=enabled and true or nil end
end
local start=Badge.start
Badge.start=function(manual,...)
    if manual then E.starts=E.starts+1 end
    event('badge.start',{starts=E.starts,manual=manual==true})
    return start(manual,...)
end
local finish=Badge.finish
Badge.finish=function(text,s,...)
    if s and s.why=='finished' or text==nil then E.finishes=E.finishes+1 end
    event('badge.finish',{done=E.finishes,why=s and s.why,text=text})
    return finish(text,s,...)
end
function E.status()
    assert(not E.loop_error,E.loop_error)
    local s
    if Library and Library.catalogSnapshot then s=Library.catalogSnapshot()
    else s=Mirror.status() end
    local v={}
    for _,k in ipairs({'run','running','op','pct','done','total','left','why','phase','phase_done','beat','failures','retry_at','pause_label','notice_label'}) do v[k]=s[k] end
    if Mirror then v.retry_at=Mirror.retry_at;v.pause_label=Mirror.retry_text end
    v.active=(Library and Library.catalog_active or Mirror and Mirror.busy)==true
    E.phase=s.phase
    v.starts=E.starts;v.finishes=E.finishes;v.browses=E.browses;v.cache_reads=E.cache_reads;v.catalog_duplicates=E.catalog_duplicates
    event('status',v)
    return encode(v)
end
function E.full()
    if Library and Library.fullRefresh then assert(Library.fullRefresh())
    else OC.menuFullRefresh() end
    event('full',true)
end
function E.home()
    if HomeHost then HomeHost.show()
    else plugin:smartHome('e2e',nil,'bookorbit') end
    event('home',true)
end
function E.browse(n)
    local before,rows=E.cache_reads,E.cache_rows
    E.action_at=now_s();E.last_action="browse"
    if HomeHost then
        local h=assert(HomeHost.active)
        if n%3==0 then
            E.last_action=h.list_layout and "leave-list" or "turn-home"
            if h.list_layout then h:onClose() else h:turn(1) end
        elseif not h.list_layout then
            E.last_action="open-all";h:showList('All books','all',{sort='title'})
        else
            E.last_action="page-list";h:listPage(n%2==0 and -1 or 1)
        end
    else
        local cat=assert(Mirror.catalog())
        if n%3==0 then E.last_action="legacy-home";cat:loadDashboardRoot()
        else E.last_action="legacy-list";cat:loadBooks({sort='title',order='asc',page=1+n%4,size=25},'All books',false) end
    end
    E.action_ms=(now_s()-E.action_at)*1000
    E.browses=E.browses+1
    if E.cache_reads>before then
        event('cache.read',{browse=E.browses,reads=E.cache_reads-before,rows=E.cache_rows-rows})
    else event('browse',E.browses) end
end
function E.loop(enabled)
    E.cacheOnly(enabled)
    E.loop_token=enabled and {} or nil
    local token=E.loop_token
    if not token then return end
    local n=0
    local function tick()
        if E.loop_token~=token then return end
        local ok,err=pcall(E.browse,n)
        if not ok then
            E.loop_error=tostring(err);E.loop_token=nil;event('loop.error',E.loop_error)
            return
        end
        n=n+1
        UI:scheduleIn(.05,tick)
    end
    UI:scheduleIn(.05,tick)
end
local method=plugin.onSuspend
if type(method)=="table" then method=method.f end
getfenv(method).ReleaseE2e=E
return true
