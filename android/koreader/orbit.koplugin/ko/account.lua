-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Owned account pages and forms use the kit, native keyboard and bounded Library worker port.
AccountView = {}
function AccountView.read(paint)
    local own=not paint
    paint=paint or Library.paint("account")
    local a=paint:accountState()
    if own then paint:flush() end
    return a
end
function AccountView.open(kind)
    Library.accountReturned()
    if AccountView.active then AccountView.active:close() end
    local v=setmetatable({alive=true,state=AccountView.read(),page="summary",focus=kind or "account"},{__index=AccountView})
    AccountView.active=v
    v:paint();if kind then v:form(kind) end
    return v
end
-- KOReader's keyboard is a separate modal window that stays above every page. With no
-- editor open, a keyboard above this form is left over: close it, then report whether the
-- form is what the reader sees. Completion may redraw only that still-visible form.
function AccountView:surface()
    local stack=UIManager._window_stack
    if not self.editor and self.dialog and stack then
        for i=#stack,1,-1 do
            local w=stack[i].widget
            if w==self.dialog then break end
            if w.name=="VirtualKeyboard" then UIManager:close(w) end
        end
    end
    return self.dialog~=nil and UIManager:getTopmostVisibleWidget()==self.dialog
end
function AccountView:close()
    self.alive=false; self:retireCommand(); self.password=nil
    if self.editor then self.editor._input_widget:onCloseKeyboard(); UIManager:close(self.editor);self.editor=nil end
    self:surface()
    if self.dialog then UIManager:close(self.dialog); self.dialog=nil end
    if self.backdrop then UIManager:close(self.backdrop);self.backdrop=nil end
    if AccountView.active==self then AccountView.active=nil end
    Library.changed({kind="account"})
    local settings=SettingsView and SettingsView.active
    if settings and settings.alive and UIManager:getTopmostVisibleWidget()==settings.dialog then settings:paint() end
end
function AccountView:form(kind)
    if kind=="account" and self.state.accountSignIn==false then kind="sync" end
    if kind=="account" and Library.privateConnection and not Library.privateConnection().connected then
        self.password=nil
        PrivateConnectionView.open()
        return
    end
    self.kind=kind; self.page="form"; self.error=nil; self.edited={}
    local l=kind=="account" and self.state or AccountPlan.login(self.state,kind)
    self.server,self.username,self.password=l.server or "",l.username or "",nil
    self.focus="server"; self:paint()
end
function AccountView:retireCommand()
    if self.pending_cancel then self.pending_cancel();self.pending_cancel=nil end
end
function AccountView:back()
    self:retireCommand(); self.busy=false; self.password=nil; self.error=nil
    if self.page=="summary" then self:close(); return end
    if self.page=="signout" then self.focus="signout"

    else self.focus=self.kind or "account" end
    self.page="summary"; self:paint()
end
function AccountView:command(op,args)
    if self.busy then return end
    if op=="account.signIn" and Library.privateConnection and not Library.privateConnection().connected then
        self.password=nil;args.password=nil
        PrivateConnectionView.open()
        return
    end
    self:retireCommand()
    self.busy=true; self.error=nil
    local before=self.state
    self.password=nil
    self:paint()
    local accepted,retire=Library.accountCommand(op,args,function(result)
        -- Outcome class only (ok or a neutral failure kind), never an entry.
        local outcome=result.error and tostring(result.error) or "ok"
        log("account.result op=" .. op .. " outcome=" .. (outcome:match("^[%w%-]+$") and outcome:sub(1,32) or "other") .. (self.alive and "" or " closed"))
        if not self.alive then return end
        self.busy=false
        if result.error then
            self.error=AccountPlan.error(result.error); self.focus=self.error[3]
            -- An open editor repaints the form when it closes.
            if not self.editor and self:surface() then self:paint() end
            return
        end
        self.state=result.state or self.state
        Library.retry()
        if op=="account.signIn" then
            self.result,self.returnFocus=AccountPlan.result(before,self.state); self.page="result"; self.focus="done"
        else self.page="summary"; self.focus=op=="account.signOut" and "account" or self.kind end
        -- Completion may update only the still-visible, explicitly opened form.
        if not self.editor and self:surface() then self:paint() end
    end)
    self.pending_cancel=retire
    args.password=nil
end
-- Measured kit text: long identities and translated copy grow the card, not clip.
function AccountView.paragraph(K,c,text,x,y,w,size,options)
    options=options or {}
    local sample=K.text{text="",w=w,size=size or "small",serif=options.serif}
    local textWidget=require("ui/widget/textboxwidget"):new{text=text,width=w,face=sample.face,
        bold=options.bold or false,fgcolor=options.muted and K.secondary or K.black}
    sample:free();K.put(c,textWidget,x,y)
    return y+textWidget:getSize().h
end
function AccountView.notice(K,c,error,x,y,w)
    local p=K.px;local card=K.canvas(w,p(160))
    K.put(card,K.icon{name="notice-warning",w=p(22)},p(14),p(14))
    local bottom=AccountView.paragraph(K,card,error[1],p(46),p(12),w-p(60),"small",{bold=true})
    bottom=AccountView.paragraph(K,card,error[2],p(46),bottom+p(5),w-p(60),"caption")+p(14)
    local fitted=K.canvas(w,bottom);for _,child in ipairs(card) do fitted[#fitted+1]=child end
    K.put(c,K.frame(fitted,{w=w,h=bottom,radius=p(12),border=p(2)}),x,y)
    return y+bottom
end
function AccountView:edit(field)
    -- One editor at a time: a second would leave the first one's keyboard behind.
    if self.busy or self.editor then return end
    local dialog,input
    local K=BookSyncUI.new();local p=K.px
    local label=({server="Server",username="User name",password="Password"})[field]
    local hint=({server="Include https:// and your server address.",username="Use the user name for your server account.",password="Enter your server password. It stays hidden."})[field]
    local function clear()
        input:setText("");input:onCloseKeyboard();UIManager:close(dialog)
        self.editor=nil
    end
    local function use()
        local value=input:getText()
        local max=field=="server" and 2048 or field=="username" and 100 or 1024
        if #value<=max and not value:find("[\r\n]") then self[field]=value;self.edited[field]=true;self.error=nil
        else self.error={"Check this entry","Use one line and shorten it if needed.",field} end
        clear();self.focus=field;self:paint();return true
    end
    local function cancel() clear();self:paint();return true end
    local sample=K.text{text="",w=p(600),size="body"};local face=sample.face;sample:free()
    input=require("ui/widget/inputtext"):new{text=field=="password" and "" or self[field],
        text_type=field=="password" and "password" or nil,show_password_toggle=false,
        width=Device.screen:getWidth()-p(80),height=p(24),padding=0,margin=0,bordersize=0,scroll=true,
        face=face,parent=self.dialog,enter_callback=use}
    dialog=SettingsPage.new{title="Sign in to your server",subtitle=label,rows={},onBack=use,
        content=function(kit,c,w,y,put)
            kit.label(c,label,p(24),p(94),w-p(48),"medium",{bold=true})
            kit.label(c,hint,p(24),p(126),w-p(48),"small",{muted=true})
            local box=kit.canvas(w-p(48),p(52));kit.put(box,input,p(16),p(14))
            put(kit.frame(box,{w=w-p(48),h=p(52),radius=p(12),border=p(2)}),p(24),p(160),"field")
            local aw=(w-p(60))/2
            put(kit.button{text="Cancel",w=aw,h=p(52),variant="outline",callback=cancel},p(24),p(236),"cancel")
            put(kit.button{text="Done",w=aw,h=p(52),callback=use},p(36)+aw,p(236),"done")
            return p(288)
        end}
    input.parent=dialog
    dialog._input_widget=input
    dialog.onCloseDialog=use
    dialog.getInputText=function() return input:getText() end
    dialog.setInputText=function(_,value) input:setText(value) end
    -- Retain the controller's native input contract for button and keyboard callers.
    dialog.buttons={{{text="Cancel",callback=cancel},{text="Done",callback=use}}}
    self.editor=dialog
    UIManager:show(dialog) -- gate: user action (account keyboard)
    input:onShowKeyboard()
end
function AccountView:paint()
    if not self.alive then return end
    if self.state.pending and (self.page=="summary" or self.page=="form") then
        self.state=AccountView.read()
        if self.page=="form" then
            local l=self.kind=="account" and self.state or AccountPlan.login(self.state,self.kind)
            for _,field in ipairs({"server","username"}) do
                if not self.edited[field] then self[field]=l[field] or "" end
            end
        end
    end
    local finish=Budgets.span("account." .. self.page .. ".paint",now_s,log)
    Budgets.get("screens","account-" .. self.page)
    local buttons={}
    local focus=1
    local function row(id,text,action,enabled,options)
        buttons[#buttons+1]={{id=id,text=text,align="left",enabled=enabled~=false,callback=action or function() end}}
        for k,v in pairs(options or {}) do buttons[#buttons][1][k]=v end
        if id==self.focus then focus=#buttons end
    end
    local a=self.state
    local title="Your server"
    if self.page=="summary" then
        if a.accountSignIn==false then
            row("until",AccountPlan.login(a,"sync").available and "Sync is working" or "Set up sync",nil,false,{info=true,sub="Account and reading statistics are not available on this reader yet."})
            row("sync","Sync login",function() self:form("sync") end,true,{sub="Use your KOReader sync login to browse, download and save your place"})
        elseif a.signedIn then
            row("identity","Signed in as",nil,false,{info=true,detail=a.username or "your account"})
            row("address","Your server",nil,false,{info=true,detail=a.server or "Not saved"})
            row("connection","Connection",nil,false,{info=true,detail=a.connected==true and "Connected" or "Signed in"})
            row("configured","What BookSync set up",nil,false,{info=true,sub="Sync: "..AccountPlan.status(AccountPlan.login(a,"sync")).." · OPDS: "..AccountPlan.status(AccountPlan.login(a,"opds"))})
            row("account","Sign in again…",function() self:form("account") end,true,{sub="If your password changed or sync says you are signed out"})
            row("signout","Sign out",function() self.page="signout"; self.focus="keep"; self:paint() end,true,{sub="Asks first. Keeps your downloaded books and progress"})
        else
            if AccountPlan.login(a,"sync").available then
                -- Sync already works; the account only adds statistics. Say that first.
                row("until","Sync is working",nil,false,{info=true,sub="Your sync login keeps your place in step across devices. Nothing else is needed."})
                row("account","Add stats from your other devices",function() self:form("account") end,true,{sub="Optional. Sign in with your server account. Until then, stats come from this reader only."})
            else
                row("account","Sign in to your server",function() self:form("account") end,true,{sub="Once, with your server account. BookSync then sets up sync and OPDS for you"})
                row("until","Until you sign in",nil,false,{info=true,sub="Stats come from this reader only, and your place doesn’t sync"})
            end
        end
        if a.signedIn or AccountPlan.login(a,"sync").set or AccountPlan.login(a,"opds").set then
            row("logins","LOGINS",nil,false,{info=true,section=true})
            for _,k in ipairs({"sync","opds"}) do
                if a.signedIn or AccountPlan.login(a,k).set then
                    row(k,AccountPlan.names[k],function() self:form(k) end,true,{detail=AccountPlan.status(AccountPlan.login(a,k))})
                end
            end
        end
    elseif self.page=="signout" or self.page=="remove" then
        local out=self.page=="signout"
        title=out and "Sign out of your server?\n" .. AccountPlan.signout(a) or
            "Remove the " .. AccountPlan.names[self.kind] .. "?\n" .. (self.kind=="sync" and "This reader stops syncing your place until a sync login is set again." or
            "This reader can't browse or download from your server until an OPDS login is set again. Downloaded books stay.") .. " Nothing changes on your server."
        row("keep",out and "Stay signed in" or "Keep it",function() self:back() end)
        row("confirm",out and "Sign out" or "Remove",function() self:command(out and "account.signOut" or "login.remove",{kind=self.kind}) end,not self.busy)
    elseif self.page=="result" then
        title="Your server"
        row("done","Done",function() self.page="summary"; self.focus=self.returnFocus; self:paint() end)
    else
        title=self.kind=="account" and "Sign in to your server" or AccountPlan.names[self.kind] .. " · " .. AccountPlan.status(AccountPlan.login(a,self.kind)) .. "\n" ..
            (self.kind=="sync" and "The sync login KOReader uses to send your place between devices." or "For catalog browsing and downloads.") .. " It works with or without your server account."
        if self.kind=="account" then title=title .. "\nUse your server account, once. BookSync then sets up sync and OPDS for you." end
        for _,f in ipairs({"server","username","password"}) do
            local label=({server="Server",username="User name",password="Password"})[f]
            local value=self[f]
            if f=="password" then value=value and value~="" and "••••••" or "Enter password"
            elseif value=="" then value=f=="server" and "Your server address" or "Your user name" end
            row(f,label .. ": " .. value,function() self:edit(f) end,not self.busy)
        end
        if self.kind~="account" and not self.busy then
            local l=AccountPlan.login(a,self.kind)
            if a.signedIn and l.origin=="user" then row("replace","Replace with the account's",function() self:command("login.replace",{kind=self.kind}) end) end
            if l.set then row("remove","Remove " .. AccountPlan.names[self.kind] .. "…",function() self.page="remove"; self.focus="keep"; self:paint() end) end
        end
        row("cancel","Cancel",function() self:back() end)
        row("save",self.busy and "Signing in…" or self.kind=="account" and "Sign in" or "Save",function()
            self:command(self.kind=="account" and "account.signIn" or "login.save",{kind=self.kind,server=self.server,username=self.username,password=self.password})
        end,not self.busy and self.server~="" and self.username~="" and self.password~=nil and self.password~="")
    end
    if self.error then
        if self.error[3]=="phone" then row("phone","Phone setup · on the X4 build",function() end) end
    end
    assert(#buttons<=Budgets.get("screens","account-" .. self.page).displayRows,"Account display row budget exceeded")
    local display={}
    for _,line in ipairs(buttons) do
        local b=line[1]
        local head,sub=b.text:match("^(.-) · (.*)$")
        local name,value=b.text:match("^(.-): (.+)$")
        display[#display+1]={id=b.id,text=name or head or b.text,sub=b.sub or sub,detail=b.detail or value,section=b.section,keyboard=self.page=="form" and (b.id=="server" or b.id=="username" or b.id=="password"),callback=b.enabled and b.callback or nil,enabled=b.enabled}
    end
    for i,line in ipairs(buttons) do
        local b=line[1]
        if b.info then display[i].callback=nil;display[i].enabled=true end
        if b.section then display[i].h=Device.screen:getWidth()/702*36 end
    end
    local hasActions=self.page~="summary"
    local heading,subtitle=title:match("^([^\n]+)\n(.*)$")
    if self.page=="summary" then heading="Your server" end
    local actions={}
    if hasActions then
        local keep={}
        for _,r in ipairs(display) do
            if r.id=="cancel" or r.id=="save" or r.id=="done" or r.id=="keep" or r.id=="confirm" then actions[#actions+1]=r
            else keep[#keep+1]=r end
        end
        display=keep
        for _,r in ipairs(display) do r.h=Device.screen:getWidth()/702*52 end
    end
    local scale=Device.screen:getWidth()/702
    local dialog=SettingsPage.new{title=self.page=="form" and "Your server" or heading or title,subtitle="BookSync settings",
        modal=false,startY=self.page=="form" and scale*(self.error and 275 or 175) or nil,intro=self.page~="form" and subtitle or nil,rows=display,onBack=function() self:back() end,
        content=function(K,c,w,y,put)
            if hasActions then
                local p=K.px
                if self.page=="form" then
                    local optional=self.kind=="account" and not a.signedIn and AccountPlan.login(a,"sync").available
                    K.label(c,optional and "Add stats from your other devices" or heading or title,p(24),p(88),w-p(48),20,{serif=true,bold=true})
                    K.label(c,optional and "Optional. Sync already works with your sync login." or "Use your server account, once.",p(24),p(120),w-p(48),"caption")
                    K.label(c,optional and "Use your server account, which may differ from it." or "BookSync then sets up sync and OPDS for you.",p(24),p(140),w-p(48),"caption")
                    if self.error then AccountView.notice(K,c,self.error,p(24),p(170),w-p(48)) end
                    K.label(c,"Tap a field to edit it. Done or Back keeps your entry.",p(24),y+p(7),w-p(48),"caption",{muted=true})
                elseif self.page=="result" then
                    local cw=w-p(48);local card=K.canvas(cw,p(700))
                    K.put(card,K.icon{name="check",w=p(24)},p(18),p(21))
                    local bottom=AccountView.paragraph(K,card,"Signed in as "..(a.username or "your account"),p(52),p(20),cw-p(72),"medium",{bold=true})
                    bottom=AccountView.paragraph(K,card,a.server or self.server or "Your server",p(20),bottom+p(10),cw-p(40),"small",{muted=true})
                    bottom=AccountView.paragraph(K,card,"BookSync used your server account to set up the rest:",p(20),bottom+p(20),cw-p(40),"small")+p(12)
                    for _,kind in ipairs({"sync","opds"}) do
                        local l=AccountPlan.login(a,kind)
                        local what=not l.set and "Not set up yet. Open Your server to finish setup."
                            or l.origin=="user" and "Kept the login you set."
                            or l.outcome=="created" and "Created for this reader."
                            or "Found the login already on your server."
                        K.label(card,AccountPlan.names[kind],p(20),bottom,p(150),"small",{bold=true})
                        bottom=AccountView.paragraph(K,card,what,p(180),bottom,cw-p(200),"small")+p(12)
                        local line=K.frame(K.canvas(cw-p(40),p(1)),{w=cw-p(40),h=p(1),background=K.line})
                        K.put(card,line,p(20),bottom);bottom=bottom+p(16)
                    end
                    if AccountPlan.login(a,"sync").origin=="user" or AccountPlan.login(a,"opds").origin=="user" then
                        bottom=AccountView.paragraph(K,card,"To use the account’s login instead, open it in Your server and choose Replace with the account’s.",p(20),bottom,cw-p(40),"caption",{muted=true})+p(16)
                    end
                    local actionY=bottom
                    bottom=bottom+p(72)
                    local fitted=K.canvas(cw,bottom);for _,child in ipairs(card) do fitted[#fitted+1]=child end
                    put(K.frame(fitted,{w=cw,h=bottom,radius=p(18),border=p(1.5)}),p(24),p(88),"success")
                    put(K.button{text="Done",w=p(110),h=p(52),callback=actions[1].callback},p(44),p(88)+actionY,"done")
                    return p(88)+bottom
                end
                local aw=(w-p(48)-p(12)*(#actions-1)) / math.max(1,#actions)
                for i,r in ipairs(actions) do
                    local button=K.button{text=r.text,w=aw,h=p(52),enabled=r.enabled,variant=i==#actions and "solid" or "outline",callback=r.callback}
                    if r.enabled==false then button[1].background=K.tile;button[1].color=K.rule end
                    put(button,p(24)+(i-1)*(aw+p(12)),y+p(30),r.id)
                end
                return y+p(30)+p(52)
            end
        end}
    dialog.buttons=buttons
    dialog.focus=focus
    if self.dialog then self:surface();UIManager:close(self.dialog) end
    if self.backdrop then UIManager:close(self.backdrop);self.backdrop=nil end
    self.drawnPage=self.page
    self.dialog=dialog
    UIManager:show(dialog) -- gate: user action (account form; completion requires visible initiating form)
    if self.state.pending and (self.attempt or 0)<6 then
        self.attempt=(self.attempt or 0)+1
        UIManager:scheduleIn(0.5,function()
            if self.alive and (self.page=="summary" or self.page=="form") and not self.editor and self:surface() then self:paint() end
        end)
    end
    finish()
end
function AccountView.syncAction(a)
    local text,kind,note=AccountPlan.sync(a)
    return text, function() AccountView.open(kind) end, note
end
