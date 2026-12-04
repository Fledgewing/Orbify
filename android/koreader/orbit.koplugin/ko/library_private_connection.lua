-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Kindle private-connection service. No URL enters cached state or persistence.
if not KindleRuntime then return end
local K=KindleRuntime
local state={label='Not set up',connected=false}
function Library.privateConnection()
    local finish=Budgets.span('library.private-connection.read',now_s,log)
    local value={label=state.label,connected=state.connected,wifi=K.device.wifiOn()==true,
        problem=K.problem()}
    value.connected=value.connected and value.wifi and not value.problem
    if not value.wifi then value.message='Wi-Fi is off. Turn on Wi-Fi in KOReader, then tap Connect.'
    elseif value.problem then value.message=value.problem
    elseif value.connected then value.message='Private connection is ready. You can sign in to your server.'
    elseif state.label=='Needs sign-in' then value.message='Tap Connect, then scan the code with your phone to sign in. Tap the code to return.'
    else value.message='Connect this reader before signing in to your server.' end
    finish();return value
end
function Library.privateConnectionSession(changed)
    local live,busy,pairing=true,false,false
    local timer,cancel
    local function schedule(fn)
        timer=function() timer=nil;fn() end
        UIManager:scheduleIn(2,timer)
    end
    local poll
    poll=function(pair)
        if not live or busy or not Library.isForeground() then return end
        if K.device.wifiOn()~=true then
            state={label='Not set up',connected=false};changed();schedule(function() poll() end);return
        end
        busy=true
        local _,retire=Library.networkCommand(pair and 'network.pair' or 'network.status',function(result)
            busy=false;cancel=nil
            -- Always detach the challenge before any presentation callback.
            local url=result.login_url;result.login_url=nil
            if not live or not Library.isForeground() then url=nil;return end
            local s=result.state
            state={connected=s=='Running',label=({Running='Connected',NeedsLogin='Needs sign-in',
                NoState='Not set up',Stopped='Not set up'})[s] or 'Connecting'}
            if result.error then state.label='Not set up' end
            if type(url)~='string' or #url>2048 or not url:match('^https://[^%s]+$') then url=nil end
            if state.connected then pairing=false;url=nil end
            if url then pairing=false end
            changed(url);url=nil
            if live and not state.connected then schedule(function() poll(pairing) end) end
        end)
        cancel=retire
    end
    local session={}
    function session.refresh() poll() end
    function session.connect()
        if timer then UIManager:unschedule(timer);timer=nil end
        pairing=true;poll(true)
    end
    function session.dismiss() pairing=false end
    function session.close()
        live=false;pairing=false
        if timer then UIManager:unschedule(timer);timer=nil end
        if cancel then cancel();cancel=nil end
        changed=nil
    end
    return session
end
