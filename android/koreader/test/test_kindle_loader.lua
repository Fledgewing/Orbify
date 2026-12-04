-- SPDX-License-Identifier: AGPL-3.0-or-later
-- The REAL shipping loader, screens and lifecycle, with native device/socket fakes.
local here=(arg[0]:match('^(.*)/') or '.')
BOOKSYNC_TEST_WORLD=true
local h=dofile(here..'/test_flows.lua');BOOKSYNC_TEST_WORLD=nil
local W,UI=h.W,h.UIManager
local root=here..'/../orbit.koplugin/'
local mode=arg[1]
local noBootstrap=mode=='--no-bootstrap' or mode=='--bad-bootstrap' or mode=='--late-writer'
local C=dofile(root..'kindle/codec.lua')
local Json=dofile(here..'/json_mini.lua')
local function encode(v)
    local t=type(v)
    if t=='string' then return '"'..v:gsub('[%c"\\]',function(c) return ({['"']='\\"',['\\']='\\\\',['\n']='\\n',['\r']='\\r',['\t']='\\t'})[c] or string.format('\\u%04x',c:byte()) end)..'"' end
    if t~='table' then return tostring(v) end
    local out={}
    if v[1] then for _,item in ipairs(v) do out[#out+1]=encode(item) end;return '['..table.concat(out,',')..']' end
    for k,item in pairs(v) do out[#out+1]=encode(k)..':'..encode(item) end;table.sort(out)
    return '{'..table.concat(out,',')..'}'
end
package.preload.dkjson=function() return {encode=encode,decode=function(raw) return Json.decode(raw,true),#raw+1 end} end
local androidCalls=0
package.preload.android=function() androidCalls=androidCalls+1;error('Android bridge requested on Kindle') end
local power={getCapacity=function() return 72 end,isCharging=function() return false end,frontlightIntensity=function(self) return self.level or 24 end,
    setIntensity=function(self,level) self.level=level;W.light=level end}
local device=h.preload.device
device.isAndroid=function() return false end;device.isKindle=function() return true end
device.getPowerDevice=function() return power end;device.hasFrontlight=function() return true end
device.isTouchDevice=function() return true end;device.hasNaturalLight=function() return false end
device.model='Fixture reader'
h.NetworkMgr.isWifiOn=function() return W.wifi end
h.NetworkMgr.turnOnWifi=function(_,done,interactive) W.wifi=true;if done then done() end end
h.NetworkMgr.turnOffWifi=function(_,done) W.wifi=false;if done then done() end end
UI.event_handlers={Suspend=function() end}
UI.suspend=function() W.native_sleeps=(W.native_sleeps or 0)+1 end
W.handle_input=function() return true end
local starts,stops=0,0
local fakeProcess={start=function(path)
    assert(path:match('/kindle/supervisor.sh$'));starts=starts+1
    return {poll=function() return true end,stop=function() stops=stops+1 end}
end}
local realLoad=loadfile
local epoch=C.uint(7,8)
W.daemon=mode~='--missing';W.versionMismatch=mode=='--version';W.ops={};W.commands={}
if mode=='--late-writer' then h.PluginLoader.loaded_plugins={['fixture-sync']={}} end
-- Literal writer comes from the plugin's loaded logic by the time IPC dispatches.
local env
local function reply(request)
    if request.kind=='state' then return env.Cache.encode{signedIn=true,owner='fixture-owner',sync={set=true,available=true},opds={available=true},catalog={canRefresh=true,cachedDetail=true}} end
    if request.kind=='command' then
        W.commands[#W.commands+1]=request.op
        if request.op=='network.status' then return env.Cache.encode{state=W.network_state or 'NeedsLogin'} end
        if request.op=='network.pair' then return env.Cache.encode{state=W.network_state or 'NeedsLogin',login_url=W.challenge} end
        if request.op=='sync.activate'  then return '{ok=true,imported=0}' end
        if request.op=='sync.capture' then return '{queued=true,document="fixture-digest"}' end
        if request.op=='sync.drain' then return '{remaining=0}' end
        return '{error="unsupported"}'
    end
    assert(request.kind=='read')
    local out={C.uint(#request.requests,2)}
    for _,r in ipairs(request.requests) do
        W.ops[#W.ops+1]=r.op
        local value
        if r.op=='capabilities' then value={catalog=true,detail=true,download=true,progress={read=true,write=true,syncCurrent=true}}
        elseif r.op=='window' then value={items={{key='fixture-key',title='Saved book',local_path='fixture.epub'}},total=1,row_count=1,freshness={saved=true}}
        elseif r.op=='library.summary' then value={total=1,on_device=1,in_progress=1,freshness={saved=true}}
        elseif r.op=='catalog.state' then value={running=false,row_count=1}
        else value={error='unsupported',items={},row_count=1,freshness={saved=false}} end
        local body=env.Cache.encode(value);out[#out+1]=C.uint(#body,4)..body
    end
    return table.concat(out)
end
local Socket={connect=function()
    if not W.daemon then return nil end
    local s={sent='',incoming=''}
    function s:connected() return true end
    function s:close() end
    function s:write(bytes)
        local n=math.min(#bytes,127);self.sent=self.sent..bytes:sub(1,n)
        if #self.sent>=72 then
            local length=C.number(self.sent:sub(9,12))
            if #self.sent==72+length then
                local command=C.number(self.sent:sub(7,8))
                local body=command==1 and C.hello('0.0.0-dev',C.uint(8,8)) or reply(Json.decode(self.sent:sub(73),true))
                local header={command=command,flags=1,id=self.sent:sub(17,24),epoch=epoch,view=self.sent:sub(33,40),deadline=self.sent:sub(41,48),token=self.sent:sub(49,64)}
                if W.versionMismatch then header.result=2;body='' end
                self.incoming=C.frame(header,body);self.sent=''
            end
        end
        return n
    end
    function s:read(n) if W.hang then return '' end;local value=self.incoming:sub(1,math.min(n,113));self.incoming=self.incoming:sub(#value+1);return value end
    return s
end}
_G.loadfile=function(path)
    if path:match('/kindle/process.lua$') then return function() return fakeProcess end end
    if path:match('/kindle/socket.lua$') then return function() return Socket end end
    return realLoad(path)
end
local realOpen=io.open
io.open=function(path,fileMode)
    if path=='/var/local/booksync/bootstrap.literal' then
        if mode=='--no-bootstrap' then return nil end
        local version=mode=='--bad-bootstrap' and 'different-product' or '0.0.0-dev'
        local plugins=mode=='--late-writer' and '{"fixture-sync"}' or '{}'
        local raw='{version="'..version..'",plan={plugins='..plugins..',modules={},row_count=1}}'
        return {read=function(_,n) assert(n==16385);return raw end,close=function() end}
    end
    return realOpen(path,fileMode)
end
-- Avoid a host /settings path; no host directory scans or device IO.
local temp=os.tmpname();os.remove(temp);assert(os.execute("mkdir -p '"..temp.."'")==0)
package.preload.datastorage=function() return {getSettingsDir=function() return temp end,getDataDir=function() return temp end} end
local Orbit=dofile(root..'main.lua')
env=getfenv(Orbit.init)
_G.loadfile=realLoad;io.open=realOpen
local function run(seconds) h.run(seconds or 2) end
local count=0
local function test(name,fn) fn();count=count+1;print('ok '..name) end
test('shipping plugin loads on Kindle; supervisor starts once; no Android access',function()
    assert(not Orbit.disabled and type(Orbit.init)=='function' and type(Orbit.onReaderReady)=='function')
    assert(env.HomeHost and env.HomeWidgets and env.AccountView and env.ReaderPanel and env.ReadingSync)
    assert(env.SyncRetirement.safe==not noBootstrap and starts==1 and androidCalls==0)
end)
run(2)
test('service handshake status follows version and availability through fragmented transport',function()
    local expected=mode=='--missing' and 'missing' or mode=='--version' and 'version' or 'ok'
    assert(env.KindleRuntime.state==expected)
    if expected=='ok' then assert(env.Library.cachedAccountState().owner=='fixture-owner') end
end)
local ui={menu={registerToMainMenu=function() end}}
h.FileManager.instance=ui
local reader=Orbit:new{ui=ui}
run(2)
test('native init and later probes do not start another supervisor',function() assert(starts==1 and androidCalls==0) end)
if mode and mode~='--shutdown-timeout' then
    test('cold unavailable service or unsafe retirement never claims sync ownership',function()
        assert(not env.ReadingSync.ready)
        local accepted=env.ReadingSync.activate()
        assert(not accepted and not env.ReadingSync.ready)
        local before=#W.commands
        h.ReaderUI.instance={document={file='fixture.epub'}}
        local shown=#W.presented
        run(7)
        assert(#W.presented==shown and #W.commands==before,'no notice, writer or focus change while reading')
        assert(env.Library.companion.connectionLabel())
        W.files['fixture.epub']=true
        assert(env.Library.open{local_path='fixture.epub'} and W.opened=='fixture.epub')
        assert(env.HomeHost.show() and env.HomeHost.active)
        UI:close(env.HomeHost.active)
    end)
    UI:quit();run(2)
    assert(stops==1 and androidCalls==0)
    assert(os.execute("rm -rf '"..temp.."'")==0)
    print(count..' Kindle '..mode..' startup tests passed')
    return
end
test('later operations settle unsupported without daemon work',function()
    local before=#W.commands;local result
    env.Library.remindersCommand('list',{},function(r) result=r end);run(.1)
    assert(result.error=='unsupported' and not result.pending and #W.commands==before)
    local paint=env.Library.paint('home');local later=paint:widget('word'):read('local.word',{limit=1});paint:flush()
    assert(later.error=='unsupported' and not later.pending)
end)
test('capability mechanism hides later widgets and leaves basic widgets',function()
    local paint=env.Library.paint('home');paint:capabilities();paint:flush();run(2)
    paint=env.Library.paint('home');local caps=paint:capabilities();paint:flush(true)
    assert(caps.catalog and caps.lists.read==false and caps.readingStats==false and caps.reminders==false)
    local ids=env.HomeEditor.available(caps);local found={};for _,id in ipairs(ids) do found[id]=true end
    assert(found['continue-reading'] and found.booklist and not found.word and not found['this-week'] and not found.discover)
end)
local savedKey
test('cached window survives service loss; worker status is honest and paint sends nothing',function()
    local args={op='window',source='reading',query={},offset=0,limit=1,bytes=16384}
    savedKey=env.Cache.encode(args)
    assert(env.LibraryAdapter.request{savedKey});run(2)
    local cached=env.LibraryAdapter.read(savedKey,'window',16384);assert(cached.items[1].local_path=='fixture.epub')
    W.daemon=false;run(7)
    assert(env.KindleRuntime.state=='missing' and env.Library.companion.connectionLabel():find('not running',1,true))
    local before=#W.ops
    cached=env.LibraryAdapter.read(savedKey,'window',16384);assert(cached.items[1].title=='Saved book')
    assert(not env.LibraryAdapter.request{savedKey} and #W.ops==before)
    W.files['fixture.epub']=true
    assert(env.Library.open(cached.items[1]) and W.opened=='fixture.epub','saved reading opens without IPC')
    assert(not env.Library.companion.homeProblem())
    local shown=env.HomeHost.show()
    assert(shown and env.HomeHost.active,'cached Home opens without its daemon')
    UI:close(env.HomeHost.active)
    assert(env.OrbitAndroid.statusText(reader):find('not running',1,true))
end)
test('native Wi-Fi/light/sleep work without daemon or JNI',function()
    W.wifi=false;assert(env.Companion.netUp('explicit',{owner='manual'}));assert(W.wifi)
    assert(env.Companion.wifiOff('explicit',false));assert(not W.wifi)
    env.Companion.netUp('automatic',{owner='auto'});assert(env.KindleRuntime.turned_on)
    h.NetworkMgr:turnOnWifi(nil,true)
    assert(not env.Companion.wifiOff('automatic',true) and W.wifi,'native user toggle keeps Wi-Fi ownership')
    assert(env.Library.readerControl({},'light',35));assert(W.light==35)
    assert(env.Companion.send(env.Companion.ACTION.SLEEP_NOW,{}));assert(W.native_sleeps==1)
end)
test('native device snapshots and sleep delay edits stay behind Library without IPC',function()
    local before=#W.commands
    local paint=env.Library.paint('home')
    local battery=paint:widget('battery'):battery()
    local light=paint:widget('light'):read('local.light',{limit=1})
    paint:flush(true)
    assert(battery.level==72 and battery.display.estimate=='Estimates unavailable' and light.level==35)
    local original=h.PluginLoader.getPluginInstance
    local calls=0
    local auto={auto_suspend_timeout_seconds=600}
    for _,name in ipairs({'_unschedule','_start','_unschedule_kindle','_start_kindle'}) do auto[name]=function() calls=calls+1 end end
    h.PluginLoader.getPluginInstance=function(_,name) if name=='autosuspend' then return auto end end
    local result
    env.Library.sleepAfter(900000,function(r) result=r end);run(.1)
    assert(result.device.sleep_ms==900000 and auto.auto_suspend_timeout_seconds==900)
    assert(h.store.auto_suspend_timeout_seconds==900 and calls==4 and #W.commands==before)
    env.Library.sleepAfter(2147483647,function(r) result=r end);run(.1)
    assert(result.error=='unsupported' and auto.auto_suspend_timeout_seconds==900)
    h.PluginLoader.getPluginInstance=original
    env.KindleRuntime.device.suspended()
    assert(not env.Companion.send(env.Companion.ACTION.SLEEP_NOW,{}),'never toggle a sleeping Kindle awake')
    env.KindleRuntime.device.resumed()
end)
test('daemon recovery and restart fence old writer/cache lifetimes',function()
    W.daemon=true;epoch=C.uint(8,8);run(7)
    assert(env.KindleRuntime.state=='ok' and not env.LibraryAdapter.views[savedKey])
end)
test('private connection settings are native, Wi-Fi aware and transient',function()
    h.ReaderUI.instance=nil;W.wifi=false
    local before=#W.commands
    local s=env.Library.privateConnection()
    assert(not s.wifi and s.message:find('Wi-Fi is off',1,true))
    local entry
    for _,row in ipairs(reader:menuItems()) do if row.text=='Private connection' then entry=row end end
    assert(entry,'private connection is exposed in the real settings menu')
    entry.callback()
    local v=env.PrivateConnectionView.active;run(.2)
    assert(#W.commands==before and not v.qr)
    v:close();W.wifi=true
    local originalClose=UI.close
    UI.close=function(self,w)
        if w and w.onCloseWidget and w.is_pair_qr then
            local image=w[1][1][1]
            if image.onCloseWidget then image:onCloseWidget() end -- native child-first event delivery
            w:onCloseWidget()
        end
        return originalClose(self,w)
    end
    package.preload['ui/widget/qrmessage']=function() return {new=function(_,o)
        local buffer={free=function(self) assert(not self.freed,'QR buffer freed twice');self.freed=true end}
        local image={text=o.text,image=buffer}
        local qr={text=o.text,is_pair_qr=true,[1]={[1]={[1]=image}},onCloseWidget=function() end}
        return qr
    end} end
    W.challenge='https:'..'//'..'pairing.invalid/'..'synthetic-challenge'
    W.network_state='NeedsLogin'
    v=env.PrivateConnectionView.open();run(.2)
    assert(env.Library.privateConnection().label=='Needs sign-in' and not v.qr)
    v.session.connect();run(.2)
    local qr=v.qr;assert(qr and qr.text==W.challenge)
    local image=qr[1][1][1];local buffer=image.image
    for _,cached in pairs(env.LibraryAdapter.views) do assert(not cached:find('synthetic-challenge',1,true)) end
    UI:close(qr)
    assert(qr.text==nil and image.text==nil and image.image==nil and buffer.freed and not v.qr)
    run(2.2);assert(not v.qr,'status polling never recreates a dismissed QR')
    v.session.connect();run(.2);assert(v.qr)
    W.wifi=false;run(2.2)
    assert(not v.qr and env.Library.privateConnection().message:find('Wi-Fi is off',1,true))
    W.wifi=true;run(2.2);v.session.connect();run(.2);assert(v.qr)
    local old=v.qr;W.network_state='Running';run(2.2)
    assert(env.Library.privateConnection().connected and not v.qr and old.text==nil)
    before=#W.commands;run(4.2);assert(#W.commands==before,'polling stops once connected')
    v:close()
    W.network_state='NeedsLogin'
    v=env.PrivateConnectionView.open();run(.2)
    v.session.connect();v:close();run(.2)
    assert(not v.qr,'closed initiating screen never receives a challenge')
    local account=env.AccountView.open()
    account:form('account')
    assert(env.PrivateConnectionView.active,'sign-in form guides pairing before asking for credentials')
    env.PrivateConnectionView.active:close()
    account.password='synthetic-secret'
    before=#W.commands
    account:command('account.signIn',{password='synthetic-secret'})
    assert(account.password==nil and env.PrivateConnectionView.active)
    assert(#W.commands==before,'sign-in guides pairing without submitting credentials')
    env.PrivateConnectionView.active:close();account:close()
    for _,line in ipairs(W.logs) do assert(not line:find('synthetic-challenge',1,true)) end
    W.challenge=nil;UI.close=originalClose
end)
test(mode=='--shutdown-timeout' and 'shutdown deadline reports unconfirmed delivery without claiming success' or 'final reader capture reaches daemon before quit stops its supervisor',function()
    local book={file='fixture.epub',getCurrentPage=function() return 42 end}
    local bookUI={document=book,view={footer={percent_finished=.42}},
        rolling={getLastProgress=function() return 'fixture-position' end},
        doc_settings={readSetting=function(_,key) if key=='summary' then return {status='reading'} end;return 'fixture-digest' end}}
    h.ReaderUI.instance=bookUI;reader.ui=bookUI
    env.ReadingSync.activate();run(1);assert(env.ReadingSync.ready)
    reader:onCloseDocument();reader:onCloseWidget();assert(stops==0)
    local before=#W.commands
    W.hang=mode=='--shutdown-timeout'
    assert(UI:quit()==false);assert(stops==0,'quitting waits for the local capture ACK')
    run(2.1)
    local captured=false
    for i=before+1,#W.commands do if W.commands[i]=='sync.capture' then captured=true end end
    if mode=='--shutdown-timeout' then
        assert(not captured)
        local unconfirmed=false;for _,line in ipairs(W.logs) do if line:find('local delivery remains unconfirmed',1,true) then unconfirmed=true end end
        assert(unconfirmed)
    else assert(captured) end
    assert(stops==1 and env.KindleRuntime.stopped)
    UI:quit();assert(stops==1)
end)
assert(os.execute("rm -rf '"..temp.."'")==0)
print(count..' Kindle loader tests passed')
