-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Immutable Library values and explicit intents only. No scheduling or storage in UI.
RemindersUI={}
local function copy(row)
    local draft={}
    for _,key in ipairs({"kind","id","revision","enabled","minuteOfDay","days","message","intervalMinutes","title","detail","editable","sourceLabel"}) do draft[key]=row[key] end
    return draft
end
local function visible(view)
    return view and view.alive and UIManager:getTopmostVisibleWidget()==view.dialog
end
-- Reminder settings pages are BookSync settings screens: the shared kit's 702-unit
-- scale, screen header, type scale, row rules, 52-unit buttons and centred pager.
function RemindersUI.page(view,items,buttons,nav,pageSize)
    local K=BookSyncUI.new();local p=K.px
    local sw,sh=Device.screen:getWidth(),Device.screen:getHeight()
    local c=K.canvas(sw,sh);local widgets={}
    local edge=p(25);local rw=sw-2*edge
    local function put(widget,x,y,id) K.put(c,widget,x,y);if id then widgets[id]=widget end end
    local function rule(y) put(K.divider(rw,true),edge,y-1) end
    widgets.back=K.screenHeader(c,{w=sw,title=view.title,onBack=function() view:back() end})
    local function paragraph(parent,text,x,y,w,size,opts)
        opts=opts or {}
        local sample=K.text{text="",w=w,size=size,bold=opts.bold}
        local block=require("ui/widget/textboxwidget"):new{text=text,width=w,face=sample.face,bold=opts.bold,fgcolor=opts.dim and K.gray or K.black}
        K.put(parent,block,x,y);sample:free();return block:getSize().h
    end
    local interval=view.title=="Interval" and view.screen=="reminders-editor"
    local y=p(K.headerMetrics.rule+4)
    if interval then K.label(c,"While reading",edge,y+p(12),rw,"caption",{bold=true});y=y+p(K.settings.section+8) end
    if view.notice then
        y=y+p(16)+paragraph(c,view.notice,edge,y+p(16),rw,"body")+p(8)
    end
    local actions={}
    for j,line in ipairs(buttons) do
        if line~=nav then
            local row=items[view.offset+j];local b=line[1]
            if row.action then actions[#actions+1]={row=row,button=b}
            else
                local title=row.kitText or row.text or ""
                local note=row.note_func and row.note_func() or row.kitSub
                local detail=row.kitDetail
                if row.checked_func then detail=interval and (row.checked_func() and "Selected" or "") or (row.checked_func() and "●" or "○") end
                local chevron=b.enabled and row.callback and not row.noChevron and not interval and detail
                local dw=0
                if detail and detail~="" then
                    local t=K.text{text=detail,w=rw*.4,size="small",bold=chevron and true or false}
                    dw=t:getSize().w+(chevron and p(25) or 0);t:free()
                end
                local tw=rw-dw-p(detail and 16 or 30)
                local measure=K.canvas(rw,sh)
                local th=paragraph(measure,title,0,0,tw,"small",{bold=true})
                local nh=note and paragraph(measure,note,0,0,tw,"caption") or 0
                local h=math.max(p(K.settings.row),th+(note and nh+p(6) or 0)+p(30))
                local rc=K.canvas(rw,h)
                local top=(h-th-(note and nh+p(6) or 0))/2
                paragraph(rc,title,0,top,tw,"small",{bold=true})
                if note then paragraph(rc,note,0,top+th+p(6),tw,"caption") end
                if detail and detail~="" then
                    local t=K.text{text=detail,w=rw*.4,size="small",bold=chevron and true or false}
                    K.put(rc,t,rw-dw,(h-t:getSize().h)/2)
                    if chevron then K.put(rc,require("ui/widget/imagewidget"):new{file=SOURCE_DIR.."/ko/ui/icons/settings-chevR.svg",width=p(17),height=p(17),is_icon=true,alpha=true},rw-p(17),(h-p(17))/2) end
                end
                local hit=K.hit(rc,{w=rw,h=h,text=b.text,callback=b.callback,enabled=b.enabled})
                put(hit,edge,y,b.id);y=y+h;rule(y)
                if row.kitWarning then
                    local wc=K.canvas(rw,sh)
                    local wh=paragraph(wc,row.kitWarning,p(14),p(12),rw-p(28),"small")+p(24)
                    local fitted=K.canvas(rw,wh);for _,child in ipairs(wc) do fitted[#fitted+1]=child end
                    put(K.frame(fitted,{w=rw,h=wh,border=p(1),radius=p(10)}),edge,y+p(12));y=y+wh+p(24)
                end
            end
        end
    end
    if view.reminderMeta then
        local info=view.reminderMeta()
        if info then y=y+p(12)+paragraph(c,info,edge,y+p(12),rw,"caption")+p(4) end
    end
    for _,action in ipairs(actions) do
        y=y+p(14);local row,b=action.row,action.button
        put(K.button{text=row.kitText or b.text,w=rw,variant=row.primary and "solid" or "outline",enabled=b.enabled,callback=b.callback},edge,y,b.id)
        y=y+p(K.tokens.tap)
    end
    if #items>pageSize then
        -- The same centred pager as Settings and Library (CatalogUI kit).
        local previous,next=CatalogUI.kit().pager(c,{w=sw,h=sh,offset=view.offset,limit=pageSize,total=#items,
            previous=nav[2].callback,next=nav[4].callback,forwardEnabled=nav[4].enabled})
        widgets.previous,widgets.next=previous,next
    end
    local Input=require("ui/widget/container/inputcontainer"):extend{name="booksync_reminders",covers_fullscreen=true}
    function Input:onClose() view:back();return true end
    function Input:getButtonById(id) return widgets[id] end
    function Input:moveFocusTo(x,y) self.focus={x,y} end
    return Input:new{title=view.title,dimen=require("ui/geometry"):new{w=sw,h=sh},key_events={Close={{"Back"}}},K.frame(c,{w=sw,h=sh})}
end

-- A single claimed occurrence, drawn over the untouched native page/Home.
function RemindersUI.sheet(o)
    local sw,sh=Device.screen:getWidth(),Device.screen:getHeight()
    local K=BookSyncUI.new(sw/480);local p=K.px
    local w=p(444);local c=K.canvas(w,sh);local widgets={}
    local y=p(24)
    K.label(c,o.managed and "MANAGED BY "..o.managed or "ON THIS DEVICE",p(24),y,w-p(48),12,{bold=true});y=y+p(25)
    K.label(c,o.interval and "Rest your eyes." or "Reminder",p(24),y,w-p(48),28,{serif=true,bold=true});y=y+p(44)
    local sample=K.text{text="",w=w-p(48),size=22}
    local text=require("ui/widget/textboxwidget"):new{text=o.message,width=w-p(48),face=sample.face}
    K.put(c,text,p(24),y);y=y+text:getSize().h+p(12);sample:free()
    for _,note in ipairs(o.notes) do
        K.label(c,note,p(24),y,w-p(48),14);y=y+p(27)
    end
    for i,action in ipairs(o.buttons) do
        local b=action[1];y=y+p(14)
        local widget=K.button{text=b.text,w=w-p(48),h=p(51),size=17,variant=i==1 and "solid" or "outline",enabled=b.enabled,callback=b.callback}
        K.put(c,widget,p(24),y);widgets[i]=widget;y=y+p(51)
    end
    local h=y+p(24);local fitted=K.canvas(w,h)
    for _,child in ipairs(c) do fitted[#fitted+1]=child end
    local overlay=K.canvas(sw,sh)
    K.put(overlay,K.frame(K.canvas(w+p(14),h+p(14)),{w=w+p(14),h=h+p(14),radius=p(20)}),p(11),math.min(p(220),sh-h-p(24))-p(7))
    K.put(overlay,K.frame(fitted,{w=w,h=h,radius=p(16),border=p(2)}),p(18),math.min(p(220),sh-h-p(24)))
    local Input=require("ui/widget/container/inputcontainer"):extend{name="booksync_reminder_sheet",modal=true,stop_events_propagation=true}
    function Input:moveFocusTo(_,index)
        self.focus={1,index}
        for i,widget in ipairs(widgets) do
            local frame=widget[1];local border=p(i==index and 3 or 1.5)
            frame.bordersize=border;frame.padding=-border
        end
        UIManager:setDirty(self,"ui")
    end
    function Input:getButtonById(id)
        for i,line in ipairs(o.buttons) do if line[1].text==id then return widgets[i] end end
    end
    function Input:onTapClose() o.dismiss();return true end
    function Input:onClose() o.dismiss();return true end
    function Input:onSwipe() o.dismiss();return true end
    function Input:onPan() return true end
    return Input:new{dimen=require("ui/geometry"):new{w=sw,h=sh},buttons=o.buttons,ges_events={TapClose={require("ui/gesturerange"):new{ges="tap",range=require("ui/geometry"):new{w=sw,h=sh}}}},overlay}
end

-- Editing only: the companion still validates and formats the submitted draft.
function RemindersUI.timeDraft(minute,twelve)
    local hour=math.floor((minute or 1260)/60)
    local model={hour=string.format("%02d",twelve and ((hour+11)%12+1) or hour),minute=string.format("%02d",(minute or 1260)%60),twelve=twelve==true,pm=hour>=12,field="hour",fresh=true}
    function model:select(field) self.field=field;self.fresh=true end
    function model:key(key)
        if key=="period" then self.pm=not self.pm;return end
        if key=="backspace" then self[self.field]=self[self.field]:sub(1,-2);self.fresh=false;return end
        if not key:match("^%d$") then return end
        local value=self[self.field]
        self[self.field]=(self.fresh or #value>=2) and key or value..key;self.fresh=false
        if #self[self.field]==2 and self.field=="hour" then self:select("minute") end
    end
    function model:text()
        local h,m=tonumber(self.hour),tonumber(self.minute)
        if not h or not m or m>59 or h>(self.twelve and 12 or 23) or h<(self.twelve and 1 or 0) then return nil end
        return string.format("%02d:%02d",h,m)..(self.twelve and (self.pm and " PM" or " AM") or "")
    end
    return model
end
function RemindersUI.timePicker(minute,twelve,done)
    local K=BookSyncUI.new(Device.screen:getWidth()/480);local p=K.px
    local sw,sh=Device.screen:getWidth(),Device.screen:getHeight()
    local Input=require("ui/widget/container/inputcontainer"):extend{name="booksync_reminder_time",covers_fullscreen=true,modal=true,stop_events_propagation=true}
    local model=RemindersUI.timeDraft(minute,twelve)
    function Input:onClose()
        if self.closed then return true end
        self.closed=true;if RemindersUI.timeDialog==self then RemindersUI.timeDialog=nil end
        UIManager:close(self);return true
    end
    function Input:getInputText() return self.model:text() end
    function Input:getButtonById(id) return self.controls[id] end
    function Input:submit()
        if self.closed then return false end
        local text=self.model:text();if not text then return false end
        self:onClose();done(text);return true
    end
    function Input:rebuild()
        local c=K.canvas(sw,sh);self.controls={}
        local function button(id,text,x,y,w,h,action,opts)
            opts=opts or {};opts.text,opts.w,opts.h=text,p(w),p(h);opts.callback=action
            opts.size=opts.size or 16;opts.variant=opts.variant or "outline"
            local b=K.button(opts)
            if opts.border then b[1].bordersize=opts.border;b[1].padding=-opts.border end
            K.put(c,b,p(x),y);self.controls[id]=b
        end
        -- Shared screen header and type scale; the time fields and keypad keep the
        -- reminder design's 480-unit geometry (larger digit targets).
        local H=BookSyncUI.new();local q=H.px
        self.controls.back=H.screenHeader(c,{w=sw,title="Time",subtitle="Reminders",onBack=function() self:onClose() end})
        local top=q(H.headerMetrics.rule+20);local dy=p(143)-top -- content follows the header, not the old 60-unit bar
        H.label(c,"When should this reminder appear?",q(25),top,sw-q(50),"body")
        local function select(field) self.model:select(field);self:rebuild() end
        local x=self.model.twelve and 100 or 142
        for i,field in ipairs({"hour","minute"}) do
            button(field,self.model[field]=="" and "—" or string.format("%02d",tonumber(self.model[field])),x+(i-1)*122,p(184)-dy,78,74,function() select(field) end,
                {radius=p(8),size=38,border=p(self.model.field==field and 2 or 1)})
        end
        K.label(c,":",p(x+92),p(188)-dy,p(28),36,{bold=true})
        if self.model.twelve then button("period",self.model.pm and "PM" or "AM",344,p(195)-dy,76,50,function() self.model:key("period");self:rebuild() end,{radius=p(6),size=20}) end
        H.label(c,self.model.twelve and "12-hour time" or "24-hour time",p(18),p(278)-dy,p(444),"caption")
        H.label(c,"Tap a field to enter digits.",p(18),p(306)-dy,p(444),"caption")
        -- Shared button: same tap height, width and label size as every other screen.
        local done=H.button{text="Done",w=sw-q(50),variant="solid",enabled=self.model:text()~=nil,callback=function() self:submit() end}
        H.put(c,done,q(25),p(345)-dy);self.controls.done=done
        -- 16-unit top inset + four 45-unit keys + three 5-unit gaps + 5-unit bottom inset.
        self.keypad_h=p(216);self.keypad_y=sh-self.keypad_h
        K.put(c,K.frame(K.canvas(sw,p(1)),{w=sw,h=p(1),ink=true}),0,self.keypad_y)
        local keys={"1","2","3","4","5","6","7","8","9","backspace","0","done-key"}
        for i,key in ipairs(keys) do
            local action=key=="done-key" and function() self:submit() end or function() self.model:key(key);self:rebuild() end
            button("key-"..key,key=="backspace" and "‹" or key=="done-key" and "Done" or key,18+((i-1)%3)*150,self.keypad_y+p(16+math.floor((i-1)/3)*50),144,45,action,
                {radius=p(4),size=16,enabled=key~="done-key" or self.model:text()~=nil})
        end
        local previous=self[1];self[1]=K.frame(c,{w=sw,h=sh});if previous and previous.free then previous:free() end
        UIManager:setDirty(self,"ui")
    end
    local dialog=Input:new{dimen=require("ui/geometry"):new{w=sw,h=sh},key_events={Close={{"Back"}},Select={{"Press"}}},model=model}
    function dialog:onSelect() self:submit();return true end
    dialog:rebuild();RemindersUI.timeDialog=dialog
    UIManager:show(dialog) -- gate: user action (reminder time draft; Back discards)
    return dialog
end

function RemindersUI.open()
    local saved={items={},pending=true}
    local view
    local function reload(retry)
        Library.reminders.list(function(result)
            saved=result
            if visible(view) then view:paint() end
        end,retry)
    end
    local function editor(row,isNew)
        local draft=copy(row)
        local form,saveIntent,deleteIntent
        local saving,retrySave=false,false
        local function preview(nextDraft,inputTime,done)
            Library.reminders.draft(nextDraft,function(result)
                if result.error then form.notice="Check the time, days and message."
                else
                    for key,value in pairs(result) do draft[key]=value end
                    form.notice=nil
                    if done then done() end
                end
                if visible(form) then form:paint() end
            end,inputTime)
        end
        local function input(title,value,callback)
            local dialog
            dialog=require("ui/widget/inputdialog"):new{title=title,input=value or "",buttons={{{text="Cancel",callback=function() UIManager:close(dialog) end},
                {text="Done",callback=function() local text=dialog:getInputText();UIManager:close(dialog);callback(text) end}}}}
            UIManager:show(dialog) -- gate: user action (reminder draft field)
            dialog:onShowKeyboard()
        end
        local function days()
            local mask=draft.days
            local names={"Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"}
            form:push("Days",function()
                local out={}
                for _,item in ipairs({{127,"Every day"},{31,"Weekdays"},{96,"Weekends"}}) do
                    out[#out+1]={text=item[2],checked_func=function() return mask==item[1] end,callback=function()
                        mask=item[1];local nextDraft=copy(draft);nextDraft.days=mask;preview(nextDraft,nil,function() form:back() end)
                    end}
                end
                out[#out+1]={text="Custom days",callback=function()
                    form:push("Custom days",function()
                        local choices={}
                        for i,name in ipairs(names) do
                            local bit=2^(i-1)
                            choices[#choices+1]={text=name,checked_func=function() return math.floor(mask/bit)%2==1 end,callback=function()
                                mask=mask+(math.floor(mask/bit)%2==1 and -bit or bit)
                            end}
                        end
                        choices[#choices+1]={text="Done",enabled=mask>0,callback=function()
                            local nextDraft=copy(draft);nextDraft.days=mask
                            preview(nextDraft,nil,function() form:back();form:back() end)
                        end}
                        return choices
                    end)
                end}
                return out
            end)
        end
        local function save()
            local args={}
            for _,key in ipairs({"kind","id","revision","enabled","minuteOfDay","days","message","intervalMinutes"}) do args[key]=draft[key] end
            if saving then return end
            saveIntent=saveIntent or args
            saving=true;form.notice="Saving…";form:paint()
            Library.reminders.mutate(isNew and "add" or "edit",saveIntent,function(result)
                saving=false
                if result.error then
                    retrySave=true
                    form.notice="Could not save reminder. Try again."
                    if visible(form) then form:paint() end
                else saved=result;if form.alive then form:close() end end
            end)
        end
        form=SettingsView.open(isNew and "Add bedtime reminder" or draft.kind=="interval" and "Rest your eyes" or draft.editable==false and "Reminder" or "Edit reminder",function()
            if draft.editable==false then return {{text="Managed by "..(draft.sourceLabel or "source"),enabled=false},{text=draft.title or "Reminder",enabled=false},{text=draft.message or draft.detail,enabled=false}} end
            local rows={{text=draft.enabled and "On" or "Off",kitText="Reminder",kitDetail=draft.enabled and "On" or "Off",noChevron=true,callback=function() draft.enabled=not draft.enabled end}}
            if draft.kind=="interval" then
                rows[#rows+1]={text="Interval · "..(draft.detail or "Every 20 minutes of reading"),kitText="Interval",kitDetail=tostring(draft.intervalMinutes or 20).." minutes",callback=function()
                    local selected=draft.intervalMinutes or 20
                    form:push("Interval",function()
                        local choices={}
                        for _,n in ipairs({20,30,45,60}) do choices[#choices+1]={text=n.." minutes",checked_func=function() return selected==n end,callback=function()
                            selected=n
                        end} end
                        choices[#choices+1]={text="Done",action=true,primary=true,callback=function()
                            local nextDraft=copy(draft);nextDraft.intervalMinutes=selected
                            preview(nextDraft,nil,function() form:back() end)
                        end}
                        return choices
                    end)
                end}
            else
                rows[#rows+1]={text="Time · "..(draft.title or "21:00"),kitText="Time",kitDetail=draft.title or "21:00",callback=function()
                    RemindersUI.timePicker(draft.minuteOfDay,saved.twelveHour,function(text) preview(draft,text) end)
                end}
                rows[#rows+1]={text="Days · "..(draft.detail or "Every day"),kitText="Days",kitDetail=draft.detail or "Every day",callback=days}
                rows[#rows+1]={text="Message · "..(draft.message and draft.message~="" and draft.message or "Time to stop reading"),kitText="Message",kitSub=draft.message and draft.message~="" and draft.message or "Time to stop reading",height=71,multiline=true,callback=function()
                    input("Message · up to 60 characters",draft.message,function(text)
                        local nextDraft=copy(draft);nextDraft.message=text;preview(nextDraft)
                    end)
                end}
            end
            for _,r in ipairs(rows) do r.enabled=not saving and not retrySave end
            rows[#rows+1]={text="Save",kitText="Save reminder",action=true,primary=true,enabled=not saving,callback=save}
            if not isNew and draft.kind=="time" then rows[#rows+1]={text="Delete",kitText="Delete reminder",action=true,callback=function()
                local confirm
                confirm=require("ui/widget/buttondialog"):new{title="Delete reminder?",buttons={{{text="Cancel",callback=function() UIManager:close(confirm) end}},
                    {{text="Delete",callback=function()
                        UIManager:close(confirm)
                        deleteIntent=deleteIntent or {id=draft.id,revision=draft.revision}
                        Library.reminders.mutate("delete",deleteIntent,function(result)
                            if result.error then form.notice="Could not save reminder. Try again.";if visible(form) then form:paint() end
                            else saved=result;if form.alive then form:close() end end
                        end)
                    end}}}}
                confirm:moveFocusTo(1,1)
                UIManager:show(confirm) -- gate: user action (reminder delete confirmation; Cancel focused)
            end} end
            return rows
        end,"reminders-editor")
        form.reminderMeta=function() if draft.kind=="interval" and form.title=="Rest your eyes" then return "Counts reading time only. A break of 5 minutes resets the count." end end
        form:paint()
        return form
    end
    view=SettingsView.open("Reminders",function()
        if saved.pending then return {{text="Loading reminders…",enabled=false}} end
        if saved.error then return {{text=saved.problem or "Reminders could not be loaded",enabled=false},{text="Retry",callback=function() reload(true) end}} end
        local rows={}
        if saved.notice then rows[#rows+1]={text=saved.notice,enabled=false} end
        for _,row in ipairs(saved.items or {}) do
            rows[#rows+1]={text=(row.title or "Reminder").." — "..(row.enabled and "On" or "Off"),kitText=row.title or "Reminder",kitDetail=row.enabled and "On" or "Off",
                kitWarning=row.kind=="interval" and saved.clockStatus=="unknown" and "Reminders need the time. Connect to Wi-Fi once to set the clock." or nil,
                note_func=function() return row.kind=="interval" and (saved.clockStatus=="unknown" and "Uses reading time; no clock needed" or row.detail) or (row.detail or "").." · "..(saved.clockStatus=="unknown" and "Waiting for time" or row.message and row.message~="" and row.message or "Time to stop reading") end,callback=function() editor(row,false) end}
        end
        if saved.timeCount==0 then rows[#rows+1]={text="No bedtime reminders",enabled=false} end
        if saved.clockStatus=="unknown" then rows[#rows+1]={text="Connect to Wi-Fi",action=true,primary=true,callback=function() Library.companion.openStatus() end} end
        local full=(saved.timeCount or 0)>=8
        rows[#rows+1]={text=full and "8 bedtime reminders — limit reached" or "Add bedtime reminder",kitText=full and "8 bedtime reminders — limit reached" or "Add reminder",action=true,enabled=not full,callback=function()
            Library.reminders.draft({kind="time",enabled=true,minuteOfDay=1260,days=127,message=""},function(result)
                if result.error then view.notice="Could not save reminder. Try again.";if visible(view) then view:paint() end
                elseif visible(view) then editor(result,true) end
            end)
        end}
        return rows
    end,"reminders-list")
    view.reminderMeta=function() if not saved.pending and not saved.error and saved.clockStatus~="unknown" then return tostring(saved.timeCount or 0).." bedtime reminders · On this device" end end
    reload();return view
end
function RemindersUI.closeSheet()
    local entry=RemindersUI.current
    if not entry then return end
    RemindersUI.current=nil;entry.alive=false
    Library.reminders.detach(entry.value)
    UIManager:close(entry.dialog)
end
function RemindersUI.due(value)
    if RemindersUI.current then return end
    local entry={value=value,alive=true,focus=1}
    local interval=value.kind=="interval"
    local actions=interval and {{"Done","done"},{"Turn off","turnOff"}} or {{"Got it","gotIt"},{"10 more minutes","snooze10"},{"Sleep","sleep"}}
    local function respond(action)
        if not entry.alive or entry.busy then return end
        entry.busy=true
        Library.reminders.respond(value,action,function(result)
            entry.busy=false
            if not entry.alive or RemindersUI.current~=entry then return end
            if result.error or result.accepted==false and not result.stale then
                entry.error=action=="turnOff" and "Could not turn off reminder. Try again." or action=="sleep" and "Could not sleep. Keep reading or try again." or "Could not save reminder. Try again."
                entry.focus=1;entry:paint()
            else RemindersUI.closeSheet();Library.reminders.dismissed() end
        end)
    end
    local function input(action)
        if action=="dismiss" then respond(interval and "done" or "gotIt")
        elseif action=="select" then
            local a=actions[entry.focus][2]
            if a~="sleep" or value.sleepAvailable then respond(a) end
        else
            entry.focus=math.max(1,math.min(#actions,entry.focus+(action=="up" and -1 or 1)))
            entry.dialog:moveFocusTo(1,entry.focus)
        end
    end
    function entry:paint()
        local finish=Budgets.span("reminders-sheet.draw",now_s,log)
        local buttons={}
        for _,action in ipairs(actions) do
            buttons[#buttons+1]={{text=action[1],enabled=not (action[2]=="sleep" and not value.sleepAvailable or action[2]=="turnOff" and value.editable==false),
                callback=function() if Library.reminders.actionAllowed() then respond(action[2]) end end}}
        end
        local notes={}
        if value.dueLabel then notes[#notes+1]=value.dueLabel end
        if not interval and not value.sleepAvailable then notes[#notes+1]="Sleep unavailable" end
        if self.error then notes[#notes+1]=self.error end
        local message=interval and "Look at something far away for 20 seconds." or value.message
        local dialog=RemindersUI.sheet{interval=interval,message=message,managed=value.editable==false and (value.sourceLabel or "source") or nil,
            notes=notes,buttons=buttons,dismiss=function() input("dismiss") end}
        dialog.onClose=function() input("dismiss");return true end
        dialog.onSwipe=function() input("dismiss");return true end
        dialog.onPan=function() return true end
        -- Native gestures and Back/page turns always consume the input.
        if Device:isTouchDevice() then
            dialog.ges_events.ReminderSwipe={require("ui/gesturerange"):new{ges="swipe",range=require("ui/geometry"):new{x=0,y=0,w=Device.screen:getWidth(),h=Device.screen:getHeight()}}}
            dialog.onReminderSwipe=dialog.onSwipe
        end
        dialog:moveFocusTo(1,self.focus)
        if self.dialog then UIManager:close(self.dialog) end
        self.dialog=dialog
        if Library.reminders.attach(value,dialog,input) then
            Gate.reminder(value,function() UIManager:show(dialog) end) -- gate: claimed reminder only
        end
        finish()
    end
    RemindersUI.current=entry;entry:paint()
    if not entry.dialog or not Library.reminders.canDraw(value) then RemindersUI.closeSheet() end
end
Library.reminders.subscribe(function(kind,value)
    if kind=="due" then RemindersUI.due(value)
    elseif kind=="retired" and RemindersUI.current and RemindersUI.current.value==value then RemindersUI.closeSheet() end
end)
