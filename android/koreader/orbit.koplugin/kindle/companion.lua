-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Portable companion facade; UI still uses Library and the shipping screens.
local K=KindleRuntime
Companion={PACKAGE='booksync.kindle',AUTHORITY='booksync.kindle',ACTION={},mode='addon',cap_set={wifi=true,screen_off=true},caps_known=true}
for _,name in ipairs({'STORAGE','SLEEP_REFRESH','SQLITE_STRESS','PATCH','UPDATE','NET_UP','NET_DONE','WIFI_OFF','SLEEP_NOW','READER_ACTION','SHOW_STATUS','SHOW_APPS','SHOW_LAUNCHER','STATS','RELAUNCH','SHOW_SETUP','SETUP_LATER','SHOW_PIN','REPORT','RELAUNCH_UI','SLEEP_POOL','SLEEP_PREVIEW','SHOW_SLEEP','SETTINGS'}) do Companion.ACTION[name]=name end
function Companion.state() return K.state=='ok' and 'ok' or 'missing' end
function Companion.installed() return K.state=='ok' end
function Companion.workerProblem() return K.problem() end
function Companion.problem() return K.problem() end
function Companion.disabledText() return K.problem() or 'BookSync service connected' end
function Companion.has(cap) return Companion.cap_set[cap]==true end
function Companion.updateCaps() return Companion.cap_set,Companion.cap_set,false end
function Companion.status()
    if K.state~='ok' then return nil end
    return {version=PATCH_VERSION,mode='addon',caps={'wifi','screen_off'}}
end
function Companion.readFile() return Companion.status() end
function Companion.bookOpen() return inBook() end
function Companion.confirmCommand() return false end
function Companion.bootstrap()
    -- Adapter-owned, version-stamped retirement metadata, never server names in Lua.
    -- One immutable local descriptor before any plugin instances can start.
    local bytes=Store.readFile(K.private..'/bootstrap.literal',16385)
    if type(bytes)~='string' then return {ok='0',why='unavailable'} end
    local value=#bytes<=16384 and Cache.decode(bytes)
    if type(value)~='table' or value.version~=PATCH_VERSION or type(value.plan)~='table' then return {ok='0',why='version'} end
    return {ok='1',body=Cache.encode(value.plan)}
end
function Companion.netUp(_,opts)
    if not K.device.wifiOn() then K.turned_on=not (opts and opts.owner=='manual');K.device.connect() end
    return true,'native'
end
function Companion.wifiOff(_,auto)
    if auto and not K.turned_on then return false end
    K.turned_on=nil;K.device.disconnect();return true
end
function Companion.netDone(_,_,_,_,restore)
    if restore=='off' then return Companion.wifiOff(nil,true) end
end
function Companion.send(action,args)
    args=args or {}
    if action=='NET_UP' then return Companion.netUp(nil,{owner=args.owner}) end
    if action=='WIFI_OFF' then return Companion.wifiOff(nil,args.auto=='1') end
    if action=='SLEEP_NOW' then return K.device.sleep() end
    if action=='NET_DONE' then Companion.netDone(nil,nil,nil,nil,args.restore);return true end
    return false -- Android helpers and later jobs never report imaginary success.
end
