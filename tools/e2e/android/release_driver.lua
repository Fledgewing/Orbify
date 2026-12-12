-- SPDX-License-Identifier: MIT
-- Loaded through the existing emulator command driver. Observes real production
-- methods; never replaces an adapter, database, network transport or clock.
local E={starts=0,finishes=0,browses=0,catalog_duplicates=0}
local json=require('json')
local events_path=(e2e_root or '/sdcard/koreader')..'/release-events.jsonl'
-- Companion Lua snapshots carry byte strings. Emit ASCII JSON so native labels
-- containing a middle dot cannot corrupt the host's UTF-8 command envelope.
local function encode(v)
    return json.encode(v):gsub('[\128-\255]',function(c) return string.format('\\u%04x',string.byte(c)) end)
end
local function event(kind,value)
    local f=assert(io.open(events_path,'a'))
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
E.sleep_count=0
if Sleep and Sleep.landed then
    local landed=Sleep.landed
    Sleep.landed=function(ev)
        E.sleep_count=E.sleep_count+1
        event('sleep.completed',{items=ev.items,error=ev.err,scopes_only=ev.scopes_only})
        return landed(ev)
    end
end
E.sync_completed=0
if Library and Library.syncCurrent then
    local sync=Library.syncCurrent
    Library.syncCurrent=function(done)
        return sync(function(ok,...)
            E.sync_completed=E.sync_completed+1;E.sync_ok=ok==true
            -- Product status phrases only; anything else is reduced to its class.
            local why=select(1,...)
            local known={['Synced']=1,['Saved · delivery pending']=1,['Saved · delivery still pending']=1,
                ['Offline · saved on this device']=1,['Saved · awaiting remote place']=1,['Companion sync unavailable']=1,
                unavailable=1,unauthorized=1,forbidden=1,canceled=1,offline=1,['writer-active']=1,invalid=1,missing=1}
            E.sync_why=why==nil and 'none' or known[why] and why or 'other'
            event('sync.completed',{ok=E.sync_ok})
            if done then return done(ok,...) end
        end)
    end
end
-- Count native input that reached KOReader's dispatcher, and mark it settled two
-- UI ticks after its handler returned: callbacks deferred with tickAfterNext have
-- run by then. The hook lives on UIManager so re-attaching keeps one counter.
if not UI.release_e2e_input then
    local G={count=0,settled=0}
    UI.release_e2e_input=G
    local send=UI.sendEvent
    UI.sendEvent=function(self,ev,...)
        local g=ev and (ev.handler=='onGesture' and ev.args and ev.args[1] or ev.handler=='onKeyPress' and {ges='key'})
        if type(g)~='table' then return send(self,ev,...) end
        G.count=G.count+1
        local n=G.count
        G.last={ges=g.ges,direction=g.direction,x=g.pos and g.pos.x,y=g.pos and g.pos.y,top=G.name and G.name(self:getTopmostVisibleWidget())}
        local result={send(self,ev,...)}
        self:tickAfterNext(function() self:tickAfterNext(function() if G.settled<n then G.settled=n end end) end)
        return unpack(result)
    end
end
E.input=UI.release_e2e_input
-- Names known owners only; other widgets report their own short identifier.
function E.input.name(w)
    local u=liveUI and liveUI()
    if w==nil then return 'none' end
    if u and w==u then return 'reader' end
    if HomeHost and w==HomeHost.active then return 'home' end
    if ReaderPanel and w==ReaderPanel.sheet then return 'reader-panel' end
    if FinishUI and w==FinishUI.sheet then return 'finish-sheet' end
    if type(w.name)=='string' and #w.name<=40 and w.name:match('^[%w_%-]+$') then return w.name end
    return 'other'
end
function E.settled(n) return E.input.settled>n and 'ready' or 'pending' end
E.sync_why=nil
-- Read painted geometry only. The host injects Android input; this driver never
-- invokes a control callback to stand in for hit testing or keyboard delivery.
function E.control(id,text)
    UI:forceRePaint()
    local root=topWidget and topWidget() or UI:getTopmostVisibleWidget()
    assert(root,'missing painted control')
    local found={}
    local seen={}
    local function visit(w)
        if type(w)~='table' or seen[w] then return end
        seen[w]=true
        if w.callback and w.enabled~=false and ((id and w.id==id) or (text and w.text==text)) then found[#found+1]=w end
        for _,child in ipairs(w) do visit(child) end
    end
    if id=='home-refresh' and HomeHost and root==HomeHost.active and root.refresh_button then
        found={root.refresh_button}
    elseif id and root.getButtonById then
        local w=root:getButtonById(id)
        if w and w.enabled~=false then found={w} end
    end
    if #found==0 then visit(root) end
    assert(#found>0,'missing painted control')
    assert(#found==1,'ambiguous painted control')
    local d=assert(found[1].dimen,'control has not painted')
    assert(d.w>0 and d.h>0 and d.x>=0 and d.y>=0 and
        d.x+d.w<=Device.screen:getWidth() and d.y+d.h<=Device.screen:getHeight(),'control outside screen')
    return encode({x=math.floor(d.x+d.w/2),y=math.floor(d.y+d.h/2),input=E.input.count})
end
function E.context()
    local u=liveUI()
    local w=topWidget and topWidget() or UI:getTopmostVisibleWidget()
    local title=w and type(w.title)=='string' and w.title or ''
    local a=E.acquisition
    local job=a and Library.downloadState(a.key) or {}
    -- Counts only: whether a tap had a page to turn to, and a Home page to swipe to.
    local ok_pages,reader_page=pcall(function() return u and u.document and
        {current=u.document:getCurrentPage(),count=u.document:getPageCount()} or nil end)
    local ok_home,home_pages=pcall(function() local h=HomeHost.active;if not h or h.list_layout then return nil end
        return #HomeHostPlan.resolve(HomeHost.document(),HomeHost.installed(),h.caps).pages end)
    local function place(path)
        if type(path)~='string' then return 'absent' end
        if path:find('/storage/emulated/0/',1,true)==1 or path=='/storage/emulated/0' then return 'storage-emulated' end
        if path:find('/sdcard',1,true)==1 then return 'sdcard' end
        return 'other'
    end
    local ok_root,root=pcall(function() return Library.downloadRoot() end)
    local painted={}
    pcall(function()
        local allowed={['Sync']=1,['Syncing…']=1,['Set up sync']=1,['Sign in to sync']=1,['Home']=1,['BookSync settings']=1,
            ['Yes']=1,['No']=1,['Undo']=1,['Mark as finished']=1,['View series']=1,['Close']=1,['Done']=1}
        local seen={}
        local function visit(x)
            if type(x)~='table' or seen[x] then return end
            seen[x]=true
            if x.callback and allowed[x.text] then painted[#painted+1]=x.text end
            for _,child in ipairs(x) do visit(child) end
        end
        visit(w)
    end)
    local input=E.input and {count=E.input.count,settled=E.input.settled,last=E.input.last}
    -- Capability flags only, never account fields: why a control is or is not offered.
    local caps
    pcall(function()
        local p=Library.paint('reader-top-panel')
        local c=p:read('capabilities',{limit=1}) or {}
        p:flush()
        local acc=type(c.account)=='table' and c.account or {}
        local cat=type(acc.catalog)=='table' and acc.catalog or {}
        local function login(k) return type(acc[k])=='table' and acc[k].available==true end
        caps={download=c.download==true,detail=c.detail==true,
            sync_current=type(c.progress)=='table' and c.progress.syncCurrent==true,
            signed_in=acc.signedIn==true,sync_login=login('sync'),opds_login=login('opds'),
            cached_detail=cat.cachedDetail==true,can_refresh=cat.canRefresh==true}
    end)
    local errors={unsupported=true,unavailable=true,unauthorized=true,forbidden=true,missing=true,invalid=true,offline=true}
    return encode({settings=SettingsView.active and SettingsView.active.screen,
        storage=StorageUI.active and StorageUI.active.mode,windows=#UI._window_stack,
        home=UI:getTopmostVisibleWidget()==HomeHost.active,reader=not not (u and u.document),
        reader_foreground=u and UI:getTopmostVisibleWidget()==u,
        sync_ready=ReadingSync and ReadingSync.ready,sync_safe=SyncRetirement and SyncRetirement.safe,
        download_chooser=title:find('Download',1,true)==1,
        reader_page=ok_pages and reader_page or nil,home_pages=ok_home and home_pages or nil,
        top=E.input and E.input.name(w),painted=painted,input=input,sync_why=E.sync_why,
        download_root=ok_root and place(root) or 'error',
        caps=caps,
        missing_download_login=title=="No OPDS login, so it can't download",
        acquisition=a and {available=a.available,login=a.login,local_file=a.local_file,
            state=job.state,error=job.error and (errors[job.error] and job.error or 'other')} or nil})
end
function E.list()
    local h=assert(HomeHost.active)
    local r=h.list_result or {}
    local keys={}
    for _,row in ipairs(r.items or {}) do keys[#keys+1]=row.key end
    return encode({pending=r.pending==true,total=r.total,keys=keys,next=r.next,
        offset=h.list_layout and h.list_layout.pages[1].placements[1].settings.offset})
end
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
