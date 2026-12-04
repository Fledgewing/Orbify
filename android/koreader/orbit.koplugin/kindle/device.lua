-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Kindle device services use KOReader's native device/network owners.
return function(device, network, ui)
    local D={awake=true}
    function D.interactive() return D.awake end
    function D.suspended() D.awake=false end
    function D.resumed() D.awake=true end
    function D.wifiOn() return network:isWifiOn() end
    function D.connect(done) return network:turnOnWifi(done,false) end
    function D.disconnect(done) return network:turnOffWifi(done) end
    function D.battery()
        local power=device:getPowerDevice()
        local level=power and power.getCapacity and power:getCapacity()
        if type(level)~='number' or level~=level or level<0 or level>100 then level=nil end
        return {level=level,charging=power and power.isCharging and power:isCharging()}
    end
    function D.light()
        if not device:hasFrontlight() then return {supported=false} end
        return {supported=true,level=device:getPowerDevice():frontlightIntensity()}
    end
    function D.setLight(level)
        if not device:hasFrontlight() or type(level)~="number" or level~=level or level<0 or level>100 then return false end
        device:getPowerDevice():setIntensity(math.floor(level))
        return true
    end
    function D.sleep()
        if not D.awake then return false end
        if not (ui.event_handlers and ui.event_handlers.Suspend) then return false end
        ui:suspend() -- schedules KOReader's native power handler, including its lifecycle events
        return true
    end
    return D
end
