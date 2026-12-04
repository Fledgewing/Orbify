-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Keep KOReader's native Kindle network backend. Track explicit native toggles
-- so BookSync never restores off a radio the reader turned on themselves.
local turnOn,turnOff=NetworkMgr.turnOnWifi,NetworkMgr.turnOffWifi
function NetworkMgr:turnOnWifi(done,interactive)
    if interactive then KindleRuntime.turned_on=nil end
    return turnOn(self,done,interactive)
end
function NetworkMgr:turnOffWifi(done)
    KindleRuntime.turned_on=nil
    return turnOff(self,done)
end
