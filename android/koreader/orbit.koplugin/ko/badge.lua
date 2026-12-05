-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Copyright (c) 2026 Fledgewing. Part of BookSync (see android/koreader/LICENSE).
-- Part of orbit.koplugin: loaded by main.lua into the plugin's shared environment, in the
-- order main.lua lists (docs/design/orbit-plugin.md "Module layout").

-- Full refresh uses the existing Home/catalog subtitle band. Status is a UI memo:
-- no floating window, focus change, paint-time read or companion round-trip. Reading
-- hides it; the existing host owns invalidation and its bounded snapshot batch.
Badge = { EVERY_S = 3, DONE_S = 5, POPUP_S = 6, MARGIN = 6 }

-- Bounded details only: these messages never open another widget.
function Badge.notice(what)
    Badge.notices = Badge.notices or {}
    if Badge.notices[#Badge.notices] == tostring(what) then return end
    table.insert(Badge.notices, tostring(what))
    if #Badge.notices > 8 then table.remove(Badge.notices, 1) end
end

local function nowT() return UIUtil.now() end

-- "37%".
function Badge.short(pct) return string.format("%d%%", pct or 0) end

-- The companion publishes the same reader-facing line for both applications.
function Badge.long(s, pct)
    s = s or {}
    if s.notice_label then return s.notice_label end
    local line = string.format(_("Full refresh · %d%%"), pct or 0)
    local eta = tonumber(s.eta_s)
    if eta and eta > 0 then line = line .. string.format(_(" · about %d min left"), math.max(1,math.floor(eta/60+0.5))) end
    return line
end

-- The start popup's text.
function Badge.popupText(pct)
    return string.format(_("Full refresh in progress · about %d%% done · you can keep reading and browsing while it loads"), pct or 0)
end

-- Refresh lives in the owning screen's reserved subtitle band. No floating widget
-- may obscure its title, navigation or actions; other screens keep their own layout.
function Badge.headerText()
    if type(reading)=="function" and reading() then return nil end
    if not Badge.running and not Badge.closing then return nil end
    return Badge.text_now or Badge.long(Badge.status,Badge.pct)
end
local function changedHeader()
    local host=HomeHost and HomeHost.active
    if host and host.refreshHeader then host:refreshHeader() end
end
function Badge.draw()
    if type(reading)=="function" and reading() then return end
    local text=Badge.text_now or Badge.long(Badge.status,Badge.pct)
    if Badge.rendered_text==text then return end
    Badge.history=Badge.history or {};Badge.history[#Badge.history+1]=text
    Badge.rendered_text=text;Badge.drawn_at=nowT()
    changedHeader()
end
function Badge.close()
    local widget=Badge.widget
    Badge.widget,Badge.text_now,Badge.expanded,Badge.status,Badge.rendered_text=nil,nil,nil,nil,nil
    if widget then UIManager:close(widget) end
    changedHeader()
end

---------------------------------------------------------------- the run

-- A Full refresh starts: publish its initial subtitle without opening a window.
function Badge.start(manual, s)
    Badge.notices = {}
    if Badge.closing then UIManager:unschedule(Badge.closing); Badge.closing = nil end
    Badge.pct, Badge.text_now, Badge.expanded, Badge.status, Badge.running = math.max(0, tonumber(s and s.pct) or 0), nil, nil, s, true
    Badge.resume_notice = manual and s and s.resumed == true or nil
    if Badge.resume_notice then
        Badge.text_now = string.format(_("Full refresh · Resuming · %d%%"), Badge.pct)
    end
    -- The reserved subtitle is the single start announcement.
    Badge.draw()
end

-- The companion's status, at each poll: the % never goes down; drawn when it changed, at most
-- every EVERY_S.
function Badge.update(s)
    if not Badge.running then return end
    Badge.status = s
    local pct = math.min(99, math.max(Badge.pct or 0, tonumber(s and s.pct) or 0))
    local resumed = Badge.resume_notice
    if resumed then Badge.text_now, Badge.resume_notice = nil, nil end
    local changed = pct ~= Badge.pct or resumed
        or Badge.rendered_text ~= Badge.long(s,pct)
    Badge.pct = pct
    if not changed and not Badge.expanded then return end
    if nowT() - (Badge.drawn_at or 0) < Badge.EVERY_S then return end
    Badge.draw()
end

-- Pressed again while it runs: the full message.
function Badge.expand()
    if not Badge.running then return end
    Badge.expanded = true
    Badge.draw()
end

function Badge.toggle()
    Badge.expanded = not Badge.expanded or nil
    Badge.draw()
end

-- The run ended: "Done" (or why it stopped) for DONE_S, then the badge goes.
function Badge.finish(text, s)
    if not Badge.running then return end
    Badge.running = nil
    if s then Badge.status = s end
    if text == nil then Badge.pct = 100 end
    Badge.text_now = text or (s and s.notice_label) or string.format(_("Full refresh done at %s"),os.date("%H:%M"))
    Badge.expanded = text and true or nil
    Badge.draw()
    Badge.closing = function() Badge.closing = nil; Badge.close() end
    UIManager:scheduleIn(text and Badge.DONE_S * 2 or Badge.DONE_S, Badge.closing)
end
