-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Replaces Android JNI discovery at the loader's existing device service seam.
local function module(name) return assert(loadfile(SOURCE_DIR..'/kindle/'..name..'.lua'))() end
KindleRuntime={module=module,private=os.getenv('BOOKSYNC_PRIVATE_DIR') or '/var/local/booksync',state='starting',stopped=false}
local K=KindleRuntime
K.device=module('device')(Device,NetworkMgr,UIManager)
K.codec=module('codec');K.policy=module('operations')
local Process=module('process')
K.process=Process.start(SOURCE_DIR..'/kindle/supervisor.sh')
local Socket=module('socket')
local Transport=module('transport')(K.codec)
K.transport=Transport.new{product=PATCH_VERSION,required=K.codec.uint(8,8),timeout=15000,
    connect=function() return Socket.connect(K.private..'/library.sock') end,
    now=function() return math.floor(time.to_s((time.monotonic or time.now)())*1000) end,
    schedule=function(d,fn) UIManager:scheduleIn(d,fn) end,unschedule=function(fn) UIManager:unschedule(fn) end}
local json=require('dkjson')
local function objects(value,depth)
    if type(value)~='table' then return value end
    assert((depth or 0)<40,'Library request nesting exceeded')
    local out={};for k,v in pairs(value) do out[k]=objects(v,(depth or 0)+1) end
    if next(out)==nil then setmetatable(out,{__jsontype='object'}) end
    return out
end
function K.problem()
    if K.state=='ok' then return nil end
    if K.state=='version' then return 'BookSync service is incompatible · update plugin and service together' end
    if K.state=='starting' then return 'BookSync service is starting · saved books still open' end
    return 'BookSync service is not running · saved books still open'
end
local function status(err)
    -- A rejected old account is still a healthy service. The next bounded state
    -- reload reconciles identity; never substitute current credentials for it.
    if err=='result_5' then return end
    local before=K.state
    K.state=err and (err=='version' and 'version' or 'missing') or 'ok'
    if not K.quitting and before~=K.state and Library and Library.changed and (not reading or not reading()) then Library.changed({kind='service'}) end
end
LibraryAdapter=module('library_adapter'){
    codec=K.codec,transport=K.transport,policy=K.policy,
    json={encode=function(value) return json.encode(objects(value)) end},encode=Cache.encode,decode=Cache.decode,
    now=now_s,schedule=function(d,fn) UIManager:scheduleIn(d,fn) end,status=status,
    available=function() return not K.stopped and K.state=='ok' end,
    changed=function(ev)
        if ev.kind=='account' and ReadingSync then ReadingSync.ready=false end
        if not K.quitting and Library and Library.changed then Library.changed(ev) end
    end,
    library=function() return Library end,sync=function(...) return ReadingSync.run(...) end,
    position=function(path)
        local ui=liveUI();local footer=ui and ui.document and ui.document.file==path and ui.view and ui.view.footer
        local fraction=footer and footer.percent_finished
        if type(fraction)=='number' and fraction==fraction and fraction>=0 and fraction<=1 then return fraction end
    end,
    checksum=function(path)
        local ui=liveUI()
        if ui and ui.document and ui.document.file==path and ui.doc_settings then return ui.doc_settings:readSetting('partial_md5_checksum') end
    end,
    localRead=function(op) if K.localRead then return K.localRead(op) end end,
    localCommand=function(op,args,done) if K.localCommand then return K.localCommand(op,args,done) end end,
}
-- Compatibility names for shared internal services. No Android bridge or call is
-- attempted. New native effects use K.device behind Library, not these shims.
Jni={isInteractive=K.device.interactive,isResumed=K.device.interactive,wifiEnabled=K.device.wifiOn,
    vpnActive=function() return nil end,call=function() return nil end,startActivity=function() return false end,
    sendBroadcast=function() return false end,takeIntentExtra=function() return nil end,
    appEnabledSetting=function() return nil end,appLabel=function() return nil end,packageSigners=function() return nil end}
has_android,android=false,nil
