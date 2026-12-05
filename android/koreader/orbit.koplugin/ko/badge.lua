-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Copyright (c) 2026 Fledgewing. Part of BookSync (see android/koreader/LICENSE).
-- Part of orbit.koplugin: loaded by main.lua into the plugin's shared environment, in the
-- order main.lua lists (docs/design/orbit-plugin.md "Module layout").

-- The Full refresh's progress (docs/design/sqlite-cache.md "Progress display"): one popup when the
-- reader starts it, then a native notice at the top. One number, from the companion's
-- status (`pct`), that never goes down. A tap on it (outside a book) shows the full message: done
-- and total, time left, errors; another tap folds it. At the end "Done" for a few seconds.
-- E-ink: only the badge's own rectangle is redrawn, at most every EVERY_S and only when what it
-- says changed. It is a toast (every tap goes on to what is under it) and never takes focus; in a
-- book it stays hidden behind the reading gate.
---------------------------------------------------------------------------------------------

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

---------------------------------------------------------------- the widget

local function widgetClass()
    if Badge._class then return Badge._class end
    local okc, InputContainer = pcall(require, "ui/widget/container/inputcontainer")
    if not okc or type(InputContainer) ~= "table" or type(InputContainer.extend) ~= "function" then return nil end
    local W = InputContainer:extend{ name = "orbit_refresh_badge", toast = true }
    function W:init()
        local Geom = require("ui/geometry")
        local GestureRange = require("ui/gesturerange")
        self.dimen = Geom:new{ x = 0, y = 0, w = 0, h = 0 }
        self.ges_events = { Tap = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } } }
        self:build()
    end
    function W:build()
        local Geom = require("ui/geometry")
        local Notification = require("ui/widget/notification")
        local TextBox = require("ui/widget/textboxwidget")
        local Center = require("ui/widget/container/centercontainer")
        local sw, sh = Device.screen:getWidth(), Device.screen:getHeight()
        -- Exactly the native toast used by orbitNote (ko/home.lua), including
        -- its 0.11 font, border, margin and padding. Only its content can wrap.
        if self.frame then self.frame:free() end
        local note = Notification:new{text=self.text,timeout=nil}
        note:_cleanShownStack()
        local original=note.frame[1][1]
        local width=math.min(original:getSize().w,sw-2*(note.margin+note.padding+note.frame.bordersize))
        local text=TextBox:new{text=self.text,face=note.face,width=width,alignment="center"}
        original:free()
        local size=text:getSize()
        note.frame[1]=Center:new{dimen=Geom:new{w=size.w,h=size.h},text}
        self.frame=note.frame
        local frame=self.frame:getSize()
        -- Top-centred, as the shared toast; never in the Home pager/footer lane.
        self.dimen=Geom:new{x=math.floor((sw-frame.w)/2),y=note.margin,w=frame.w,h=frame.h}
        assert(self.dimen.y+self.dimen.h < sh-Device.screen:scaleBySize(80), "refresh notice reaches footer")
    end
    function W:paintTo(bb)
        if self.frame and type(self.frame.paintTo) == "function" then self.frame:paintTo(bb, self.dimen.x, self.dimen.y) end
    end
    -- Taps always go on to what is under the badge (a toast); outside a book they also fold it.
    function W:onTap(_arg, ges)
        if reading() or not (ges and ges.pos and self.dimen and type(self.dimen.contains) == "function" and self.dimen:contains(ges.pos)) then return false end
        Badge.toggle()
        return false
    end
    -- A toast is closed by UIManager on input; this one stays until the run ends.
    function W:onCloseWidget() if Badge.widget == self then Badge.widget = nil end end
    Badge._class = W
    return W
end

-- Redraws only the badge's rectangle (and, when it shrank, the rectangle it left).
local function dirty(w, old)
    local new = w.dimen
    UIManager:setDirty(w, function() return "fast", new end)
    if old and (old.w > new.w or old.h > new.h) then UIManager:setDirty("all", function() return "ui", old end) end
end

-- Shows or changes the badge. -- gate: the Full refresh badge, the user's one exception (sqlite-cache.md "Progress display")
function Badge.draw()
    if type(reading)=="function" and reading() then Badge.close();return end
    local text = Badge.text_now or (Badge.expanded and Badge.long(Badge.status, Badge.pct) or Badge.long(Badge.status, Badge.pct))
    Badge.history = Badge.history or {}
    if Badge.widget and Badge.widget.text == text and Badge.widget.expanded == Badge.expanded then return end
    table.insert(Badge.history, text)
    Badge.drawn_at = nowT()
    local W = widgetClass()
    if not W then return end
    if Badge.widget then
        local w = Badge.widget
        local old = w.dimen
        w.text, w.expanded = text, Badge.expanded
        pcall(w.build, w)
        dirty(w, old)
        return
    end
    local okn, w = pcall(W.new, W, { text = text, expanded = Badge.expanded })
    if not okn or not w then return end
    Badge.widget = w
    UIManager:show(w, "fast") -- gate: the Full refresh badge, the user's one exception (sqlite-cache.md "Progress display")
end

function Badge.close()
    local w = Badge.widget
    Badge.widget, Badge.text_now, Badge.expanded, Badge.status = nil, nil, nil, nil
    if w then
        local old = w.dimen
        UIManager:close(w)
        UIManager:setDirty("all", function() return "ui", old end)
    end
end

---------------------------------------------------------------- the run

-- A Full refresh starts: the popup (only one the reader started), then the badge.
function Badge.start(manual, s)
    Badge.notices = {}
    if Badge.closing then UIManager:unschedule(Badge.closing); Badge.closing = nil end
    Badge.pct, Badge.text_now, Badge.expanded, Badge.status, Badge.running = math.max(0, tonumber(s and s.pct) or 0), nil, nil, s, true
    Badge.resume_notice = manual and s and s.resumed == true or nil
    if Badge.resume_notice then
        Badge.text_now = string.format(_("Full refresh · %d%% · picking up where it left off"), Badge.pct)
    end
    -- The persistent native notice is the single start announcement.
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
        or Badge.widget and Badge.widget.text ~= Badge.long(s,pct)
    Badge.pct = pct
    if not changed and not Badge.expanded and Badge.widget then return end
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
