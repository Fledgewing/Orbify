-- SPDX-License-Identifier: AGPL-3.0-or-later
-- @fixture kindle/library-ops-hand.json
-- Exercise the same LibraryAdapter decoder with daemon-generated encoder bytes.
-- Explicit paths must exist; only the default missing export falls back to hand data.
local here=(arg[0]:match('^(.*)/') or '.')
local root=here..'/../orbit.koplugin/'
local Json=dofile(here..'/json_mini.lua')
dofile(root..'logic/ui_util.lua');dofile(root..'logic/cache.lua')
local C=dofile(root..'kindle/codec.lua')
local Factory=dofile(root..'kindle/library_adapter.lua')
local explicit=arg[1] or os.getenv('BOOKSYNC_KINDLE_FIXTURES')
local generated=(os.getenv('BOOKSYNC_FIRMWARE_ROOT') or ((os.getenv('HOME') or '')..'/booksync-review/wt/kindle-013'))..'/reports/kindle/library-ops.json'
local path=explicit or generated
local f=io.open(path,'rb')
if not f and not explicit then path=here..'/../../../shared/fixtures/kindle/library-ops-hand.json';f=io.open(path,'rb') end
assert(f,'Kindle fixture export is missing')
local text=f:read(4*1024*1024+1);f:close();assert(#text<=4*1024*1024,'Fixture file budget exceeded')
local manifest=Json.decode(text,true)
assert(manifest.schema==1 and (manifest.origin=='hand' or manifest.origin=='daemon'))
if path==generated then assert(manifest.origin=='daemon','Default firmware export must come from its encoder') end
assert(type(manifest.product)=='string' and #manifest.product>0 and #manifest.cases>0)
local function unhex(value)
    assert(type(value)=='string' and #value%2==0 and not value:find('[^%da-fA-F]'),'invalid fixture hex')
    return (value:gsub('..',function(pair) return string.char(tonumber(pair,16)) end))
end
local function subset(actual,wanted,at)
    if type(wanted)~='table' then assert(actual==wanted,(at or 'result')..' differs');return end
    assert(type(actual)=='table',(at or 'result')..' missing table')
    for k,v in pairs(wanted) do subset(actual[k],v,(at or 'result')..'.'..tostring(k)) end
end
local count=0
for _,case in ipairs(manifest.cases) do
    assert(type(case.name)=='string' and type(case.request)=='table' and type(case.expect)=='table')
    local raw=unhex(case.response_hex)
    assert(#raw<=131072,'Library frame exceeds its wire budget')
    local queue,calls={},0
    local function schedule(_,fn) queue[#queue+1]=fn end
    local transport={request=function(_,command,body,token,done)
        assert(command==32 and token==nil)
        assert(#body<=8192,'Request exceeds Library command budget')
        local decoded=Json.decode(body,true)
        if decoded.kind~="state" then assert(decoded.owner==case.request.owner or decoded.owner=="device-local","missing captured owner") end
        subset(decoded,case.request,'request')
        calls=calls+1;assert(calls==1,'Fixture unexpectedly needs another command')
        schedule(0,function() done(nil,raw,false,C.uint(1,8)) end)
        return {cancel=function() end}
    end}
    local adapter=Factory{transport=transport,codec=C,json=Json,encode=Cache.encode,decode=Cache.decode,
        now=function() return 1 end,schedule=schedule}
    adapter.managed_owner=case.request.owner
    local kind=case.request.kind
    local result,keys
    if kind=='state' then adapter.accountReturned(nil,nil,function(value) result=value end)
    elseif kind=='command' then
        adapter.command(case.request.op,case.request.args,function(value) result=value end,{kind='device'})
    else
        assert(kind=='read' and #case.request.requests>=1 and #case.request.requests<=16)
        keys={};for _,request in ipairs(case.request.requests) do keys[#keys+1]=Cache.encode(request) end
        assert(adapter.request(keys))
    end
    local turns=0
    while #queue>0 do turns=turns+1;assert(turns<100);table.remove(queue,1)() end
    assert(calls==1,'Fixture never reached the transport')
    if keys then
        result={}
        for i,key in ipairs(keys) do
            local request=case.request.requests[i]
            local value,bytes=adapter.read(key,request.op,request.bytes)
            assert(value and bytes<=request.bytes and bytes<=16384,'Projection byte bound failed')
            local rows=value.row_count or (value.items and #value.items or 1)
            assert(type(rows)=='number' and rows>=0 and rows==math.floor(rows) and rows<=request.limit,'Projection row bound failed')
            result[i]=value
        end
    end
    subset(result,case.expect,case.name)
    count=count+1
end
print(count..' Kindle '..manifest.origin..' fixture cases passed'..(manifest.origin=='hand' and ' (hand-authored; not daemon evidence)' or ''))
