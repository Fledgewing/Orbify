-- SPDX-License-Identifier: MIT
-- Owned Home survives native-owner retirement; a new reader must resolve itself.
local files={}
local base='/sdcard/koreader/e2e-'
local tick
local plugin={onSuspend=function() end}
local env=setmetatable({HomeHost={active={}},Library={controller=function() return plugin end}},{__index=_G})
setfenv(plugin.onSuspend,env)
local reader={}
local manager={instance={orbit=plugin}}
local ui={scheduleIn=function(_,_,fn) tick=fn end}
G_reader_settings={makeTrue=function() end,flush=function() end}
package.preload['ui/uimanager']=function() return ui end
package.preload['apps/reader/readerui']=function() return reader end
package.preload['apps/filemanager/filemanager']=function() return manager end
package.preload.pluginloader=function() return {getPluginInstance=function() end} end
io.open=function(path,mode)
    if mode=='rb' and not files[path] then return nil end
    local value=files[path] or ''
    return {read=function() return value end,close=function() files[path]=value end,
        write=function(_,...)
            local parts={...};for i,v in ipairs(parts) do parts[i]=tostring(v) end
            value=value..table.concat(parts)
        end}
end
os.remove=function(path) files[path]=nil end
os.rename=function(a,b) files[b]=files[a];files[a]=nil;return true end
assert(loadfile('tools/e2e/android/driver.lua'))()
local function command(id)
    files[base..'command.lua']='-- booksync-request:'..id..'\nreturn true'
    tick()
    return files[base..'result']
end
assert(command('aa')=='OK aa\ntrue')
manager.instance=nil
assert(command('bb')=='OK bb\ntrue','owned Home lost its interface controller')
reader.instance={document={}}
assert(command('cc'):match('^FAIL cc\n.*plugin not loaded'),'a new reader borrowed a retired controller')
print('driver owner: native, owned Home and new-reader isolation pass')
