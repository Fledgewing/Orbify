-- SPDX-License-Identifier: MIT
-- Observe painted bounds without executing a native control's callback.
local encoded_context
package.preload.json=function() return {encode=function(v) if v.x then return v.x..','..v.y end;encoded_context=v;return 'context' end} end
Store={read=function() return {} end};Badge={start=function() end,finish=function() end}
plugin={onSuspend=function() end}
Device={screen={getWidth=function() return 1404 end,getHeight=function() return 1872 end}}
local root={}
local ticks,handled={},{}
UI={getTopmostVisibleWidget=function() return root end,forceRePaint=function() end,
    sendEvent=function(_,ev) handled[#handled+1]=ev.handler end,tickAfterNext=function(_,f) ticks[#ticks+1]=f end}
assert(loadfile('tools/e2e/android/release_driver.lua'))()
local w={text='Done',callback=function() error('must not invoke callback') end,dimen={x=100,y=200,w=40,h=60}}
root[1]=w
assert(ReleaseE2e.control(nil,'Done')=='120,230')
w.enabled=false;assert(not pcall(ReleaseE2e.control,nil,'Done'))
w.enabled=true;root[2]={text='Done',callback=function() end,dimen=w.dimen}
assert(not pcall(ReleaseE2e.control,nil,'Done'))
root[2]=nil;w.dimen.x=-1;assert(not pcall(ReleaseE2e.control,nil,'Done'))
w.dimen.x=1400;assert(not pcall(ReleaseE2e.control,nil,'Done'))
print('painted controls: bounds, ambiguity, disabled state and callback isolation pass')

-- Failure receipts carry small states, never the acquisition identity or an
-- unexpected server error message.
liveUI=function() return nil end
HomeHost={};SettingsView={};StorageUI={};ReadingSync={ready=false};SyncRetirement={safe=false}
Library={downloadState=function() return {state='error',error='unexpected private response'} end}
UI._window_stack={}
ReleaseE2e.acquisition={key='synthetic-book-key',available=true,login=true,local_file=false}
assert(ReleaseE2e.context()=='context')
assert(encoded_context.acquisition.key==nil and encoded_context.acquisition.error=='other')
assert(encoded_context.acquisition.available and encoded_context.acquisition.login)
assert(encoded_context.sync_safe==false and encoded_context.reader==false)
print('failure context: bounded flags and allowlisted errors pass')

-- Native input is counted where KOReader dispatches it and settles only after
-- deferred callbacks had two UI ticks; re-attaching keeps the same counter.
local function drain() while #ticks>0 do table.remove(ticks,1)() end end
UI:sendEvent({handler='onGesture',args={{ges='tap',pos={x=5,y=6}}}})
assert(handled[1]=='onGesture' and ReleaseE2e.input.count==1 and ReleaseE2e.settled(0)=='pending')
table.remove(ticks,1)();assert(ReleaseE2e.settled(0)=='pending')
drain();assert(ReleaseE2e.settled(0)=='ready' and ReleaseE2e.input.last.ges=='tap' and ReleaseE2e.input.last.top=='other')
UI:sendEvent({handler='onPaint'});assert(ReleaseE2e.input.count==1 and #ticks==0)
local counter=ReleaseE2e.input
assert(loadfile('tools/e2e/android/release_driver.lua'))()
assert(ReleaseE2e.input==counter)
UI:sendEvent({handler='onKeyPress',args={}});drain()
assert(handled[#handled]=='onKeyPress' and #handled==3 and ReleaseE2e.settled(1)=='ready')
print('native input: dispatch count, settle ticks and re-attach pass')
