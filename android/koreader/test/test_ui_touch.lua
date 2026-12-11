-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Focused touch regression: real kit, SettingsPage and account editor over native-like
-- widget/keyboard stand-ins. No device, data sources or companion are involved.
local here=arg[0]:match("^(.*)/[^/]*$") or "."
local function eq(a,b) assert(a==b,tostring(a).." ~= "..tostring(b)) end
local function class(base)
    local C=setmetatable({}, {__index=base});C.__index=C
    function C:extend(o) o=o or {};o.__index=o;return setmetatable(o,self) end
    function C:new(o) o=setmetatable(o or {},self);if o.init then o:init() end;return o end
    return C
end
local Widget=class()
function Widget:getSize() return self.dimen or {w=self.width or self.max_width or 20,h=self.height or 20} end
function Widget:paintTo(_,x,y)
    local s=self:getSize()
    self.dimen=self.dimen or {w=s.w,h=s.h};self.dimen.x=x;self.dimen.y=y
end
function Widget:handleEvent(e)
    if self["on"..e.name] then return self["on"..e.name](self,unpack(e.args)) end
end
function Widget:free() end
local Container=class(Widget)
-- WidgetContainer at the pinned KOReader commit: children first to last, then itself.
function Container:propagateEvent(e)
    for _,child in ipairs(self) do if child:handleEvent(e) then return true end end
    return false
end
function Container:handleEvent(e)
    if self:propagateEvent(e) then return true end
    return Widget.handleEvent(self,e)
end
function Container:paintTo(bb,x,y)
    Widget.paintTo(self,bb,x,y)
    for _,child in ipairs(self) do
        local offset=child.overlap_offset or {0,0}
        child:paintTo(bb,x+offset[1],y+offset[2])
    end
end
local function contains(r,p)
    return p.x>=r.x and p.x<r.x+r.w and p.y>=r.y and p.y<r.y+r.h
end
local Input=class(Container)
function Input:onGesture(ges)
    for name,ranges in pairs(self.ges_events or {}) do
        for _,range in ipairs(ranges) do
            local r=type(range.range)=="function" and range.range() or range.range
            if range.ges==ges.ges and contains(r,ges.pos) then
                if self:handleEvent{name=name,args={nil,ges}} then return true end
            end
        end
    end
end
local stack={}
local UI={}
function UI:show(w) stack[#stack+1]=w;w:paintTo(nil,0,0) end
function UI:close(w) for i=#stack,1,-1 do if stack[i]==w then table.remove(stack,i) end end end
-- UIManager:sendEvent at the pinned KOReader commit: only the top window and
-- is_always_active windows underneath it receive input (not every shown dialog).
function UI:sendEvent(e)
    local top=stack[#stack]
    if top and top:handleEvent(e) then return true end
    for i=#stack-1,1,-1 do
        if stack[i].is_always_active and stack[i]:handleEvent(e) then return true end
    end
end
local TextInput=class(Input)
function TextInput:init()
    self.charpos=#self.text+1
    self.ges_events={TapTextBox={{ges="tap",range=function() return self.dimen end}}}
    self.keyboard=Input:new{dimen={x=0,y=700,w=702,h=300}}
    function self.keyboard:onGesture(ges) return contains(self.dimen,ges.pos) or nil end
end
function TextInput:onShowKeyboard() if stack[#stack]~=self.keyboard then stack[#stack+1]=self.keyboard end end
function TextInput:onCloseKeyboard() UI:close(self.keyboard) end
function TextInput:getText() return self.text end
function TextInput:setText(text) self.text=text;self.charpos=#text+1 end
-- Model the native InputText tap contract: focus and position relative to the
-- painted field. Text shaping itself remains KOReader's responsibility.
function TextInput:onTapTextBox(_,ges)
    self.focused=true;self.charpos=math.min(#self.text+1,math.floor((ges.pos.x-self.dimen.x)/10)+1);return true
end
function TextInput:onKeyPress(key)
    if key=="Enter" then return self.enter_callback() end
    if key=="Left" then self.charpos=math.max(1,self.charpos-1);return true end
    if key=="Right" then self.charpos=math.min(#self.text+1,self.charpos+1);return true end
end
local E=setmetatable({UIManager=UI,SOURCE_DIR=here.."/../orbit.koplugin"},{__index=_G})
E.Device={screen={getWidth=function() return 702 end,getHeight=function() return 1000 end,scaleBySize=function(_,n) return n end}}
E.require=function(name)
    if name=="ui/widget/container/inputcontainer" then return Input end
    if name=="ui/widget/inputtext" then return TextInput end
    if name=="ui/geometry" or name=="ui/gesturerange" then return {new=function(_,o) o.x=o.x or 0;o.y=o.y or 0;return o end} end
    if name=="ui/font" then return {getFace=function() return {} end} end
    if name=="ffi/blitbuffer" then return {COLOR_BLACK=0,COLOR_WHITE=255,Color8=function(n) return n end} end
    if name:match("^ui/widget/") then return Container end
    error("unexpected dependency: "..name)
end
for _,path in ipairs({"ko/ui/kit.lua","ko/ui/settings_page.lua","ko/account.lua"}) do
    local fn=assert(loadfile(E.SOURCE_DIR.."/"..path));setfenv(fn,E);fn()
end
local function tap(x,y) return UI:sendEvent{name="Gesture",args={{ges="tap",pos={x=x,y=y}}}} end
local function tapWidget(w)
    local d=w.dimen;return tap(d.x+d.w/2,d.y+d.h/2)
end
local function editor(field)
    stack={}
    -- Deliberately neutral fixture text; never load saved accounts or credentials.
    local v=setmetatable({server="abcdefghij",username="abcdefghij",edited={},paints=0},{__index=E.AccountView})
    function v:paint() self.paints=self.paints+1 end
    v:edit(field)
    local d=v.editor;local input=d._input_widget
    input:setText("abcdefghij");input.focused=false
    eq(stack[#stack],input.keyboard)
    return v,d,input
end
local passed=0
for _,field in ipairs({"server","username","password"}) do
    for _,action in ipairs({"done","cancel","back"}) do
        local v,d,input=editor(field)
        local old=v[field]
        assert(tapWidget(d:getButtonById(action)),action.." tap was lost behind keyboard")
        eq(v.editor,nil);eq(#stack,0);eq(input.text,"");eq(v.paints,1)
        if action=="cancel" then eq(v[field],old) else eq(v[field],"abcdefghij");eq(v.edited[field],true) end
        passed=passed+1
    end
    local v,d,input=editor(field)
    local r=input.dimen
    assert(tap(100,800),"keyboard must retain its own taps")
    eq(input.focused,false);eq(v.editor,d)
    assert(tap(r.x+21,r.y+r.h/2),"field tap was lost behind keyboard")
    eq(input.focused,true);eq(input.charpos,3)
    assert(UI:sendEvent{name="KeyPress",args={"Left"}});eq(input.charpos,2)
    assert(UI:sendEvent{name="KeyPress",args={"Right"}});eq(input.charpos,3)
    assert(UI:sendEvent{name="KeyPress",args={"Enter"}});eq(v.editor,nil);eq(v[field],"abcdefghij")
    passed=passed+1
    v,d,input=editor(field)
    input:onCloseKeyboard() -- key-only device: the form is the top window
    assert(UI:sendEvent{name="KeyPress",args={"Left"}});eq(input.charpos,10)
    assert(UI:sendEvent{name="KeyPress",args={"Right"}});eq(input.charpos,11)
    assert(UI:sendEvent{name="KeyPress",args={"Enter"}});eq(v.editor,nil)
    passed=passed+1
end
-- M8C 0.12.1-preview.92: a tap on the editor page that no control takes must stop
-- there. Before, it reached the always-active form below, whose row opened a second
-- editor; that editor's keyboard then stayed over the form and hid the sign-in result.
do
    local v,d,input=editor("password")
    local opened=0
    local under=E.SettingsPage.new{title="Your server",rows={}}
    local rows=E.SettingsPage.new{title="Your server",rows={{id="username",text="User name",h=1000,callback=function() opened=opened+1 end}}}
    table.insert(stack,1,rows);table.insert(stack,1,under)
    local f,done=d:getButtonById("field").dimen,d:getButtonById("done").dimen
    assert(tap(f.x+f.w/2,math.floor((f.y+f.h+done.y)/2)),"blank editor tap must be consumed by the editor page")
    assert(UI:sendEvent{name="Gesture",args={{ges="hold",pos={x=f.x+f.w/2,y=done.y+done.h+40}}}},"hold on the page surface must stop there")
    eq(opened,0);eq(v.editor,d);eq(stack[#stack],input.keyboard)
    -- Only the page's own surface: a non-modal page smaller than the screen passes the rest on.
    local small=E.SettingsPage.new{title="Small",rows={},w=300,h=300}
    stack={rows,small}
    eq(tap(500,600),true);eq(opened,1)
    passed=passed+1
end
-- Exercise hit geometry through nested placement and repaint at a different origin.
local K=E.BookSyncUI.new(1)
local outer=K.canvas(400,400);local inner=K.canvas(200,150);local hits=0
local button=K.button{text="Done",w=100,callback=function() hits=hits+1 end}
K.put(inner,button,30,40);K.put(outer,inner,50,60)
outer:paintTo(nil,17,23)
assert(outer:handleEvent{name="Gesture",args={{ges="tap",pos={x=100,y=130}}}});eq(hits,1)
eq(outer:handleEvent{name="Gesture",args={{ges="tap",pos={x=16,y=23}}}},nil)
outer:paintTo(nil,117,123)
assert(outer:handleEvent{name="Gesture",args={{ges="tap",pos={x=200,y=230}}}});eq(hits,2)
-- A sheet over a full-screen scrim blocker (Home widget picker): canvases offer input in
-- z-order, so the sheet's Close gets its tap and the blocker only sees taps outside.
local screen=K.canvas(702,1000);local closed,dismissed,under=0,0,0
K.put(screen,K.button{text="Under",w=100,callback=function() under=under+1 end},20,20)
local blocker=K.hit(K.canvas(702,1000),{w=702,h=1000,callback=function() dismissed=dismissed+1 end})
function blocker:onKitTap(_,ges)
    if ges.pos.y>=122 then return true end
    self.callback();return true
end
K.put(screen,blocker,0,0)
local sheet=K.canvas(678,868)
K.put(sheet,K.button{text="Close",w=52,callback=function() closed=closed+1 end},612,14)
K.put(screen,sheet,12,122)
screen:paintTo(nil,0,0)
assert(screen:handleEvent{name="Gesture",args={{ges="tap",pos={x=12+612+26,y=122+14+26}}}});eq(closed,1);eq(dismissed,0)
assert(screen:handleEvent{name="Gesture",args={{ges="tap",pos={x=300,y=500}}}});eq(closed,1);eq(dismissed,0)
assert(screen:handleEvent{name="Gesture",args={{ges="tap",pos={x=70,y=46}}}});eq(dismissed,1);eq(under,0)
print((passed+2).." touch tests passed")
