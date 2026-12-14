-- SPDX-License-Identifier: AGPL-3.0-or-later
local root=(arg[0]:match('^(.*)/') or '.')..'/../orbit.koplugin/'
dofile(root..'logic/ui_util.lua');dofile(root..'logic/cache.lua')
local C=dofile(root..'kindle/codec.lua')
local factory=dofile(root..'kindle/library_adapter.lua')
local total=0
local function test(name,fn) fn();total=total+1;print('ok '..name) end
local function world()
    local w={queue={},sent={},changed=0,time=100,decode=0}
    local transport={}
    function transport:request(cmd,body,token,done)
        w.sent[#w.sent+1]={cmd=cmd,body=body,done=done}
        return {cancel=function() done('cancelled') end}
    end
    w.adapter=factory{transport=transport,codec=C,json={encode=function(value) w.encoded=Cache.copy(value);return '{}' end},
        decode=function(s) w.decode=w.decode+1;return Cache.decode(s) end,
        now=function() return w.time end,schedule=function(_,fn) w.queue[#w.queue+1]=fn end,
        changed=function() w.changed=w.changed+1 end}
    function w:run() while #self.queue>0 do table.remove(self.queue,1)() end end
    function w:reply(body,err,epoch) self.sent[#self.sent].done(err,body,false,epoch or C.uint(1,8));self:run() end
    function w:batch(values)
        local b={C.uint(#values,2)}
        for _,value in ipairs(values) do b[#b+1]=C.uint(#value,4)..value end
        return table.concat(b)
    end
    return w,w.adapter
end
test('one post-paint batch; local read never sends IPC',function()
    local w,a=world();local k=Cache.encode{op='window',limit=1,bytes=1000}
    assert(a.read(k,'window',1000)==nil and #w.sent==0)
    assert(a.request{k});w:run();assert(#w.sent==1 and w.sent[1].cmd==32)
    assert(w.encoded.owner=='device-local' and w.encoded.kind=='read' and #w.encoded.requests==1 and w.encoded.requests[1].bytes==1000)
    local literal=Cache.encode{items={{key='opaque',title='Book'}},row_count=1}
    w:reply(w:batch{literal});local n=w.decode
    local v,size=a.read(k,'window',1000);assert(v.items[1].title=='Book' and size==#literal)
    assert(#w.sent==1 and w.decode==n+1)
end)
test('reject oversized snapshot before decode and reject entire malformed batch',function()
    local w,a=world();local k=Cache.encode{op='book',limit=1,bytes=8}
    a.request{k};w:run();local n=w.decode
    w:reply(w:batch{'{large="too large"}'});assert(a.read(k,'book',8)==nil and w.decode==n)
    w.time=w.time+3;a.request{k};w:run();w:reply(w:batch{'{}'}..'trailing')
    assert(a.read(k,'book',8)==nil)
end)
test('owner change retires queued snapshot publication',function()
    local w,a=world();local k=Cache.encode{op='window',limit=1,bytes=100}
    a.request{k};w:run();a.managed_owner='another';a.owner_epoch=1
    w:reply(w:batch{'{items={}}'});assert(a.read(k,'window',100)==nil)
end)
test('queued commands serialize and cancellation drops presentation only',function()
    local w,a=world();local calls=0
    local _,retire=a.command('sync.capture',{},function() calls=calls+1 end)
    a.command('sync.drain',{},function() calls=calls+1 end);w:run();assert(#w.sent==1)
    retire();w:reply('{ok=true}');assert(calls==0 and #w.sent==2)
    w:reply('{remaining=0}');assert(calls==1)
end)
test('daemon restart retires retained snapshots',function()
    local w,a=world();local k=Cache.encode{op='window',limit=1,bytes=100}
    a.request{k};w:run();w:reply(w:batch{'{items={}}'})
    assert(a.read(k,'window',100))
    a.command('sync.drain',{},function() end);w:run();w:reply('{error="unsupported"}',nil,C.uint(2,8))
    assert(not a.read(k,'window',100))
end)
test('unsupported is a final result, never pending or success',function()
    local w,a=world();local result
    a.command('reminders.list',{},function(r) result=r end);w:run();w:reply('{error="unsupported"}')
    assert(result.error=='unsupported' and not result.pending and not result.ok)
end)
test('queued sign-in captures fields before the caller erases its secret',function()
    local w,a=world();local args={kind='sync',password='transient fixture'}
    a.command('login.save',args,function() end,{kind='account'})
    args.password=nil;w:run()
    assert(w.encoded.args.password=='transient fixture' and args.password==nil)
    assert(a.running.value==nil)
end)
test('cancel unsent sign-in erases typed arguments and does not stall the queue',function()
    local w,a=world();local called=false
    local _,retire=a.command('account.signIn',{password='transient fixture'},function() called=true end,{kind='account'})
    local job=a.queue[1];retire();assert(job.value==nil)
    a.command('sync.drain',{},function() end);w:run()
    assert(#w.sent==1 and w.encoded.op=='sync.drain' and not called)
    w:reply('{remaining=0}')
end)
test('cancel during account state reload still reconciles identity without repainting form',function()
    local w,a=world();local calls=0
    local _,retire=a.command('account.signIn',{},function() calls=calls+1 end,{kind='account'})
    w:run();w:reply('{ok=true}');assert(#w.sent==2)
    retire();w:reply('{owner="fixture-owner",signedIn=true}')
    assert(calls==0 and a.owner()=='fixture-owner' and a.account_snapshot.signedIn)
end)
test('cache and coalescing remain bounded across resets',function()
    local w,a=world()
    for i=1,80 do
        local k=Cache.encode{op='book',key=tostring(i),limit=1,bytes=100}
        a.request{k};w:run();w:reply(w:batch{'{items={}}'});a.reset()
    end
    local n=0;for _ in pairs(a.views) do n=n+1 end
    assert(n==64 and #a.view_order==64)
end)
test('close retires an in-flight reply and all pending state',function()
    local w,a=world();local called=false
    a.command('sync.drain',{},function() called=true end);w:run();a.close();w:run()
    assert(not called and #a.queue==0 and not a.running)
end)
test('an old queued device command never borrows a new account',function()
    local w,a=world();local result
    a.managed_owner='old-owner'
    a.command('sync.capture',{},function(r) result=r end,{kind='device'})
    a.managed_owner='new-owner';a.owner_epoch=a.owner_epoch+1
    w:run();assert(#w.sent==0 and result.error=='canceled')
end)
test('provider pending is unconfirmed, never an acknowledgement',function()
    local w,a=world();local result
    a.command('sync.capture',{},function(r) result=r end);w:run()
    w:reply('{pending=true}')
    assert(result.error=='unavailable' and result.uncertain and not result.queued)
end)
test('shutdown keeps commands, retires refreshes and suppresses presentation',function()
    local w,a=world();local calls=0
    a.request{Cache.encode{op='window',limit=1,bytes=100}}
    a.command('sync.capture',{},function() calls=calls+1 end)
    a.beginShutdown();w:run()
    assert(#w.sent==1 and w.encoded.kind=='command' and a.pending())
    w:reply('{queued=true}');assert(not a.pending() and calls==0)
    assert(not a.request{Cache.encode{op='book',limit=1,bytes=100}})
end)
test('warming and malformed state cannot replace cached account authority',function()
    local w,a=world();local returned
    a.managed_owner='retained-owner';a.account_snapshot={signedIn=true,owner='retained-owner'}
    a.accountReturned(nil,nil,function(value) returned=value end);w:run();w:reply('{pending=true}')
    assert(a.owner()=='retained-owner' and returned.owner=='retained-owner')
    a.accountReturned(nil,nil,function(value) returned=value end);w:run();w:reply('{signedIn="yes",owner="other"}')
    assert(a.owner()=='retained-owner' and returned==nil)
end)
test('native device layer delegates Wi-Fi, light, battery and suspend',function()
    local calls={};local p={getCapacity=function() return 73 end,isCharging=function() return true end,
        frontlightIntensity=function() return 22 end,setIntensity=function(_,n) calls.level=n end}
    local dev={hasFrontlight=function() return true end,getPowerDevice=function() return p end}
    local net={isWifiOn=function() return true end,turnOnWifi=function(_,cb,interactive) assert(not interactive);calls.on=true;if cb then cb() end end,
        turnOffWifi=function() calls.off=true end}
    local d=dofile(root..'kindle/device.lua')(dev,net,{event_handlers={Suspend=function() end},suspend=function() calls.sleep=true end})
    assert(d.wifiOn() and d.battery().level==73 and d.light().level==22)
    d.connect();d.disconnect();assert(d.setLight(35) and not d.setLight(101));d.sleep()
    assert(calls.on and calls.off and calls.level==35 and calls.sleep==true)
    d.suspended();assert(not d.interactive());d.resumed();assert(d.interactive())
end)
print(total..' Kindle adapter tests passed')
