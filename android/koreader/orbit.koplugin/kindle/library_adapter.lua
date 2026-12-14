-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Existing LibraryAdapter port; no screens, catalog policy or server protocol.
-- Paints only decode retained small snapshots. One asynchronous IPC batch per flush.
return function(o)
    local A={sent={},ready={},order={},LOCAL_OWNER="device-local",owner_epoch=0,views={},view_order={},queue={}}
    local serial=0
    function A.owner() return A.managed_owner or A.LOCAL_OWNER end
    function A.reset() A.sent,A.ready,A.order={},{},{} end
    local function publish(kind)
        if o.changed then o.changed({kind=kind or "library",owner=A.owner()}) end
    end
    local function drain()
        if A.running or #A.queue==0 then return end
        local job=table.remove(A.queue,1)
        if job.canceled then o.schedule(0,drain);return end
        A.running=job
        if job.owner and job.owner~=A.owner() then
            A.running=nil;job.value=nil;o.schedule(0,drain);job.done("canceled");return
        end
        local ok,encoded=pcall(o.json.encode,job.value)
        if not ok or type(encoded)~="string" or #encoded>8192 then
            A.running=nil;job.value=nil;o.schedule(0,drain)
            job.done(ok and "budget" or "invalid");return
        end
        local generation=serial
        local ticket=o.transport:request(32,encoded,nil,function(err,body,uncertain,epoch)
            A.running=nil;A.ticket=nil
            if generation~=serial then return end
            if err and o.status then o.status(err) end
            -- Epoch changes invalidate all cached ownership, never adopt an old view.
            if epoch and A.daemon_epoch and epoch~=A.daemon_epoch then
                A.views={};A.view_order={}; A.owner_epoch=A.owner_epoch+1; A.reset()
            end
            if epoch then A.daemon_epoch=epoch end
            o.schedule(0,drain)
            job.done(err,body,uncertain)
        end,job.expected_epoch)
        A.ticket=ticket
        job.value=nil;encoded=nil -- typed credentials live only until dispatch/cancellation
    end
    local function enqueue(value,done,expected_epoch)
        if #A.queue>=32 then done("busy");return false end
        if value.kind~="state" then value.owner=A.owner() end
        local job={value=value,done=done,expected_epoch=expected_epoch,kind=value.kind,owner=value.owner}
        A.queue[#A.queue+1]=job
        o.schedule(0,drain)
        return job
    end
    local function bounded(value,maxBytes)
        if type(value)~="table" then return nil end
        local size=#o.encode(value)
        if size>math.min(maxBytes or 16384,16384) then return nil end
        return value,size
    end
    function A.read(request,op,maxBytes)
        if o.policy and not o.policy.read(op) then return bounded(o.policy.unsupported(),maxBytes) end
        if o.localRead then
            local value=o.localRead(op)
            if value then return bounded(value,maxBytes) end
        end
        if op=="account.state" and A.account_snapshot then return bounded(A.account_snapshot,maxBytes) end
        local view=A.views[request]
        -- Charge actual literal bytes, BEFORE any decoder sees them.
        if view and #view>math.min(maxBytes or 16384,16384) then return nil end
        local value=view and o.decode(view)
        if op=="capabilities" and o.policy then
            value=o.policy.capabilities(type(value)=="table" and value or {})
            value.account=A.account_snapshot or {pending=true}
            if o.localRead and o.localRead("battery") then value.battery=true end
            return bounded(value,maxBytes)
        end
        if type(value)~="table" then
            if o.available and not o.available() then
                return bounded({error="unavailable",pending=false,items={},row_count=1,freshness={saved=false},empty="BookSync service is not running"},maxBytes)
            end
            return nil,view and #view or nil
        end
        return value,#view
    end
    function A.request(requests)
        if A.quitting or #requests==0 or #requests>16 or o.available and not o.available() then return false end
        local wanted,args={},{}
        local now=o.now()
        for _,key in ipairs(requests) do
            if not A.sent[key] or now-A.sent[key]>= (A.ready[key] and 30 or 2) then
                local arg=o.decode(key)
                if type(arg)~="table" or #key>8192 then return false end
                local localValue=o.localRead and o.localRead(arg.op)
                if (not o.policy or o.policy.read(arg.op)) and not localValue and not (arg.op=="account.state" and A.account_snapshot) then
                    wanted[#wanted+1]=key;args[#args+1]=arg
                    if not A.sent[key] then
                        A.order[#A.order+1]=key
                        if #A.order>64 then local old=table.remove(A.order,1);A.sent[old]=nil;A.ready[old]=nil end
                    end
                    A.sent[key]=now
                end
            end
        end
        if #wanted==0 then return false end
        local owner,ownerEpoch=A.owner(),A.owner_epoch
        local accepted=enqueue({kind="read",requests=args},function(err,body)
            if err or owner~=A.owner() or ownerEpoch~=A.owner_epoch then return end
            if type(body)~="string" or #body<2 then return end
            local n=o.codec.number(body:sub(1,2))
            if n~=#wanted then return end
            local at,staged=3,{}
            for i,key in ipairs(wanted) do
                if at+3>#body then return end
                local size=o.codec.number(body:sub(at,at+3));at=at+4
                if size>math.min(tonumber(args[i].bytes) or 16384,16384) or at+size-1>#body then return end
                staged[key]=body:sub(at,at+size-1);at=at+size
            end
            if at~=#body+1 then return end
            -- Validate the entire envelope before atomically publishing any member.
            for key,value in pairs(staged) do
                if not A.views[key] then
                    A.view_order[#A.view_order+1]=key
                    if #A.view_order>64 then A.views[table.remove(A.view_order,1)]=nil end
                end
                A.views[key]=value;A.ready[key]=true
            end
            publish()
        end,A.daemon_epoch)
        return not not accepted
    end
    function A.command(op,args,callback,policy)
        -- Account forms erase their caller-owned secret fields on return. Keep
        -- the transport's own bounded capture until dispatch or cancellation.
        local captured={};for key,value in pairs(args or {}) do captured[key]=value end
        args=captured
        callback=callback or function() end
        policy=policy or {kind="owner"}
        local owner,epoch=A.owner(),A.owner_epoch
        local live,job=true,nil
        local function retire()
            live=false;callback=nil
            if job and A.running~=job then job.canceled=true;job.value=nil end
        end
        local function complete(err,body,uncertain)
            if A.quitting then retire();return end
            if not live then return end
            if policy.kind=="owner" and (owner~=A.owner() or epoch~=A.owner_epoch) or policy.wanted and not policy.wanted() then
                local done=callback;retire();done({error="canceled"});return
            end
            local result=not err and type(body)=="string" and #body<=math.min(policy.maxBytes or 16384,16384) and o.decode(body)
            if type(result)~="table" then result={error=err or "invalid",uncertain=uncertain or nil} end
            -- The asynchronous socket already waits for the command's final
            -- reply. An Android provider pending ticket is not completion here.
            if result.pending then result={error="unavailable",uncertain=true} end
            local function settle(value)
                if not live then return end
                local done=callback;retire();done(value)
            end
            if policy.kind=="account" and not result.error then
                A.accountReturned(nil,nil,function(state)
                    result.state=state
                    if not state then result.error="unavailable" end
                    if policy.wanted and not policy.wanted() then result={error="canceled"} end
                    settle(result)
                end)
            else
                if not result.error and not policy.transient then A.reset();publish() end
                settle(result)
            end
        end
        local result
        if o.localCommand then
            local handled,value=o.localCommand(op,args or {})
            if handled then result=value end
        end
        if not result and o.policy and not o.policy.command(op,args or {}) then result={error="unsupported"} end
        if result then
            local body=o.encode(result)
            o.schedule(0,function() complete(nil,body) end)
            return true,retire
        end
        if o.available and not o.available() then
            o.schedule(0,function() complete("unavailable") end)
            return false,retire
        end
        job=enqueue({kind="command",op=op,args=args or {}},complete,A.daemon_epoch)
        return not not job,retire
    end
    function A.accountReturned(_,_,done)
        return enqueue({kind="state"},function(err,body)
            local state=not err and type(body)=="string" and #body<=16384 and o.decode(body)
            if type(state)~="table" or state.error then
                if o.status then o.status(err or "invalid") end
                if done then done(nil) end;return
            end
            if state.pending then
                if o.status then o.status(nil) end
                if done then done(A.account_snapshot or state) end
                return -- A warming worker cannot erase a retained account publication.
            end
            if type(state.signedIn)~="boolean" or state.owner~=nil and
                (type(state.owner)~="string" or state.owner=="" or #state.owner>4096 or state.owner:find("\0",1,true)) then
                if o.status then o.status("invalid") end
                if done then done(nil) end;return
            end
            if A.managed_owner~=state.owner then
                A.managed_owner=state.owner;A.owner_epoch=A.owner_epoch+1;A.views={};A.view_order={};A.reset()
            end
            local changed=A.account_body~=body
            A.account_body=body
            A.account_snapshot,A.account_bytes=state,#body
            if o.status then o.status(nil) end
            if done then done(state) end
            if changed then publish("account") end
        end)
    end
    function A.openAccount() return false end -- Android activity; existing KOReader account form is used.
    function A.supports(op,args)
        return not o.policy or o.policy.read(op) or o.policy.command(op,args or {})
    end
    function A.watch(on) A.watching=on end
    function A.changed(ev) A.reset();if o.changed then o.changed(ev) end end
    function A.fullRefresh() return o.library().refreshCatalog("full",true) end
    function A.syncNow(reader) return reader:onOrbitSyncAndSleep(true) end
    function A.syncCurrent(done) return o.sync("manual",done) end
    function A.finishCurrent(done) return o.sync("manual",done) end
    function A.readerPosition(path) return o.position(path) end
    function A.readerChecksum(path) return o.checksum(path) end
    function A.pending() return A.running~=nil or #A.queue>0 end
    function A.beginShutdown()
        A.quitting=true
        -- Persist reader commands first; refresh/state work has no exit authority.
        local keep={}
        for _,job in ipairs(A.queue) do
            if job.kind=="command" then keep[#keep+1]=job
            else job.canceled=true;job.value=nil end
        end
        A.queue=keep
    end
    function A.close()
        serial=serial+1
        A.queue={};A.views={};A.view_order={};A.reset()
        if A.ticket then A.ticket.cancel() end
    end
    return A
end
