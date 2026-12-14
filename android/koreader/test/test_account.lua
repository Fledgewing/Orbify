-- SPDX-License-Identifier: AGPL-3.0-or-later
return function(test,eq,ok,here)
    local root=here .. "/../orbit.koplugin/"
    local e=setmetatable({},{__index=_G})
    for _,path in ipairs({"logic/account.lua","logic/budgets.lua"}) do setfenv(assert(loadfile(root .. path)),e)() end
    local P=e.AccountPlan
    local function login(origin) return {set=origin~=nil,available=origin~=nil,origin=origin} end
    test("account: sign-out names exactly what stops for account-only, own sync and mixed logins",function()
        local a={signedIn=true,sync=login("account"),opds=login("account")}
        local t=P.signout(a); ok(t:find("Sync stops",1,true)); ok(t:find("Browsing and downloading",1,true)); ok(not t:find("own sync",1,true))
        a.sync=login("user"); t=P.signout(a); ok(not t:find("Sync stops",1,true)); ok(t:find("sync keeps working",1,true))
        a.sync=login("account"); a.opds=login("user"); t=P.signout(a); ok(t:find("Sync stops",1,true)); ok(t:find("still download",1,true)); ok(not t:find("Browsing and downloading",1,true))
    end)
    test("account: kept login and result focus follow the first changed login",function()
        local rows,f=P.result({sync=login("user")},{sync=login("user"),opds={set=true,outcome="created"}})
        eq(f,"opds"); ok(rows[1]:find("Kept: the one you set",1,true)); ok(rows[1]:find("Replace",1,true)); eq(rows[2],"OPDS login: Created")
        rows,f=P.result({}, {sync=login("user"),opds={set=true,outcome="created"}})
        eq(f,"opds"); ok(rows[1]:find("Kept: the one you set",1,true),"worker provenance is authoritative even after a cold initial read")
        rows,f=P.result({}, {sync={set=true,outcome="found"},opds=login("account")}); eq(f,"sync"); eq(rows[1],"Sync login: Found")
        rows,f=P.result({sync=login("user"),opds=login("user")},{sync=login("user"),opds=login("user")}); eq(f,"account")
        rows,f=P.result({sync=login("account"),opds=login("account")},{sync=login("account"),opds=login("account")}); eq(f,"account"); eq(rows[1],"Sync login: Found")
    end)
    test("account: surface states and all errors stay neutral",function()
        eq(P.sync({signedIn=false},true),"Not signed in · Sign in")
        eq(P.sync({signedIn=true},true),"No sync login · Set up")
        eq(P.sync({sync=login("user")}),nil)
        for _,id in ipairs({"unauthorized","unavailable","too-old","two-step"}) do ok(P.error(id)[1]); ok(P.error(id)[3]) end
        -- M8C 0.12.1-preview.92: every failure kind names its own cause, never a generic one.
        local seen={}
        for _,id in ipairs({"unauthorized","unavailable","too-old","forbidden","rate-limited","invalid-response","expired","invalid","timeout","two-step"}) do
            local m=P.error(id); ok(m[1] and m[2] and m[3],id); ok(not seen[m[1]],id .. " shares a message"); seen[m[1]]=true
        end
        eq(P.error("unauthorized")[1],"Wrong user name or password")
        eq(P.error("unavailable")[1],"Couldn't reach your server")
        eq(P.error("too-old")[1],"Your server doesn't support account statistics")
        eq(P.error("http-503")[1],"Your server returned an error (HTTP 503)")
        ok(not seen[P.error("something-new")[1]],"unknown kinds are not reported as a network failure")
        for _,id in ipairs({"summary","form","signout","remove","result"}) do eq(e.Budgets.get("screens","account-" .. id).spawns,0) end
    end)
    -- Run the actual view/controller with stand-ins for native widgets and the worker.
    local shown,completion,current,commands={},nil,nil,{}
    local nativeRequire=require
    e.require=function(name)
        if name=="ui/widget/buttondialog" then return {new=function(_,args)
            args.moveFocusTo=function(self,x,y) self.focus=y end
            return args
        end} end
        if name=="ui/widget/inputtext" then return {new=function(_,o)
            o.getText=function() return "typed-secret" end
            o.setText=function(self,text) self.cleared=text end
            o.onShowKeyboard=function() end;o.onCloseKeyboard=function() end
            return o
        end} end
        if name=="ui/widget/inputdialog" then return {new=function(_,args)
            args.onShowKeyboard=function() end
            args.getInputText=function() return "typed-secret" end
            args.setInputText=function(self,s) self.cleared=s end
            return args
        end} end
        return nativeRequire(name)
    end
    e.BookSyncUI={new=function() return {px=function(n) return n end,text=function() return {face={},free=function() end} end} end}
    e.SettingsPage={new=function(o) o.onClose=o.onBack;return o end}
    e.Device={screen={getWidth=function() return 700 end,scaleBySize=function(_,n) return n end}}
    e.now_s=function() return 1 end; e.log=function() end
    e.UIManager={show=function(_,d) current=d; shown[#shown+1]=d end,close=function(_,d) if current==d then current=nil end end,
        getTopmostVisibleWidget=function() return current end,scheduleIn=function() end}
    e.Library={paint=function() return {accountState=function() return {signedIn=true,sync=login("user"),opds=login("account")} end,flush=function() end} end,
        accountReturned=function() end,retry=function() end,changed=function() end,accountCommand=function(op,args,done)
            commands[#commands+1]={op=op,kind=args.kind,password=args.password,server=args.server,username=args.username}; completion=done
        end}
    setfenv(assert(loadfile(root .. "ko/account.lua")),e)()
    local function tap(v,id)
        for _,line in ipairs(v.dialog.buttons) do for _,b in ipairs(line) do if b.id==id then return b.callback() end end end
        error("missing action " .. id)
    end
    local function focused(v) return v.dialog.buttons[v.dialog.focus][1].id end
    test("account flows: Remove asks with Keep focused; Back, Save and Replace return to login",function()
        local v=e.AccountView.open("sync"); tap(v,"remove"); eq(v.page,"remove"); eq(focused(v),"keep")
        tap(v,"keep"); eq(v.page,"summary"); eq(focused(v),"sync")
        v:form("sync"); tap(v,"remove"); v:back(); eq(v.page,"summary"); eq(focused(v),"sync")
        v:form("sync"); tap(v,"replace"); eq(commands[#commands].op,"login.replace"); completion({state={signedIn=true,sync=login("account"),opds=login("account")}})
        eq(v.page,"summary"); eq(focused(v),"sync")
        v:form("opds"); tap(v,"remove"); tap(v,"confirm"); eq(commands[#commands].op,"login.remove")
        completion({state={signedIn=true}}); eq(focused(v),"opds")
        v:form("sync"); v.server="https://library.invalid"; v.username="fixture"; v.password="transient"
        v:paint(); tap(v,"save"); eq(v.password,nil); eq(commands[#commands].op,"login.save")
        completion({state={sync=login("user")}}); eq(focused(v),"sync"); v:close()
    end)
    test("account flows: every error clears secrets and focuses its recovery",function()
        for _,code in ipairs({"unauthorized","unavailable","too-old","two-step"}) do
            local v=e.AccountView.open("account"); v:command("account.signIn",{password="temporary"})
            eq(v.password,nil); completion({error=code}); eq(v.error,P.error(code)); eq(focused(v),P.error(code)[3]); v:close()
        end
    end)
    test("account flows: sign-out and result Done restore exact focus; closed form never reopens",function()
        local v=e.AccountView.open(); tap(v,"signout"); eq(focused(v),"keep"); tap(v,"keep"); eq(focused(v),"signout")
        tap(v,"signout"); v:back(); eq(focused(v),"signout")
        tap(v,"signout"); tap(v,"confirm"); completion({state={signedIn=false,sync=login("user")}}); eq(focused(v),"account")
        v:form("account"); v:command("account.signIn",{}); completion({state={signedIn=true,sync=login("user"),opds={set=true,outcome="created"}}})
        eq(v.page,"result"); tap(v,"done"); eq(focused(v),"opds")
        v:form("account"); v:command("account.signIn",{}); local done=completion; v:close(); local count=#shown; done({state={signedIn=true}}); eq(#shown,count)
    end)
    test("account flows: native password field is masked, cleared and never included in a paint",function()
        local v=e.AccountView.open("sync"); v:edit("password")
        local keyboard=current
        eq(keyboard._input_widget.text_type,"password"); eq(keyboard._input_widget.show_password_toggle,false); keyboard.buttons[1][2].callback()
        eq(keyboard._input_widget.cleared,""); eq(v.password,"typed-secret")
        for _,line in ipairs(v.dialog.buttons) do for _,b in ipairs(line) do ok(not b.text:find("typed-secret",1,true)) end end
        v:back(); eq(v.password,nil); eq(focused(v),"sync"); v:close()
    end)
    test("account form: native Done and Back retain drafts, enable submit and call the worker",function()
        local v=e.AccountView.open("account")
        eq(v.dialog.modal,false);eq(v.backdrop,nil)
        for _,field in ipairs({"server","username","password"}) do
            v:edit(field);local input=current
            eq(input._input_widget.height,24);eq(input._input_widget.bordersize,0);ok(input._input_widget.enter_callback)
            if field=="username" then input:onCloseDialog() else input.buttons[1][2].callback() end
            eq(v[field],"typed-secret");eq(input._input_widget.cleared,"")
            if field~="password" then
                local found=false
                for _,r in ipairs(v.dialog.rows) do if r.id==field then eq(r.detail,"typed-secret");found=true end end
                ok(found)
            end
        end
        local save
        for _,line in ipairs(v.dialog.buttons) do if line[1].id=="save" then save=line[1] end end
        eq(save.enabled,true);save.callback()
        local c=commands[#commands];eq(c.op,"account.signIn");eq(c.server,"typed-secret");eq(c.username,"typed-secret");eq(c.password,"typed-secret")
        eq(v.password,nil);v:close()
    end)
    test("account form: imported public identity prefills without a password",function()
        local v=e.AccountView.open();v.state={signedIn=false,server="https://fixture.invalid",username="reader"}
        v:form("account");eq(v.server,"https://fixture.invalid");eq(v.username,"reader");eq(v.password,nil)
        v:edit("server");current.buttons[1][1].callback();eq(v.server,"https://fixture.invalid");v:close()
    end)
    test("account form: late imported defaults do not replace an edited field",function()
        local v=e.AccountView.open("account");v:edit("server");current:onCloseDialog()
        local read=e.AccountView.read
        e.AccountView.read=function() return {server="https://imported.invalid",username="imported-reader"} end
        v.state={pending=true};v:paint()
        eq(v.server,"typed-secret");eq(v.username,"imported-reader");eq(v.password,nil)
        e.AccountView.read=read;v:close()
    end)
    test("account editor: rejects pasted line breaks without replacing the saved draft",function()
        local v=e.AccountView.open("account");v.server="https://saved.invalid";v:edit("server")
        current._input_widget.getText=function() return "first\nsecond" end
        current:onCloseDialog();eq(v.server,"https://saved.invalid");eq(v.error[3],"server")
        eq(v.editor,nil);v:close()
    end)
    test("account presentation: success names the identity and setup; errors precede editable fields",function()
        local labels={}
        local K={px=function(n) return n end,gray=1,black=0,light=2}
        K.canvas=function(w,h) return {dimen={w=w,h=h}} end
        K.put=function(c,child,x,y) return child end
        K.label=function(c,text) labels[#labels+1]=text end
        K.icon=function() return {} end;K.frame=function(c) return c end
        K.button=function(o) return {o} end
        local paragraph=e.AccountView.paragraph
        e.AccountView.paragraph=function(k,c,text,x,y,w,size) labels[#labels+1]=text;return y+24 end
        local v=e.AccountView.open("account");v.state={signedIn=true,username="reader",server="https://fixture.invalid",sync={set=true,origin="user"},opds={set=true,outcome="created"}}
        v.page="result";v:paint();eq(v.dialog.title,"Your server");eq(v.dialog.intro,nil)
        v.dialog.content(K,{},702,67,function() end)
        local rendered=table.concat(labels,"|")
        for _,text in ipairs({"Signed in as reader","https://fixture.invalid","Sync login","Kept the login you set.","OPDS login","Created for this reader."}) do ok(rendered:find(text,1,true),text) end
        v:form("account");v.error=P.error("unauthorized");v:paint();labels={}
        local ends=e.AccountView.notice(K,{},v.error,24,170,654)
        ok(ends<v.dialog.startY,"error card ends before the first field")
        eq(labels[1],v.error[1]);eq(labels[2],v.error[2]);eq(v.dialog.title,"Your server")
        e.AccountView.paragraph=paragraph;v:close()
    end)
    test("account UI: only the neutral library port owns commands and state",function()
        local f=assert(io.open(root .. "ko/account.lua","rb")); local text=f:read("*a"); f:close()
        for _,forbidden in ipairs({"Jni.","Companion.","/auth/","/opds/","bookorbit","BookOrbit","saveSettings","io.open","os.execute","io.popen"}) do
            ok(not text:find(forbidden,1,true),forbidden)
        end
    end)

    test("account flows: hidden error results cannot repaint over reading; Close invalidates Home",function()
        local v=e.AccountView.open("account"); v:command("account.signIn",{}); current={name="reader"}
        local count=#shown; completion({error="unauthorized"}); eq(#shown,count)
        local invalidations=0; e.Library.changed=function(ev) eq(ev.kind,"account"); invalidations=invalidations+1 end
        v:close(); eq(invalidations,1); e.Library.changed=function() end
    end)

    test("account: an adopted sync login reads as working; the account sign-in as optional",function()
        local v=e.AccountView.open()
        v.state={signedIn=false,sync=login("user"),opds={}};v:paint()
        eq(v.dialog.rows[1].text,"Sync is working");eq(v.dialog.rows[1].callback,nil)
        eq(v.dialog.rows[2].text,"Add stats from your other devices");ok(v.dialog.rows[2].callback)
        ok(v.dialog.rows[2].sub:find("Optional",1,true))
        for _,r in ipairs(v.dialog.rows) do ok(not r.text:find("Until you sign in",1,true)) end
        v:close()
    end)
    test("account: one editor at a time; results wait for it and stray keyboards close (M8C preview 92)",function()
        local v=e.AccountView.open("account");v.state={signedIn=false,sync=login("user")};v:paint()
        local form=v.dialog
        v:edit("password");local first=v.editor;ok(first)
        v:edit("username");eq(v.editor,first,"a second editor opened over the first")
        -- A result that lands while an editor is open repaints the form when it closes.
        v.password="typed-secret";v.editor=nil;v:command("account.signIn",{});v.editor=first;current=first
        local before=#shown;completion({error="unauthorized"});eq(#shown,before);eq(v.error[1],"Wrong user name or password")
        -- A keyboard left above the form is closed before the result paints and on close.
        v.editor=nil;form=v.dialog;current=form
        local keyboard={name="VirtualKeyboard"};local closed={}
        e.UIManager._window_stack={{widget=form},{widget=keyboard}}
        local close=e.UIManager.close
        e.UIManager.close=function(self,d) closed[#closed+1]=d;close(self,d) end
        ok(v:surface());eq(closed[1],keyboard)
        closed={};v:close();eq(closed[1],keyboard)
        e.UIManager.close=close;e.UIManager._window_stack=nil
    end)
    test("account summary: signed-out guidance and signed-in ordered value rows",function()
        local v=e.AccountView.open()
        v.state={signedIn=false};v:paint()
        eq(#v.dialog.rows,2);eq(v.dialog.rows[1].text,"Sign in to your server")
        ok(v.dialog.rows[1].sub);eq(v.dialog.rows[2].text,"Until you sign in")
        v.state={signedIn=true,username="reader",server="https://fixture.example.test",sync=login("account"),opds=login("account")};v:paint()
        local names={"Signed in as","Your server","Connection","What BookSync set up","Sign in again…","Sign out","LOGINS","Sync login","OPDS login"}
        eq(#v.dialog.rows,#names)
        for i,name in ipairs(names) do eq(v.dialog.rows[i].text,name) end
        ok(v.dialog.rows[5].sub);ok(v.dialog.rows[6].sub);ok(v.dialog.rows[7].section)
        eq(v.dialog.rows[8].detail,"Set up by your account");ok(v.dialog.rows[8].callback)
        v.result={"Sync login: Found","OPDS login: Created"};v.page="result";v:paint()
        eq(v.dialog.modal,false);eq(v.dialog.h,nil)
        v.state={signedIn=false,sync={},opds={}};v.page="summary";v:paint()
        eq(#v.dialog.rows,2);eq(v.dialog.rows[1].text,"Sign in to your server");eq(v.dialog.rows[2].text,"Until you sign in")
        v:close()
    end)

end
