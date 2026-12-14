-- SPDX-License-Identifier: MIT
-- Test-only SDL hardware binding. All application actions use the shipping
-- Library API; no socket, backend, parser, read-model or lifecycle replacement.
local UI=require('ui/uimanager')
local Device=require('device')
assert(Device:isSDL(), 'desktop SDL runtime required')
Device.isKindle=function() return true end
local Network=require('ui/network/manager')
Network.isWifiOn=function() return true end
Network.isConnected=function() return true end
local root=assert(os.getenv('BOOKSYNC_BASIC_ROOT'))
local json=require('dkjson')
local stage='loader'
local env
require('userpatch').registerPatchPluginFunc('orbit',function(plugin) env=getfenv(plugin.init) end)
local function mark(name) stage=name; print('BASIC '..name) end
local function fail(err)
    print('BASIC FAIL '..stage..': '..tostring(err))
    os.exit(1)
end
local co
local function resume(...)
    local ok,err=coroutine.resume(co,...)
    if not ok then fail(err) end
end
local function sleep(seconds)
    UI:scheduleIn(seconds,function() resume() end)
    coroutine.yield()
end
local function command(start)
    local called,result=false,nil
    start(function(r) called=true;result=r;UI:nextTick(function() resume() end) end)
    coroutine.yield()
    assert(type(result)=='table' and not result.error,'Library command failed: '..tostring(result and result.error))
    return result
end
local function waitFor(test)
    local deadline=require('socket').gettime()+10
    repeat
        local value=test()
        if value then return value end
        assert(require('socket').gettime()<deadline,'stage deadline')
        sleep(.05)
    until false
end
co=coroutine.create(function()
    waitFor(function() return env and env.Library and not env.Library.companion.workerProblem() end)
    local L=env.Library
    mark('pair')
    local pairing=env.PrivateConnectionView.open()
    sleep(.1)
    pairing.session.connect()
    waitFor(function() return L.privateConnection().connected end)
    pairing:close()
    mark('sign-in form')
    local f=assert(io.open(root..'/input.json','r'));local input=json.decode(f:read('*a'));f:close();os.remove(root..'/input.json')
    local form=env.AccountView.open()
    form:form('account')
    assert(form.kind=='sync','sync-only state must select the existing sync form')
    -- Use the initiating form's dispatch and completion path with transient input.
    form:command('login.save',input);input=nil
    waitFor(function() assert(not form.error,'sign-in rejected');return not form.busy and L.cachedAccountState().sync and L.cachedAccountState().sync.available end)
    assert(not L.cachedAccountState().signedIn,'sync login is not an account session')
    form:close()
    mark('catalog')
    command(function(done) L.catalogAction('initialize',{},done) end)
    L.fullRefresh()
    local function window(source,query)
        local paint=L.paint('library')
        local result=paint:window(source,query,0,6)
        paint:flush()
        if result.pending then return end
        assert(not result.error,'catalog read failed')
        return result
    end
    local catalog=waitFor(function() return window('library/all',{}) end)
    assert(#catalog.items==1 and catalog.items[1].title=='Fixture journey','fixture catalog')
    mark('search')
    local none=waitFor(function() return window('search',{q='absent-fixture',sort='match'}) end)
    assert(#none.items==0,'search must exclude nonmatching books')
    local found=waitFor(function() return window('search',{q='journey',sort='match'}) end)
    assert(#found.items==1 and found.items[1].key==catalog.items[1].key,'search must find the selected book')
    local book=found.items[1]
    mark('download')
    local options=command(function(done) L.downloadPrepare(book,done) end)
    local job=command(function(done) L.downloadStart(book,assert(options.items[1]),done) end)
    local complete=waitFor(function()
        local status=command(function(done) L.catalogAction('download.status',{id=job.id},done) end)
        assert(status.state~='error' and status.state~='canceled','download failed')
        return status.state=='complete' and status
    end)
    book.local_path=assert(complete.local_path)
    mark('open')
    assert(L.open(book),'open checked EPUB')
    local Reader=require('apps/reader/readerui')
    local reader=waitFor(function() return Reader.instance and Reader.instance.document and Reader.instance end)
    sleep(.2)
    reader:handleEvent(require('ui/event'):new('GotoPercent',40))
    sleep(.2)
    local capture=env.ReadingSync.capture(reader,'manual')
    assert(capture.document and capture.position and capture.percentage>0 and capture.percentage<1,'native locator capture')
    mark('progress')
    command(function(done) L.positionCommand('sync.activate',{quiesced=true,epoch='desktop-basic'},done) end)
    command(function(done) L.positionCommand('sync.capture',capture,done) end)
    reader:onHome()
    sleep(.2)
    local drained=command(function(done) L.positionCommand('sync.drain',{closed_path=book.local_path,online=true},done) end)
    assert(drained.remaining==0,'progress remains unacknowledged')
    local remote=command(function(done) L.syncPosition(capture.document,nil,done) end)
    assert(remote.position==capture.position and math.abs(remote.percentage-capture.percentage)<.00001,'saved progress readback')
    local evidence=assert(io.open(root..'/evidence.json','w'));evidence:write(json.encode({document=capture.document,position=capture.position,percentage=capture.percentage}));evidence:close()
    local passed=assert(io.open(root..'/passed','w'));passed:write('basic\n');passed:close()
    UI:quit()
end)
UI:scheduleIn(.1,function() resume() end)
UI:scheduleIn(60,function() fail('scenario deadline') end)
