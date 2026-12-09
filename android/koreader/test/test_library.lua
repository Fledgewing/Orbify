-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Loaded by the existing logic harness. Runtime logic remains on the companion.
return function(test, eq, ok, here, Cache)
    local root = here .. "/../orbit.koplugin/"
    local function source(path)
        local f=assert(io.open(path,"rb")); local s=f:read("*a"); f:close(); return s
    end
    test("library: explicit refresh reuses the adapter command", function()
        local calls = 0
        local e = setmetatable({LibraryAdapter={fullRefresh=function() calls=calls+1; return true end},
            Budgets={span=function() return function() end end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        eq(e.Library.fullRefresh(), true); eq(calls, 1)
    end)
    test("library: reader use touches the companion's activity marker at most once a second", function()
        local dir=os.tmpname(); os.remove(dir); assert(os.execute("mkdir -p '"..dir.."/orbit-cache'"))
        local t,opened=100,0
        local open=io.open
        local e=setmetatable({now_s=function() return t end,
            io={open=function(path,mode) opened=opened+1; return open(path,mode) end},
            require=function(name)
                if name=="datastorage" then return {getSettingsDir=function() return dir end} end
                return require(name)
            end}, {__index=_G})
        setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        e.Library.userActive(); eq(opened,1)
        ok(open(dir.."/orbit-cache/reader-active","rb"), "marker written")
        t=100.5; e.Library.userActive(); eq(opened,1)
        t=101.2; e.Library.userActive(); eq(opened,2)
        t=50; e.Library.userActive(); eq(opened,3)
        os.execute("rm -rf '"..dir.."'")
    end)
    test("library: one catalog publication invalidates once across poll and event", function()
        local e=setmetatable({}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        e.LibraryAdapter.managed_owner="first"
        local changes,resets=0,0
        e.Library.changed=function() changes=changes+1 end
        e.LibraryAdapter.reset=function() resets=resets+1 end
        e.LibraryAdapter.changed({kind="library_source",owner="first",refresh_run="one"})
        e.LibraryAdapter.changed({kind="catalog",owner="first",refresh_run="one"})
        eq(changes,1);eq(resets,1)
        e.LibraryAdapter.changed({kind="catalog",owner="first",refresh_run="two"})
        e.LibraryAdapter.changed({kind="library_source",owner="first",refresh_run="two"})
        e.LibraryAdapter.changed({kind="library_source",owner="first",refresh_run="one"})
        eq(changes,2);eq(resets,2)
        e.LibraryAdapter.changed({kind="library_source",owner="first",refresh_run="two",refresh_outcome="unreachable",refresh_percent=85})
        e.LibraryAdapter.changed({kind="catalog",owner="first",refresh_run="two",refresh_outcome="unreachable",refresh_percent=85})
        eq(changes,3);eq(resets,3)
        e.LibraryAdapter.changed({kind="library_source",owner="first",refresh_run="two",refresh_outcome="finished",refresh_percent=100})
        e.LibraryAdapter.changed({kind="catalog",owner="first",refresh_run="two",refresh_outcome="finished",refresh_percent=100})
        eq(changes,4);eq(resets,4)
        e.LibraryAdapter.changed({kind="library_source",owner="first"})
        e.LibraryAdapter.changed({kind="library",owner="first"})
        eq(changes,6);eq(resets,5)
        e.LibraryAdapter.changed({kind="catalog",owner="other",refresh_run="three"})
        eq(changes,6)
        e.LibraryAdapter.managed_owner="second"
        e.LibraryAdapter.changed({kind="catalog",owner="second",refresh_run="one"})
        eq(changes,7);eq(resets,6)
    end)
    test("library: cover cache scope follows the current owner without transport", function()
        local owner="first"
        local e=setmetatable({LibraryAdapter={owner=function() return owner end}}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        eq(e.Library.coverScope(),"first")
        owner="second";eq(e.Library.coverScope(),"second")
        owner=nil;eq(e.Library.coverScope(),"")
    end)
    test("library: thumbnail identity validates one bounded file and tracks replacements", function()
        local attr,reads=nil,0
        local e=setmetatable({require=function(name)
            eq(name,"lfs")
            return {attributes=function() reads=reads+1;return attr end}
        end}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        eq(e.Library.cardCoverStamp(nil),nil);eq(reads,0)
        eq(e.Library.cardCoverStamp("cover.jpg"),nil);eq(reads,1)
        attr={mode="directory",size=100};eq(e.Library.cardCoverStamp("cover.jpg"),nil)
        attr={mode="file",size=e.Budgets.CARD_COVER_BYTES+1};eq(e.Library.cardCoverStamp("cover.jpg"),nil)
        attr={mode="file",size=e.Budgets.CARD_COVER_BYTES,modification=1}
        local first=e.Library.cardCoverStamp("cover.jpg");ok(first)
        eq(e.Library.cardCoverStamp("cover.jpg"),first)
        attr.modification=2;ok(e.Library.cardCoverStamp("cover.jpg")~=first)
        attr.modification=1;attr.size=100;ok(e.Library.cardCoverStamp("cover.jpg")~=first)
        eq(reads,7)
    end)
    test("library: cover acquisition is explicit and paints read one local snapshot", function()
        local commands, reads, batches = 0, 0, 0
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,log=function() end,
            LibraryAdapter={owner=function() return "fixture" end,reset=function() end,command=function(op,args,done)
                commands=commands+1; eq(op,"covers.acquire"); eq(args.key,"opaque")
                done({local_path="/fixture/cover.jpg"}); return true
            end,read=function(request)
                local args=Cache.decode(request); eq(args.op,"cover"); eq(args.limit,1)
                reads=reads+1; return {local_path="/fixture/cover.jpg",freshness={saved=true}},96
            end,request=function(batch) batches=batches+1; eq(#batch,1); return true end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local p=e.Library.paint("details")
        eq(p:cover("opaque").local_path,"/fixture/cover.jpg")
        eq(commands,0); eq(reads,1)
        local usage=p:flush(); eq(usage.network,0); eq(usage.spawns,0); eq(usage.roundTrips,1); eq(batches,1)
        local result
        eq(e.Library.acquireCover("opaque",function(r) result=r end),true)
        eq(commands,1); eq(result.local_path,"/fixture/cover.jpg")
    end)
    test("groups: next window warms in one batch and paints cached counts immediately", function()
        local reads,batches,saved=0,0,{}
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,log=function() end,
            LibraryAdapter={read=function(request)
                reads=reads+1
                local q=Cache.decode(request);eq(q.projection,3)
                return saved[request] or {items={{books={{key="one",cover_path="saved.jpg"}}}},total=59,next=5,row_count=2},128
            end,request=function(batch)
                batches=batches+1;eq(#batch,2)
                local current,nextPage=Cache.decode(batch[1]),Cache.decode(batch[2])
                eq(current.offset,0);eq(nextPage.offset,5);eq(nextPage.bytes,current.bytes);eq(nextPage.limit,24)
                saved[batch[2]]={items={{books={{key="two",cover_path="saved-too.jpg"}}}},total=59,row_count=2}
                return true
            end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        for _,group in ipairs({"author","series"}) do
            local paint=e.Library.paint("library")
            local first=paint:groups("all",{group=group},0,24,nil,9,5)
            eq(first.total,59)
            local metrics=paint:flush();eq(metrics.roundTrips,1);eq(metrics.rows,2)
            local nextPaint=e.Library.paint("library")
            local second=nextPaint:groups("all",{group=group},5,24,nil,9,5)
            eq(second.pending,nil);eq(second.total,59);eq(second.items[1].books[1].cover_path,"saved-too.jpg")
            nextPaint:flush(true)
        end
        eq(reads,4);eq(batches,2)
    end)
    test("covers: cached references have zero round-trips and retain the one-row budget", function()
        local reads,exists,commands=0,true,0
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,log=function() end,
            Store={readFile=function(_,limit) eq(limit,1); return exists and "x" or nil end},
            LibraryAdapter={owner=function() return "fixture" end,reset=function() end,
                read=function(request) local q=Cache.decode(request); eq(q.op,"cover.reference"); eq(q.limit,1); reads=reads+1
                    return {local_path="/fixture/local.jpg"},100 end,
                request=function() error("paint must not dispatch") end,
                command=function(op,args,done) commands=commands+1; eq(op,"covers.acquire"); eq(args.reference,"/fixture/ref.jpg"); eq(args.refresh,true); eq(args.owner,"fixture"); done({error="offline"}); return true end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)(); setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        eq(e.Library.cachedCover("/fixture/ref.jpg"),"/fixture/local.jpg"); eq(commands,0); eq(reads,1)
        exists=false; eq(e.Library.cachedCover("/fixture/ref.jpg"),nil)
        local result; e.Library.acquireCoverReference("/fixture/ref.jpg",true,function(r) result=r end)
        eq(commands,1); eq(result.error,"offline")
        eq(e.Budgets.screens["cover-cache"].rows,1); eq(e.Budgets.screens["cover-cache"].roundTrips,0)
    end)
    test("covers: ownership races retry with a strict bound and stop after departure", function()
        local queue,calls,landed,completed={},0,0,0
        local valid=true
        local e=setmetatable({Cache=Cache,Library={acquireCoverReference=function(_,_,done) calls=calls+1; done({error="retryable"}); return true end},
            UIManager={scheduleIn=function(_,_,fn) queue[#queue+1]=fn end}}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/covers.lua")),e)()
        e.CoverQueue.acquire({{reference="local"}},false,function() return valid end,function() landed=landed+1 end,function() completed=completed+1 end)
        for _=1,2 do table.remove(queue,1)() end
        eq(calls,3); eq(#queue,0); eq(landed,1); eq(completed,1)
        e.CoverQueue.acquire({{reference="local"}},false,function() return valid end,function() error("departed") end,function() completed=completed+1 end)
        valid=false; table.remove(queue,1)()
        eq(calls,4); eq(completed,2)
    end)
    test("covers: parent work windows are bounded and preserve remaining jobs", function()
        local q={head=1,tail=6,1,2,3,4,5,6,seen={kept=true}}
        local rows=Cache.takeWindow(q,4); eq(#rows,4); eq(rows[4],4); eq(q.head,5); eq(q.tail,6)
        eq(q.seen.kept,true)
        rows=Cache.takeWindow(q,4); eq(#rows,2); eq(rows[1],5); eq(q.head,1); eq(q.tail,0); eq(next(q.seen),nil)
        eq(pcall(Cache.takeWindow,q,25),false)
    end)
    test("card covers: one deferred drain delivers at most four of twelve visible jobs", function()
        local queue,delivered,commands={},0,0
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,log=function() end,reading=function() return false end,
            UIManager={nextTick=function(_,fn) queue[#queue+1]=fn end,
                unschedule=function(_,fn) for i=#queue,1,-1 do if queue[i]==fn then table.remove(queue,i) end end end},
            LibraryAdapter={owner=function() return "fixture" end,sent={},order={}},
            require=function(name) eq(name,"lfs"); return {attributes=function() return {mode="file",size=100} end} end}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        e.Library.acquireCover=function() commands=commands+1 end
        local cancel
        for i=1,12 do
            local stop=e.Library.prepareCardCover({cover_path="saved-"..i},function() delivered=delivered+1 end)
            if i==12 then cancel=stop end
        end
        eq(delivered,0);eq(commands,0);eq(#queue,1,"one host-owned post-paint task")
        table.remove(queue,1)();eq(delivered,4);eq(#queue,1)
        table.remove(queue,1)();eq(delivered,8);eq(#queue,1)
        cancel();table.remove(queue,1)();eq(delivered,11);eq(#queue,0)
        eq(commands,0,"saved covers never dispatch acquisition")
        eq(e.Library.cardCoverJobs.tail,0)
        local callbacks={}
        e.Library.acquireCover=function(_,done) callbacks[#callbacks+1]=done end
        for i=1,12 do e.Library.prepareCardCover({key="remote-"..i},function() delivered=delivered+1 end) end
        for batch=1,3 do table.remove(queue,1)();eq(#callbacks,batch*4) end
        eq(delivered,11)
        for _,done in ipairs(callbacks) do done({local_path="acquired.jpg"}) end
        eq(delivered,11,"burst of asynchronous answers must also defer bitmap delivery")
        eq(#queue,1)
        for batch=1,3 do table.remove(queue,1)();eq(delivered,11+batch*4) end
        eq(#queue,0)
        e.Library.deferCardCover(function() error("failed cover") end)
        e.Library.deferCardCover(function() delivered=delivered+1 end)
        table.remove(queue,1)();eq(delivered,24,"one failed bitmap must not poison the shared drain")
        eq(#queue,0)
        local stop=e.Library.prepareCardCover({cover_path="retired.jpg"},function() error("retired delivery") end)
        eq(#queue,1);stop();eq(#queue,0,"retiring the last job removes its drain")
        eq(e.Library.cardCoverJobs.active,0)
    end)
    test("card covers: local embedded misses use deferred acquisition and honor cancellation",function()
        local queue,calls,delivered={},0,0
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,log=function() end,reading=function() return false end,
            UIManager={nextTick=function(_,fn) queue[#queue+1]=fn end,unschedule=function() end},
            LibraryAdapter={owner=function() return "device-local" end,sent={},order={}},
            require=function() return {attributes=function() return {mode="file",size=100} end} end},{__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local complete
        e.Library.acquireCover=function(key,done) eq(key,"device:book:fixture");calls=calls+1;complete=done end
        local cancel=e.Library.prepareCardCover({key="device:book:fixture",local_path="fixture.epub"},function() delivered=delivered+1 end)
        eq(calls,0);table.remove(queue,1)();eq(calls,1)
        complete({local_path="thumbnail.jpg"});eq(delivered,0)
        cancel();table.remove(queue,1)();eq(delivered,0)
    end)
    test("interface status: file and binder JSON are bounded before decoding",function()
        local body,decoded,closed="{}",0,0
        local e=setmetatable({Budgets={MAX_SNAPSHOT=16384},PATCH_VERSION="fixture",
            Jni={call=function() return {ok="1",status=body} end},
            io={open=function() return {read=function(_,limit) eq(limit,16385);return body:sub(1,limit) end,close=function() closed=closed+1 end} end},
            require=function(name) eq(name,"json");return {decode=function(raw) decoded=decoded+#raw;return {} end} end},{__index=_G})
        setfenv(assert(loadfile(root.."ko/companion.lua")),e)()
        e.Companion.statusFile=function() return "fixture-status" end
        e.Companion.state=function() return "ok" end
        e.Companion.bookOpen=function() return false end
        ok(e.Companion.readFile());ok(e.Companion.status());eq(decoded,4)
        body=string.rep(" ",16384);ok(e.Companion.readFile());ok(e.Companion.status());eq(decoded,32772)
        decoded=0;body=string.rep(" ",1000000)
        eq(e.Companion.readFile(),nil);eq(e.Companion.status(),nil);eq(decoded,0);eq(closed,3)
    end)
    test("reader display: unknown values, clamp, and ready stats", function()
        local e=setmetatable({}, {__index=_G})
        setfenv(assert(loadfile(root .. "logic/reader_panel.lua")),e)()
        local model=e.ReaderPanelPlan.model
        eq(model({items={}},{}).progress,nil)
        eq(model({items={{progress=-5}}},{}).progress,0)
        eq(model({items={{progress=150}}},{}).progress,1)
        eq(model({items={{progress=math.huge}}},{}).progress,nil)
        eq(model({items={{progress=0}}},{}).progress_text,"0% read")
        eq(model({items={{stats={reading_seconds=0,pages_read=0}}}},{}).time,"0 min reading time")
    end)
    test("library: all screens and starter widgets declare strict budgets", function()
        local e = setmetatable({}, {__index=_G}); setfenv(assert(loadfile(root .. "logic/budgets.lua")), e)()
        for _, name in ipairs({"home","library","search","details","series","settings","battery","filter","editor","reader-top-panel","account","storage","collections"}) do
            local b=e.Budgets.get("screens",name); eq(b.spawns,0); eq(b.network,0); eq(b.roundTrips,name == "editor" and 0 or 1); ok(b.snapshotBytes<=16384)
        end
        for _, name in ipairs({"continue-reading","booklist","library","battery"}) do ok(e.Budgets.get("widgets",name)) end
        eq(pcall(e.Budgets.get,"widgets","undeclared"), false)
    end)
    test("library: bounded ready rows, one batch for a Home paint, no network/fork", function()
        local sends, reads, logs = 0, 0, 0
        local e = setmetatable({Cache=Cache, now_s=function() return 1 end, log=function() logs=logs+1 end,
            LibraryAdapter={ read=function() reads=reads+1; return {items={{key="opaque"}},freshness={saved=true}},128 end,
                request=function(batch) sends=sends+1; eq(#batch,5); return true end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        local paint=e.Library.paint("home")
        local shelf=paint:widget("booklist")
        eq(shelf:window("reading",{},0,4).items[1].key,"opaque")
        paint:widget("continue-reading"):book("opaque")
        paint:widget("library"):counts()
        paint:widget("year-in-reading"):readingStats()
        paint:widget("battery"):battery()
        eq(sends,0); eq(reads,5)
        local m=paint:flush(); eq(sends,1); eq(m.roundTrips,1); eq(m.spawns,0); eq(m.network,0)
        eq(m.bytes,640); eq(m.rows,5); eq(logs,6)
        eq(pcall(paint.flush,paint),false)
        eq(pcall(shelf.window,shelf,"all"),false)
    end)
    test("library: missing windows, caller row limits, byte failures and deduplication", function()
        local batch
        local e=setmetatable({Cache=Cache,now_s=function() return 0 end,log=function() end,
            LibraryAdapter={read=function() end,request=function(b) batch=b; return true end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "logic/budgets.lua")),e)(); setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        local p=e.Library.paint("library")
        eq(p:window("all",{},0,999).pending,true); p:window("all",{},0,999); p:flush()
        eq(#batch,1); eq(Cache.decode(batch[1]).limit,24)
        e.LibraryAdapter.read=function() return {items={{},{}}},128 end
        eq(pcall(function() e.Library.paint("library"):window("all",{},0,1) end),false)
        e.LibraryAdapter.read=function() return {items={}},16385 end
        eq(pcall(function() e.Library.paint("library"):window("all",{},0,1) end),false)
        e.LibraryAdapter.read=function() return {items={}},9000 end
        local page=e.Library.paint("home")
        page:widget("booklist"):window("reading")
        eq(pcall(function() page:widget("booklist"):counts() end),false,"combined widget snapshot is bounded")
    end)
    test("library: remaining widget bytes are enforced before the next decode", function()
        local reads=0
        local e=setmetatable({Cache=Cache,now_s=function() return 0 end,log=function() end,
            LibraryAdapter={read=function(request,op,maxBytes)
                reads=reads+1
                local q=Cache.decode(request)
                if reads==2 then eq(q.bytes,6384); eq(maxBytes,6384) end
                return {row_count=1},reads==1 and 10000 or 100
            end,request=function() return true end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local p=e.Library.paint("home")
        local widget=p:widget("library")
        widget:summary(); widget:read("storage.summary",{limit=1})
        eq(widget.usage.bytes,10100); eq(widget.usage.rows,2)
        eq(pcall(widget.summary,widget),false)
        eq(reads,2,"exhausted widget must fail before IO or decode")
        p:flush()
    end)
    test("library: failed decodes still consume the caller's byte allowance",function()
        local reads=0
        local e=setmetatable({Cache=Cache,now_s=function() return 0 end,log=function() end,
            LibraryAdapter={read=function(request)
                reads=reads+1
                local q=Cache.decode(request)
                if reads==2 then eq(q.bytes,6384) end
                return reads==2 and 42 or nil,reads==1 and 10000 or 6384
            end,request=function() return true end}},{__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local p=e.Library.paint("home");local widget=p:widget("library")
        eq(widget:summary().pending,true)
        eq(widget.usage.bytes,10000,"invalid decoded input is still UI work")
        eq(widget:read("storage.summary",{limit=1}).pending,true)
        eq(widget.usage.bytes,16384)
        eq(pcall(widget.summary,widget),false);eq(reads,2)
        local m=p:flush();eq(m.bytes,16384);eq(m.rows,0)
        e.LibraryAdapter.read=function() return {row_count="invalid"},500 end
        local malformed=e.Library.paint("home")
        local invalid=malformed:widget("library")
        eq(pcall(invalid.summary,invalid),false)
        eq(invalid.usage.bytes,500,"malformed metadata cannot erase decode work either")
        eq(malformed:flush().bytes,500)
    end)
    test("library: facet request inherits the picker budget in one batch", function()
        local request, sends
        local e=setmetatable({Cache=Cache,now_s=function() return 0 end,log=function() end,
            LibraryAdapter={read=function(r) request=Cache.decode(r); return {items={{label="A",count=2}},total=3},128 end,
                request=function(batch) sends=#batch; return true end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "logic/budgets.lua")),e)(); setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        local p=e.Library.paint("filter-picker")
        local r=p:facets("search",{q="stars",len={max=249}},"author",8,8)
        eq(r.total,3); eq(request.op,"facets"); eq(request.field,"author"); eq(request.offset,8)
        eq(request.query.q,"stars"); eq(request.query.len.max,249); eq(request.limit,8); eq(request.bytes,16384)
        local metrics=p:flush(); eq(sends,1); eq(metrics.roundTrips,1); eq(metrics.rows,1); eq(metrics.spawns,0); eq(metrics.network,0)
    end)
    test("library: registry row budgets aggregate per instance and across Home", function()
        local e=setmetatable({Cache=Cache,now_s=function() return 0 end,log=function() end,
            LibraryAdapter={read=function()
                local items={}; for i=1,12 do items[i]={key=tostring(i)} end
                return {items=items},128
            end,request=function() return true end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "logic/budgets.lua")),e)(); setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        local p=e.Library.paint("home")
        p:widget("booklist","first"):window("all",{},0,12)
        p:widget("booklist","second"):window("all",{},12,12)
        eq(p.metrics.rows,24,"instances have independent allowances")
        eq(pcall(function() p:widget("booklist","first"):window("all",{},24,12) end),false,"one instance cannot multiply its allowance")
        local q=e.Library.paint("home")
        for i=1,10 do q:widget("booklist",i):window("all",{},i*12,12) end
        eq(pcall(function() q:widget("booklist",11):window("all",{},132,12) end),false,"Home aggregate row cap")
        e.LibraryAdapter.read=function() return {total=2},128 end
        local r=e.Library.paint("home"):widget("library")
        r:counts(); eq(r.usage.rows,1,"summary is a materialized row")
    end)
    test("library: battery widget uses one bounded local row and inherited timing", function()
        local logs=0
        local e=setmetatable({Cache=Cache,now_s=function() return 0 end,log=function() logs=logs+1 end,
            LibraryAdapter={read=function(request)
                local args=Cache.decode(request); eq(args.op,"battery"); eq(args.limit,1)
                return {level=78,hours_usual_use=54},1024
            end,request=function(batch) eq(#batch,1); return true end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "logic/budgets.lua")),e)(); setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        local p=e.Library.paint("home"); eq(p:widget("battery"):battery().level,78)
        local m=p:flush(); eq(m.rows,1); eq(m.roundTrips,1); eq(m.spawns,0); eq(m.network,0); eq(logs,2)
        e.LibraryAdapter.read=function() return {level=78},16385 end
        eq(pcall(function() e.Library.paint("battery"):battery() end),false)
    end)
    test("library: settings mode lines inherit the caller's three-row budget", function()
        local e=setmetatable({Cache=Cache,now_s=function() return 0 end,log=function() end,
            LibraryAdapter={read=function(request)
                local args=Cache.decode(request); eq(args.op,"mode-estimates"); eq(args.limit,3)
                return {items={{id="saver"},{id="balanced"},{id="current"}}},512
            end,request=function(batch) eq(#batch,1); return true end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "logic/budgets.lua")),e)(); setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        local p=e.Library.paint("settings"); eq(#p:modeEstimates().items,3)
        local m=p:flush(); eq(m.rows,3); eq(m.roundTrips,1); eq(m.spawns,0); eq(m.network,0)
    end)
    test("library: reopening and source events refresh the worker, publications do not loop", function()
        local e=setmetatable({Cache=Cache, now_s=function() return 10 end, log=function() end,
            UIManager={scheduleIn=function() end},Library={changed=function() end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        local a=e.LibraryAdapter
        a.owner=function() return "fixture" end
        a.sent={stale=1}; a.watch(true); eq(next(a.sent),nil)
        a.sent={materialized=10}; a.changed({kind="library",owner="fixture"}); eq(a.sent.materialized,10)
        a.changed({kind="checked",owner="other"}); eq(a.sent.materialized,10)
        a.changed({kind="checked",owner="fixture"}); eq(next(a.sent),nil)
        a.watch(false); eq(a.watching,false)
    end)
    test("library: bounded stream snapshots paint from memory without storage or polling", function()
        local timers,changed,decoded=0,0,0
        local jobs={}
        local e=setmetatable({Cache={encode=Cache.encode,decode=function(body) decoded=decoded+1;return Cache.decode(body) end},
            Library={},reading=function() return false end,
            UIManager={nextTick=function(_,fn) jobs[#jobs+1]=fn end,scheduleIn=function() timers=timers+1 end},
            serverPlugin=function() error("render accessed a server plugin") end,
            Store={library=function() error("paint opened shared storage") end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local a=e.LibraryAdapter
        e.Library.changed=function() changed=changed+1 end
        a.managed_owner="opaque-owner"
        local body=Cache.encode({items={{title="fixture"}}})
        eq(a.read("bounded"),nil)
        eq(e.Library.receiveSnapshot("other-owner","bounded",body),false)
        eq(e.Library.receiveSnapshot("opaque-owner","bounded",body),true)
        eq(decoded,0)
        eq(a.read("bounded",nil,#body-1),nil);eq(decoded,0)
        local r,bytes=a.read("bounded");eq(r.items[1].title,"fixture");eq(bytes,#body);eq(decoded,1)
        for _=1,1000 do eq(a.read("bounded"),r) end
        eq(decoded,1);eq(timers,0);eq(#jobs,1);jobs[1]();eq(changed,1)
        eq(e.Library.receiveSnapshot("opaque-owner","bounded",body),false);eq(#jobs,1)
        eq(e.Library.receiveSnapshot("opaque-owner","too-big",string.rep("x",16385)),false)
        a.managed_owner=nil;eq(a.owner(),"device-local");eq(a.read("bounded"),nil)
        eq(e.Library.receiveSnapshot("device-local","bounded",body),true);ok(a.read("bounded"))
        for i=1,100 do a.receive("device-local","window"..i,body) end
        eq(#a.snapshot_order,64);eq(a.read("bounded"),nil)
    end)
    test("library: dynamic freshness follows declared widgets without catalog polling",function()
        local now,sends=0,{}
        local e=setmetatable({Cache=Cache,Library={},now_s=function() return now end,
            UIManager={nextTick=function() end,scheduleIn=function() error("freshness must not create a timer") end},Channel={up=true},
            Companion={workerProblem=function() end,ACTION={PATCH="patch"},send=function(_,args)
                sends[#sends+1]=Cache.decode(args.library_batch);return true end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."logic/widget_registry.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local a=e.LibraryAdapter;local declared={}
        for _,widget in pairs(e.WidgetRegistry) do
            if widget.refreshSeconds then
                local source=widget.dataNeeds[1].source
                declared[source]=math.min(declared[source] or widget.refreshSeconds,widget.refreshSeconds)
            end
        end
        for op,ttl in pairs(declared) do eq(a.dynamic_ttls[op],ttl,op.." keeps its declared host refresh") end
        for op,ttl in pairs(a.dynamic_ttls) do eq(declared[op],ttl,op.." has a declared dynamic host") end
        local clock=Cache.encode({op="device.clock",limit=1,bytes=16384})
        local controls=Cache.encode({op="local.controls",limit=1,bytes=16384})
        local caps=Cache.encode({op="capabilities",limit=1,bytes=16384})
        local search=Cache.encode({op="window",source="search",query={text="fixture"},limit=24,bytes=16384})
        local batch={clock,controls,caps,search}
        a.request(batch);eq(#sends,1)
        for _,request in ipairs(batch) do a.receive(a.owner(),request,"{}");a.read(request) end
        for i=1,9 do now=i*.5;a.request(batch) end
        eq(#sends,1,"idle search and unexpired scalars do no work")
        now=5;a.request(batch);eq(#sends,2);eq(#sends[2],1);eq(sends[2][1],controls)
        now=60;a.request(batch);eq(#sends,3);eq(#sends[3],2)
        a.receive(a.owner(),clock,Cache.encode({time="00:01"}))
        eq(a.read(clock).time,"00:01","clock adopts the next host-requested publication")
        now=86400;a.request({caps,search});eq(#sends,3,"catalog requests never age into polling")
        -- Nothing calls the transport just because time passes; only an existing
        -- visible host tick invokes request for the changing widget.
        eq(#sends,3)
        a.request({clock});eq(#sends,4);eq(sends[4][1],clock)
    end)
    test("library: proof invalidation requests a cold view dropped before channel admission",function()
        local sent=0
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,reading=function() return false end,
            UIManager={nextTick=function() end},Channel={up=true},
            Companion={workerProblem=function() end,ACTION={PATCH="patch"},send=function() sent=sent+1;return true end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local a=e.LibraryAdapter;local request=Cache.encode({op="window",limit=1,bytes=16384})
        a.request({request});eq(sent,1)
        -- The companion saved its result before clients += socket, so no body
        -- reached this process. Proof must permit a request for that saved view.
        e.Library.listener=function(event) eq(event.kind,"library_source");a.request({request}) end
        e.Library.transportOpened();eq(sent,2);eq(a.read(request),nil)
        a.request({request});eq(sent,2,"ordinary idle paints remain coalesced")
    end)
    test("library: streamed eviction permits exactly one fresh request on revisit",function()
        local sends=0
        local e=setmetatable({Cache=Cache,Library={},now_s=function() return 1 end,
            UIManager={nextTick=function() end},Channel={up=true},
            Companion={workerProblem=function() end,ACTION={PATCH="patch"},send=function() sends=sends+1;return true end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local a=e.LibraryAdapter;local owner=a.owner();local request="bounded"
        a.request({request});eq(sends,1)
        a.receive(owner,request,"{}");a.ready[owner..request]=true
        for i=1,64 do a.receive(owner,"window"..i,"{}") end
        eq(a.sent[owner..request],nil);eq(a.ready[owner..request],nil);eq(a.read(request),nil)
        eq(#a.order,0)
        a.request({request});a.request({request});eq(sends,2);eq(#a.order,1)
    end)
    test("library: streamed progress updates only its live progress observer",function()
        local jobs,paints,progress={},0,0
        local e=setmetatable({Cache=Cache,reading=function() return false end,
            UIManager={nextTick=function(_,fn) jobs[#jobs+1]=fn end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        e.Library.listener=function() paints=paints+1 end
        e.Library.catalogUpdate=function() progress=progress+1 end
        e.Library.receiveSnapshot("device-local",Cache.encode({op="catalog.state",limit=1,bytes=16384}),Cache.encode({pct=42}))
        eq(#jobs,1);jobs[1]();eq(progress,1);eq(paints,0)
        e.Library.receiveSnapshot("device-local","book-window",Cache.encode({items={}}))
        jobs[2]();eq(paints,1)
    end)
    test("storage: local IO and directory providers work without a backend", function()
        eq(Cache.normalize,nil); eq(Cache.listWindow,nil); eq(Cache.key,nil)
        local mkdirs=0
        local e=setmetatable({Db={pid=function() return 1 end},require=function(name)
            if name=="libs/libkoreader-lfs" then return {mkdir=function() mkdirs=mkdirs+1 end} end
            if name=="datastorage" then return {getSettingsDir=function() return "/fixture/settings" end} end
            error(name)
        end}, {__index=_G})
        setfenv(assert(loadfile(root .. "ko/store.lua")),e)()
        eq(e.OC,nil); eq(e.Store.directoryReady(),false); eq(e.Store.inChild(),false)
        eq(e.Store.dir(),"/fixture/settings/orbit-cache"); eq(e.Store.dir(),"/fixture/settings/orbit-cache")
        eq(mkdirs,2); eq(e.Store.directoryReady(),true)
        e.Store.directory=function() return "/alternate" end
        eq(e.Store.path(),"/alternate/orbit.db")
        local path=os.tmpname()
        local success,err=pcall(function()
            eq(e.Store.writeFile(path,"a\0b"),true)
            eq(e.Store.readFile(path,2),"a\0")
            eq(e.Store.readFile(path),"a\0b")
        end)
        os.remove(path)
        ok(success,err)
    end)
    test("library: server boundary has no baselines or suppressions", function()
        local result = os.execute('python3 "' .. here .. '/../../../tools/test/test-server-boundary.py"')
        eq(result, 0, "server boundary guard")
    end)
    test("library: account launch sends no server login from the plugin", function()
        local calls=0
        local e=setmetatable({Companion={AUTHORITY="trusted",PACKAGE="companion",workerProblem=function() end},
            serverPlugin=function() return {settings={server_url="https://library.invalid"}} end,
            Jni={call=function(_,method,args)
                eq(method,"companion.call.ACCOUNT_OPEN"); eq(next(args),nil)
                calls=calls+1; return {ok="1"}
            end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        eq(e.LibraryAdapter.openAccount(),true); eq(calls,1)
    end)
    test("library: account timeout retires the poll even during identity reconciliation",function()
        local timers,result={},nil
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,Budgets={MAX_SNAPSHOT=16384,MAX_REQUEST=8192},
            Companion={AUTHORITY="trusted",PACKAGE="companion",workerProblem=function() end},
            UIManager={scheduleIn=function(_,delay,fn) timers[delay]=fn end,unschedule=function() end},
            Jni={call=function(_,method)
                if method=="companion.call.SERVER_COMMAND" then return {ok="1",id="fixture"} end
                if method=="companion.call.SERVER_RESULT" then return {body=Cache.encode({ok=true})} end
                return {ok="1",pending="1"}
            end}}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        e.LibraryAdapter.command("account.signIn",{},function(r) result=r end,{kind="account"})
        local timeout=timers[45];ok(timeout)
        timers[.2]();eq(result,nil)
        timeout();eq(result.error,"timeout")
        if timers[1] then timers[1]() end
        eq(result.error,"timeout","late identity reconciliation cannot finish a timed-out form")
    end)
    test("library: server lifecycle imports only an opaque owner, never credentials", function()
        local result={ok="1",owner="opaque-login",body=Cache.encode({signedIn=true})}
        local e=setmetatable({Cache=Cache,Budgets={MAX_SNAPSHOT=16384},Companion={AUTHORITY="trusted",PACKAGE="companion",workerProblem=function() end},
            Jni={call=function(_,method,args) eq(method,"companion.call.SERVER_STATE"); eq(args.reload,"1"); return result end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        eq(e.LibraryAdapter.accountReturned(),true); eq(e.LibraryAdapter.owner(),"opaque-login")
        eq(e.LibraryAdapter.accountReturned(),false)
        result.owner=nil
        eq(e.LibraryAdapter.accountReturned(),true); eq(e.LibraryAdapter.managed_owner,nil)
        local code=source(root .. "ko/library.lua")
        eq(code:find('result.userkey',1,true),nil)
        eq(code:find('result.secret',1,true),nil)
    end)

    test("account snapshot: signed-out UI reads one bounded lifecycle row without a catalog owner", function()
        local state={signedIn=false,sync={set=true,available=true,origin="user"},opds={set=false}}
        local body=Cache.encode(state)
        local e=setmetatable({Cache=Cache,ServerCache={encode=Cache.encode,decode=Cache.decode},Budgets={MAX_SNAPSHOT=16384},Companion={workerProblem=function() end,AUTHORITY="fixture",PACKAGE="fixture"},
            Jni={call=function() return {ok="1",body=body} end},serverPlugin=function() return nil end,
            Store={library=function(owner) eq(owner,"device-local"); return nil end}}, {__index=_G})
        setfenv(assert(loadfile(root .. "ko/library.lua")),e)()
        e.LibraryAdapter.accountReturned()
        local a,n=e.LibraryAdapter.read("opaque","account.state")
        eq(a.signedIn,false); eq(a.sync.origin,"user"); eq(n,#body)
        local caps,bytes=e.LibraryAdapter.read("opaque","capabilities")
        eq(caps.account.sync.available,true); ok(bytes<=16384)
    end)
    test("catalog: progress reads one local row with zero companion round-trips",function()
        local reads,trips=0,0
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,log=function() end,
            LibraryAdapter={read=function(request)
                local q=Cache.decode(request);eq(q.op,"catalog.state");eq(q.limit,1)
                reads=reads+1;return {row_count=1,pct=42,running=true},96
            end,request=function() trips=trips+1;error("progress is already materialized") end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        eq(e.Library.catalogSnapshot().pct,42);eq(reads,1);eq(trips,0)
        eq(e.Budgets.screens["catalog-refresh"].roundTrips,0)
    end)
    test("catalog: resumed native progress names saved work once then shows live status",function()
        local e=setmetatable({_ = function(s) return s end, UIUtil={now=function() return 100 end},
            UIManager={unschedule=function() end}}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/badge.lua")),e)()
        local lines={}
        e.Badge.draw=function() lines[#lines+1]=e.Badge.text_now or e.Badge.long(e.Badge.status,e.Badge.pct) end
        e.Badge.start(true,{pct=85,resumed=true})
        eq(lines[1],"Full refresh · Resuming · 85%")
        e.Badge.update({pct=85,notice_label="Full refresh · 85%"})
        e.Badge.expand()
        eq(lines[2],"Full refresh · 85%")
        eq(lines[3],"Full refresh · 85%")
        e.Badge.start(true,{pct=0})
        eq(lines[4],"Full refresh · 0%")
    end)
    test("catalog: full refresh dispatches only an action and owner and keeps a running run",function()
        local commands,expanded,started,finished,released=0,0,0,0,0
        local nextPoll,owner,status
        owner="opaque";status={row_count=1,running=true,pct=0,beat=1}
        local e=setmetatable({S={keep_copies_current=false},Cache=Cache,now_s=function() return 1 end,log=function() end,reading=function() return false end,
            Store={now=function() return 1 end},Wifi={acquire=function() end,release=function() released=released+1 end},
            UIManager={unschedule=function() end,scheduleIn=function(_,delay,fn) eq(delay,90);nextPoll=fn end},
            Badge={start=function() started=started+1 end,expand=function() expanded=expanded+1 end,update=function() end,finish=function() finished=finished+1 end},
            Companion={workerProblem=function() end},
            LibraryAdapter={owner=function() return owner end,fullRefresh=function() return true end,reset=function() end,
                changed=function(ev) eq(ev.kind,"catalog");eq(ev.owner,"opaque") end,
                request=function() error("progress must stay local") end,read=function() return status,96 end,
                command=function(op,args,done)
                    eq(op,"catalog.control");eq(args.owner,"opaque");eq(args.action,"full");eq(args.manual,true)
                    local n=0;for _ in pairs(args) do n=n+1 end;eq(n,3)
                    commands=commands+1;done(status);return true
                end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        eq(e.Library.refreshCatalog("full",true),true);eq(commands,1);eq(started,1)
        e.Badge.running=true
        e.Library.refreshCatalog("full",true);eq(commands,1);eq(expanded,1)
        status={row_count=1,running=false,pct=100,beat=1}
        e.Library.changed({kind="library"});eq(released,1);eq(finished,1);eq(e.Library.catalog_active,nil)
    end)
    test("catalog: a departed account cannot apply a queued refresh result",function()
        local callback,owner,released,starts
        owner="first";released=0;starts=0
        local e=setmetatable({Cache=Cache,now_s=function() return 1 end,log=function() end,
            Wifi={acquire=function() end,release=function() released=released+1 end},
            Badge={start=function() starts=starts+1 end},Companion={workerProblem=function() end},
            LibraryAdapter={owner=function() return owner end,command=function(_,_,done) callback=done;return true end}}, {__index=_G})
        setfenv(assert(loadfile(root.."logic/budgets.lua")),e)()
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        e.Library.refreshCatalog("full",true);owner="second";callback({running=true})
        eq(released,1);eq(starts,0);eq(e.Library.catalog_active,nil)
    end)
    test("channel: mandatory library transport connects with cold optional capabilities",function()
        local state,keys,sockets,waits="ok",0,0,0
        local input={waitForEvent=function() waits=waits+1;return false end}
        local sock={settimeout=function() end,connect=function() return true end,getfd=function() return 42 end,
            send=function() end,close=function() end,receive=function() return nil,"timeout","" end}
        local logs={}
        local e=setmetatable({Channel={},has_android=true,PATCH_VERSION="fixture",ffi={cdef=function() end},
            android={app={looper={}},lib={ALooper_addFd=function() return 1 end,ALooper_removeFd=function() end}},
            Companion={state=function() return state end,has=function() error("mandatory transport queried optional caps") end,
                AUTHORITY="fixture",CLICKS="fixture"},
            Jni={call=function() keys=keys+1;return {ok="1",key="fixture",proof="fixture"} end},
            log=function(line) logs[#logs+1]=line end,
            require=function(name)
                if name=="ffi/input_android" then return input end
                if name=="socket" then return {tcp=function() sockets=sockets+1;return sock end} end
                error(name)
            end}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/clicks_channel.lua")),e)()
        eq(e.Channel.connect("cold-library"),true);eq(keys,1);eq(sockets,1)
        eq(e.Channel.proven,false);eq(e.Channel.proof,"fixture")
        eq(e.Channel.connect("already-open"),true);eq(keys,1)
        e.Channel.close("test")
        for _,untrusted in ipairs({"missing","frozen","untrusted"}) do
            state=untrusted;eq(e.Channel.connect("unavailable"),false)
        end
        eq(keys,1);eq(sockets,1,"untrusted packages cannot receive channel credentials")
        state="ok";e.android.app=nil
        eq(e.Channel.connect("no-looper"),false);local count=#logs
        eq(e.Channel.connect("no-looper"),false);eq(#logs,count,"failure diagnostics do not poll or repeat")
        eq(keys,1)
    end)
    test("channel: buffered bursts yield after four records without requiring another socket wake",function()
        local queued,counts,reads={}, {},0
        local e=setmetatable({Channel={buf="",proven=true},has_android=false,
            UIManager={nextTick=function(_,fn) queued[#queued+1]=fn end},Library={},log=function() end}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/clicks_channel.lua")),e)()
        e.Channel.sock={receive=function() reads=reads+1;return nil,"timeout","" end}
        e.Channel.onLine=function(line) counts[#counts+1]=line;return true end
        for i=1,10 do e.Channel.buf=e.Channel.buf.."record "..i.."\n" end
        eq(e.Channel.drain(),true);eq(#counts,4);eq(#queued,1);eq(reads,0)
        queued[1]();eq(#counts,8);eq(#queued,2);eq(reads,0)
        queued[2]();eq(#counts,10);eq(#queued,2);eq(reads,0);eq(e.Channel.buf,"")
        for i=1,10 do eq(counts[i],"record "..i) end
        e.Channel.drain();eq(reads,1);eq(#queued,2)
    end)
    test("channel: fragmented large records complete and unterminated frames stay bounded",function()
        local queued,closed,received={},0,{}
        local e=setmetatable({Channel={buf="",proven=true},has_android=false,
            UIManager={nextTick=function(_,fn) queued[#queued+1]=fn end},Library={},log=function() end}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/clicks_channel.lua")),e)()
        local wire=string.rep("a",131072).."\n"
        local sock={close=function() closed=closed+1 end,receive=function(_,n)
            local chunk=wire:sub(1,n);wire=wire:sub(n+1)
            if #chunk==n then return chunk end
            return nil,"timeout",chunk
        end}
        e.Channel.sock=sock
        e.Channel.onLine=function(line) received[#received+1]=#line;return true end
        eq(e.Channel.drain(),false);ok(#e.Channel.buf<=65536)
        eq(e.Channel.drain(),false);eq(#e.Channel.buf,131072)
        eq(e.Channel.drain(),true);eq(received[1],131072);eq(closed,0);eq(#queued,0)
        e.Channel.buf="";wire=string.rep("x",150000)
        e.Channel.drain();e.Channel.drain();e.Channel.drain()
        eq(closed,1);eq(e.Channel.sock,nil);eq(e.Channel.buf,"")
    end)
    test("catalog: event channel authenticates and bounds each delivery",function()
        local deliveries,queued={},{}
        local e=setmetatable({Channel={proof="fixture",proven=false},
            UIManager={nextTick=function(_,fn) queued[#queued+1]=fn end},
            Library={receiveEvents=function(body) deliveries[#deliveries+1]=body end},
            Clicks={parseLine=function() end}}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/clicks_channel.lua")),e)()
        local body=Cache.encode({id="fixture",events={}})
        local hex=body:gsub(".",function(c) return string.format("%02x",c:byte()) end)
        eq(e.Channel.onLine("EVENTS "..hex),false);eq(#queued,0)
        eq(e.Channel.onLine("ORBIT fixture"),true);eq(#queued,1);queued[1]()
        eq(e.Channel.onLine("EVENTS "..hex),true);eq(#queued,2);eq(#deliveries,0)
        queued[2]();eq(deliveries[1],body)
        e.Channel.onLine("EVENTS "..string.rep("a",131074));eq(#queued,2)
        e.Channel.onLine("EVENTS a");eq(#queued,2)
    end)
    test("catalog: durable channel delivery is idle with no store reads and replays lost acknowledgements",function()
        local acks,changes,reading,timers=0,0,false,0
        local e=setmetatable({Cache=Cache,log=function() end,
            reading=function() return reading end,Store={readFile=function() error("event dispatch must never read a file") end},
            UIManager={scheduleIn=function() timers=timers+1 end},Channel={connect=function() end},
            Companion={ACTION={PATCH="patch"},workerProblem=function() end,send=function(_,args) eq(args.events_ack,"durable");acks=acks+1 end},
            LibraryAdapter={changed=function() changes=changes+1 end}}, {__index=_G})
        setfenv(assert(loadfile(root.."ko/library.lua")),e)()
        local body=Cache.encode({id="durable",events={{kind="library",owner="opaque"}}})
        e.Library.watchEvents();for _=1,100 do e.Library.pollEvents() end
        eq(timers,0);eq(acks,0);eq(changes,0)
        reading=true;eq(e.Library.receiveEvents(body),true);eq(changes,0);eq(acks,0)
        reading=false;e.Library.pollEvents();eq(acks,1);eq(changes,1)
        -- A reconnect replays the durable batch after a lost acknowledgement.
        e.Library.receiveEvents(body);eq(acks,2);eq(changes,1)
        eq(e.Library.receiveEvents(string.rep("x",65537)),false);eq(acks,2)
        eq(e.Library.receiveEvents(Cache.encode({id="bad",events={{},{},{},{},{},{},{},{},{}}})),false)
        for _=1,100 do e.Library.pollEvents() end
        eq(timers,0);eq(acks,2);eq(changes,1)
    end)


end
