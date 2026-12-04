-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Final device composition behind Library. Android retains its existing services.
function Library.companion.homeProblem() return Library.companion.workerProblem(_("for BookSync Home")) end
function Library.companion.connectionLabel() return nil end
function Library.companion.statusLabel() return nil end
if not KindleRuntime then return end
local K=KindleRuntime
local function deviceSettings()
    local auto=PluginLoader:getPluginInstance('autosuspend')
    local seconds=auto and auto.auto_suspend_timeout_seconds
    return {reader=Device.model or 'Kindle',sleep_ms=seconds and seconds*1000,
        sleep_label=seconds and seconds>0 and tostring(math.floor(seconds/60))..' min idle' or 'Use KOReader sleep settings',
        writable=not not (auto and auto._unschedule and auto._start and auto._unschedule_kindle and auto._start_kindle)}
end
function K.refreshNative()
    K.battery=K.device.battery();K.light=K.device.light();K.device_snapshot=deviceSettings()
    K.battery_projection={row_count=1,level=K.battery.level,charging=K.battery.charging,
        display={level=K.battery.level and tostring(K.battery.level)..'%' or '—',status=K.battery.charging and 'Charging' or 'On battery',
            estimate='Estimates unavailable',narrow_estimate='Estimates unavailable',page_estimate='Estimates unavailable'},freshness={saved=true}}
    local supported=K.light.supported and type(K.light.level)=='number'
    K.light_projection={row_count=1,supported=not not supported,level=K.light.level,
        state=supported and 'ready' or 'unavailable',message=supported and 'Light · '..tostring(K.light.level)..'%' or 'Frontlight unavailable on this reader',freshness={saved=true}}
end
function K.localRead(op)
    if op=='battery' then return K.battery_projection end
    if op=='local.light' then return K.light_projection end
end
function K.localCommand(op,args)
    if op~='device.sleep' then return false end
    local auto=PluginLoader:getPluginInstance('autosuspend')
    local state=deviceSettings()
    if not state.writable then return true,{error='unsupported'} end
    if not ({[300000]=true,[600000]=true,[900000]=true,[1800000]=true})[args.ms] then return true,{error='unsupported'} end
    auto:_unschedule();auto:_unschedule_kindle()
    auto.auto_suspend_timeout_seconds=args.ms/1000
    G_reader_settings:saveSetting('auto_suspend_timeout_seconds',args.ms/1000)
    auto:_start();auto:_start_kindle()
    K.device_snapshot=deviceSettings()
    return true,{device=K.device_snapshot}
end
function Library.refreshDevice()
    local finish=Budgets.span('library.settings-device.refresh',now_s,log)
    K.refreshNative();Library.device_snapshot=K.device_snapshot
    finish()
end
function Library.companion.homeProblem() return nil end -- Cached UI remains usable without its worker.
function Library.companion.connectionLabel()
    return K.problem() or not SyncRetirement.safe and 'Reading sync needs startup metadata · restart KOReader after setup' or nil
end
function Library.companion.statusLabel() return Library.companion.connectionLabel() or 'BookSync service connected' end
function Library.companion.snapshot()
    return {unavailable=true,error='unsupported',problem=K.problem() or 'Android reader helpers are not available on this reader'}
end
function Library.companion.command(_,done) done({error='unsupported'});return false end
function Library.companion.openStatus() return ReaderCompanionView.open('status') end
function Library.companion.openHelpers() return Library.companion.openStatus() end
function Library.companion.openApps() return false end
function Library.companion.openPin() return false end
function Library.companion.openSetup() return false end
function Library.companion.openHome() return false end
function Library.companion.setupLater() return false end
-- The retained Light widget uses this interface spelling; native effects stay
-- in the existing reader action service on Kindle.
function Library.readerControl(ui,action,value)
    if action~='light' then return Library.readerAction(ui,action,value) end
    local finish=Budgets.span('library.native-light',now_s,log)
    local ok=K.device.setLight(value)
    K.refreshNative();finish();return ok
end
function Library.positionPreview() return nil end -- No blocking IPC or policy evaluation on first draw.
function Library.positionCached(path)
    local raw=Store.readFile(K.private..'/position/'..require('ffi/sha2').md5(path)..'.lua',16385)
    local value=type(raw)=='string' and #raw<=16384 and Cache.decode(raw)
    return type(value)=='table' and value.path==path and value or nil
end
-- Native local setting edits are already durable. No Android reconciliation jobs.
function Library.recommendations(_,done) if done then done({error='unsupported',items={}}) end;return false end
function Updater.check() return 'Updates are not available in this Kindle test build' end
function installStartPatch() return false end
function tailscaleConnect() return false end -- The supervisor owns the on-device overlay.
function Library.pollEvents() end
function Library.watchEvents() K.start() end
local previous_epoch
local function health()
    if K.stopped or K.quitting then return end
    if K.process then K.process:poll() end
    K.refreshNative()
    if not K.probing then
        K.probing=true
        Library.accountReturned(nil,nil,function()
            K.probing=nil
            if previous_epoch and previous_epoch~=Library.transportEpoch() then ReadingSync.ready=false end
            previous_epoch=Library.transportEpoch()
        end)
    end
    UIManager:scheduleIn(5,health)
end
function K.start()
    if K.started or K.stopped then return end
    K.started=true;UIManager:scheduleIn(0,health)
end
function K.stop()
    if K.stopped then return end
    K.stopped=true;K.state='missing';UIManager:unschedule(health)
    Library.stopTransport();K.transport:cancel()
    if K.process then K.process:stop() end
end
function K.shutdown(done)
    if K.stopped then if done then done() end;return end
    K.exit_waiters=K.exit_waiters or {}
    if done then K.exit_waiters[#K.exit_waiters+1]=done end
    if K.quitting then return end
    K.quitting=true;UIManager:unschedule(health);Library.quiesceTransport()
    local untilAt=now_s()+2
    local function settle()
        if Library.transportPending() and now_s()<untilAt then UIManager:scheduleIn(.02,settle);return end
        if Library.transportPending() then log('Kindle service shutdown: local delivery remains unconfirmed') end
        K.stop()
        local waiters=K.exit_waiters;K.exit_waiters={}
        for _,fn in ipairs(waiters) do fn() end
    end
    settle()
end
local quit=UIManager.quit
function UIManager:quit(...)
    if select(1,...)==false or K.stopped then return quit(self,...) end
    if K.quit_requested then return false end
    K.quit_requested=true
    local args,result=pack(...),false
    K.shutdown(function() result=quit(self,unpack(args,1,args.n)) end)
    -- The native implicit-quit gate must keep its loop alive until delivery ends.
    return result
end
function OrbitAndroid:stopPlugin() K.shutdown();return true end
local suspend,resume=OrbitAndroid.onSuspend,OrbitAndroid.onResume
function OrbitAndroid:onSuspend(...) K.device.suspended();return suspend(self,...) end
function OrbitAndroid:onResume(...) K.device.resumed();return resume(self,...) end
K.start()
