-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Snapshot-only UI. Home owns widget reads; this user-opened screen owns one bounded read.
BatteryUI = {}
function BatteryUI.glyph(canvas,fraction,x,y,w,h)
    local u=HomeWidgets.ui()
    local glyph=u.Progress:new{width=w,height=h,percentage=fraction,radius=0,margin_h=0,margin_v=0,
        fillcolor=u.BB.COLOR_BLACK,bgcolor=u.BB.COLOR_WHITE}
    local nativePaint=glyph.paintTo
    function glyph:paintTo(bb,px,py)
        if not bb.paintBorder or w>h*4 then return nativePaint(self,bb,px,py) end
        local border=math.max(1,math.floor(h/12))
        local tip=math.max(2,math.floor(w/12))
        local body=w-tip-border
        bb:paintRect(px,py,w,h,u.BB.COLOR_WHITE)
        bb:paintBorder(px,py,body,h,border,u.BB.COLOR_BLACK,border*2,true)
        bb:paintRect(px+body,py+math.floor(h*.3),tip,math.max(1,math.floor(h*.4)),u.BB.COLOR_BLACK)
        local inset=border*2
        bb:paintRect(px+inset,py+inset,math.max(0,math.floor((body-inset*2)*math.max(0,math.min(1,fraction)))),
            math.max(0,h-inset*2),u.BB.COLOR_BLACK)
    end
    HomeWidgets.put(canvas,glyph,x,y)
end
function BatteryUI.widget(p,snapshot,dispatch,rect)
    local finish=Budgets.span("battery.widget",now_s,log)
    local data=snapshot.data
    if snapshot.state=="loading" then data={pending=true}
    elseif snapshot.state=="error" then data={error=snapshot.error or "Unavailable"} end
    local plan=BatteryWidgetPlan.widget(data,p.w,p.h)
    local nativeScale=Device.screen:scaleBySize(100)/100
    local scale=Device.screen.getWidth and math.min(nativeScale,math.max(1,Device.screen:getWidth()/702)) or nativeScale
    local s=function(n) return n*scale end
    local faceSize=function(n) return n*scale/nativeScale end
    local w,h=rect.w-2,rect.h-2
    local c=HomeWidgets.canvas(w,h)
    local u=HomeWidgets.ui()
    local boxes={}
    local function text(value,x,y,width,size,bold)
        local t=u.Text:new{text=tostring(value or "—"),face=u.Font:getFace("NotoSans-Regular.ttf",faceSize(size)),
            bold=bold,fgcolor=bold and u.BB.COLOR_BLACK or (u.BB.COLOR_GRAY_5 or u.BB.COLOR_DARK_GRAY),padding=0,max_width=nil}
        local bounds=t:getSize()
        local box={x=x,y=y,w=bounds.w,h=bounds.h,widget=t}
        local fits=bounds.w<=math.max(1,width) and x>=0 and y>=0 and x+bounds.w<=w-s(8) and y+bounds.h<=h-s(8)
        for _,other in ipairs(boxes) do
            if x<other.x+other.w+s(2) and other.x<x+bounds.w+s(2)
                and y<other.y+other.h+s(2) and other.y<y+bounds.h+s(2) then fits=false end
        end
        if not fits then t:free();return nil end
        boxes[#boxes+1]=box
        HomeWidgets.put(c,t,x,y)
        return y+bounds.h
    end
    local narrow=p.w==1
    local short=p.h==1
    -- Title remains the navigation target. Its measured bounds reserve the header;
    -- every other line keeps its type size and is admitted in priority order.
    local title=u.Button:new{text="Battery ›",width=w-s(32),height=s(50),padding=0,bordersize=0,
        text_font_size=faceSize(14),text_font_face="tfont",align="left",avoid_text_truncation=false,callback=function() dispatch("battery") end}
    HomeWidgets.put(c,title,s(16),s(2))
    local titleProbe=u.Text:new{text="Battery ›",face=u.Font:getFace("tfont",faceSize(14)),max_width=w-s(16)}
    local titleHeight=titleProbe:getSize().h
    titleProbe:free()
    local header=s(2)+(s(50)+titleHeight)/2+s(4)
    local splitX=math.floor(w*.37)
    local levelX=s(52)
    local levelProbe=u.Text:new{padding=0,text=plan.level,face=u.Font:getFace("tfont",faceSize(short and 20 or 28))}
    local levelWidth=levelProbe:getSize().w
    levelProbe:free()
    splitX=math.max(splitX,levelX+levelWidth+s(12))
    local levelY=header
    local levelBottom=text(plan.level,levelX,levelY,levelWidth,short and 20 or 28,true) or header
    BatteryUI.glyph(c,plan.level_fraction,s(12),levelY+math.max(0,(levelBottom-levelY-s(16))/2),s(32),s(16))
    local x=narrow and s(12) or splitX
    local y=narrow and levelBottom+s(12) or header
    local contentBottom=levelBottom
    -- Only the three primary estimates belong beside the charge level. Measured
    -- rows below them get rates/history if space remains; no 8-point fallback.
    for i=1,math.min(3,#plan.lines) do
        local bottom=text(plan.lines[i],x,y,w-x-s(12),i==1 and 13 or 12,i==1)
        if bottom then y=bottom+s(4);contentBottom=math.max(contentBottom,bottom) end
    end
    y=contentBottom+s(10)
    if not narrow and not short then
        local d=BatteryWidgetPlan.display(data)
        local rates={BatteryWidgetPlan.compact(d.reading_rate,"reading_rate"),BatteryWidgetPlan.compact(d.standby_rate,"standby_rate"),BatteryWidgetPlan.compact(d.used_week,"used_week")}
        local cw=(w-s(24))/3
        local bottom=y
        for i=1,3 do
            if rates[i] then
                -- These are companion-formatted display strings, only split into
                -- typographic runs here; no battery estimate/rate is calculated.
                local caption,value=rates[i]:match("^(.-) · (.+)$")
                if i==3 then value=rates[i]:match("^(.-) used this week$") or rates[i];caption="used this week" end
                if value then
                    local last=text(value,s(12)+(i-1)*cw,y,cw-s(8),p.w>=4 and 19 or 16,true)
                    if last then
                        last=text(caption,s(12)+(i-1)*cw,last+s(3),cw-s(8),12,false) or last
                        bottom=math.max(bottom,last)
                    end
                else
                    local last=text(rates[i],s(12)+(i-1)*cw,y,cw-s(8),12,false)
                    bottom=math.max(bottom,last or y)
                end
            end
        end
        y=bottom+s(8)
        if d.last_charge then
            local value=BatteryWidgetPlan.compact(d.last_charge,"last_charge")
            local last=text(value,s(34),y,w-s(46),11,false)
            if last then HomeWidgets.put(c,require("ui/widget/imagewidget"):new{file=SOURCE_DIR.."/ko/ui/icons/charge.svg",width=s(18),height=s(18),is_icon=true,alpha=true},s(12),y) end
        end
    end
    finish()
    local frame=u.Frame:new{padding=0,margin=0,bordersize=1,radius=s(16),color=u.BB.COLOR_DARK_GRAY,c};frame.stats_texts=boxes;return frame
end
function BatteryUI.create()
    local Input=require("ui/widget/container/inputcontainer")
    local Geom=require("ui/geometry")
    local Page=Input:extend{name="booksync_battery",covers_fullscreen=true}
    function Page:init()
        self.tab,self.page=1,1
        self.dimen=Geom:new{w=Device.screen:getWidth(),h=Device.screen:getHeight()}
        self.key_events={Close={{"Back"}}}
        self.changed=function(event)
            if event.kind=="library" and BatteryUI.active==self and topWidget()==self then
                self:rebuild();UIManager:setDirty(self,"ui")
            end
        end
        self.unsubscribe=Library.observe(self.changed)
        self:rebuild()
    end
    function Page:rebuild()
        local finish=Budgets.span("battery.render",now_s,log)
        if self.refresh then UIManager:unschedule(self.refresh); self.refresh=nil end
        local paint=Library.paint("battery")
        local result=paint:battery()
        self.metrics=paint:flush()
        local plan=BatteryWidgetPlan.page(result,self.tab,self.page)
        local K=CatalogUI.kit();local p=K.px
        local w,h=self.dimen.w,self.dimen.h
        local edge=p(25);local width=w-2*edge
        local c=K.canvas(w,h)
        local function rule(y,black)
            K.put(c,K.frame(K.canvas(width,p(1)),{w=width,h=p(1),background=black and K.black or K.light}),edge,y)
        end
        local function glyph(fraction,x,y,gw,gh)
            local g=K.progress{w=gw,h=gh,value=fraction}
            function g:paintTo(bb,gx,gy)
                local body=gw-p(7);local stroke=p(2)
                bb:paintRoundedRect(gx+p(1),gy+p(1),body,gh-p(2),K.black,math.floor(gh*.18))
                bb:paintRoundedRect(gx+p(1)+stroke,gy+p(1)+stroke,body-2*stroke,gh-p(2)-2*stroke,K.white,math.max(0,math.floor(gh*.18)-stroke))
                local iw=math.floor((body-p(5))*math.max(0,math.min(1,fraction or 0)))
                if iw>0 then bb:paintRoundedRect(gx+p(3.5),gy+p(3.5),iw,gh-p(7),K.black,math.min(math.floor(iw/2),math.floor(gh*.1))) end
                bb:paintRoundedRect(gx+body+p(1.5),gy+math.floor(gh*.3),p(4),math.floor(gh*.4),K.black,p(1))
            end
            K.put(c,g,x,y)
        end
        local function right(text,y,size)
            local label=K.text{text=text,w=width*.55,size=size or "small",bold=true}
            K.put(c,label,w-edge-label:getSize().w,y)
        end
        local back=K.canvas(p(88),p(58))
        K.put(back,require("ui/widget/imagewidget"):new{file=SOURCE_DIR.."/ko/ui/icons/settings-chevL.svg",width=p(18),height=p(18),is_icon=true,alpha=true},p(9),p(20))
        K.label(back,"Home",p(30),p(18),p(58),"small",{bold=true})
        K.put(c,K.hit(back,{w=p(88),h=p(58),text="Home",callback=function() self:onClose() end}),p(15),p(3))
        K.label(c,"Battery",p(111),p(6),w-p(135),"medium",{bold=true})
        K.label(c,plan.level.." · "..(plan.estimate or ""),p(111),p(31),w-p(135),"caption",{muted=true})
        K.put(c,K.frame(K.canvas(w,p(1)),{w=w,h=p(1),ink=true}),0,p(63))
        -- Continuous tabs match the approved Battery strip; hit regions still use the kit.
        local tabs=K.canvas(width,p(54))
        for i,title in ipairs(BatteryWidgetPlan.tabs) do
            local x=math.floor((i-1)*width/4);local tw=math.floor(i*width/4)-x
            local segment=K.canvas(tw,p(54))
            if i==self.tab then
                K.put(segment,K.frame(K.canvas(tw,p(54)),{w=tw,h=p(54),ink=true,radius=(i==1 or i==4) and p(12) or 0}),0,0)
                if i==1 or i==4 then
                    K.put(segment,K.frame(K.canvas(p(12),p(54)),{w=p(12),h=p(54),ink=true}),i==1 and tw-p(12) or 0,0)
                end
            end
            local label=K.text{text=title,w=tw-p(8),size="small",bold=true,ink=i==self.tab}
            K.put(segment,label,(tw-label:getSize().w)/2,(p(54)-label:getSize().h)/2)
            K.put(tabs,K.hit(segment,{w=tw,h=p(54),text=title,callback=function()
                self.tab,self.page=i,1;self:rebuild();UIManager:setDirty(self,"ui")
            end}),x,0)
            if i>1 then K.put(tabs,K.frame(K.canvas(p(1),p(54)),{w=p(1),h=p(54),ink=true}),x,0) end
        end
        K.put(c,K.frame(tabs,{w=width,h=p(54),border=p(1),radius=p(12),transparent=true}),edge,p(78))
        self.page=plan.page
        local y=p(143)
        local function section(title)
            K.label(c,title:upper(),edge,y,width,"caption",{bold=true});y=y+p(25)
        end
        local function row(r)
            local rh=p(48)
            local value=K.text{text=r.value,w=width*.55,size="small",bold=true}
            local available=width-value:getSize().w-p(12)
            K.label(c,r.title,edge,y+p(r.sub and 6 or 10),available,"small",{bold=true})
            if r.sub then K.label(c,r.sub,edge,y+p(28),width,"caption",{muted=true}) end
            K.put(c,value,w-edge-value:getSize().w,y+p(12))
            rule(y+rh);y=y+rh
        end
        if self.tab==1 then
            glyph((result.level or 0)/100,edge,y+p(27),p(96),p(48))
            K.label(c,plan.level,edge+p(116),y-p(4),width-p(116),52,{bold=true})
            K.label(c,plan.estimate,edge+p(116),y+p(62),width-p(116),"body",{bold=true})
            y=y+p(100)
        end
        if #plan.rows==0 then
            K.label(c,plan.empty,edge,y+p(12),width,"body",{bold=true})
        elseif self.tab==1 or self.tab==2 then
            local previous
            for _,r in ipairs(plan.rows) do
                if r.section~=previous then
                    y=y+p(previous and 18 or 3);section(r.section);previous=r.section
                end
                row(r)
            end
            if self.tab==2 then
                y=y+p(12)
                K.label(c,"± is one standard error. Reading uses measured screen-on time.",edge,y,width,"caption",{muted=true})
            end
        elseif self.tab==3 then
            local d=BatteryWidgetPlan.display(result)
            local hasPages,hasRefreshes=false,false
            for _,r in ipairs(d.daily or {}) do
                hasPages=hasPages or r.pages~=nil;hasRefreshes=hasRefreshes or r.refreshes~=nil
            end
            local dayW,screenW=p(108),p(74)
            local rightX=w-edge
            local refreshX=hasRefreshes and rightX-p(70) or nil
            if refreshX then rightX=refreshX-p(12) end
            local pagesX=hasPages and rightX-p(64) or nil
            if pagesX then rightX=pagesX-p(12) end
            local screenX=rightX-screenW
            local chartX=edge+dayW
            K.label(c,"Day",edge,y,dayW,"caption",{bold=true})
            K.label(c,"% used",chartX,y,screenX-chartX-p(12),"caption",{bold=true})
            K.label(c,"Screen on",screenX,y,screenW,"caption",{bold=true})
            if pagesX then K.label(c,"Pages",pagesX,y,p(64),"caption",{bold=true}) end
            if refreshX then K.label(c,"Refreshes",refreshX,y,p(70),"caption",{bold=true}) end
            y=y+p(25);rule(y,true)
            local graphW=math.min(p(150),screenX-chartX-p(96))
            for _,r in ipairs(plan.rows) do
                K.label(c,r.day,edge,y+p(26),dayW-p(8),"small",{bold=true})
                local barW=math.floor(graphW*math.max(0,math.min(1,r.graph_fraction or r.fraction or 0)))
                if barW>0 then K.put(c,K.frame(K.canvas(barW,p(12)),{w=barW,h=p(12),ink=true,radius=p(2)}),chartX,y+p(31)) end
                K.label(c,r.used,chartX+barW+p(8),y+p(26),p(48),"small",{bold=true})
                if r.charged then K.put(c,require("ui/widget/imagewidget"):new{file=SOURCE_DIR.."/ko/ui/icons/charge.svg",width=p(16),height=p(16),is_icon=true,alpha=true},chartX+barW+p(57),y+p(29)) end
                K.label(c,r.screen,screenX,y+p(26),screenW,"small")
                if pagesX then K.label(c,r.pages or "—",pagesX,y+p(26),p(64),"small") end
                if refreshX then K.label(c,r.refreshes or "—",refreshX,y+p(26),p(70),"small") end
                y=y+p(78);rule(y)
            end
        else
            section("Last "..#plan.rows.." charges")
            for _,r in ipairs(plan.rows) do
                glyph(r.to_fraction,edge,y+p(26),p(34),p(17))
                K.label(c,r.title,edge+p(48),y+p(15),width/2,"small",{bold=true})
                K.label(c,r.duration,edge+p(48),y+p(37),width/2,"caption",{muted=true})
                local bx=w-edge-p(120);local bw=p(70)
                K.label(c,r.from,bx-p(62),y+p(24),p(58),"small",{bold=true})
                local bar=K.canvas(bw,p(8))
                local from,to=math.floor(bw*r.from_fraction),math.floor(bw*r.to_fraction)
                if to>from then K.put(bar,K.frame(K.canvas(to-from,p(8)),{w=to-from,h=p(8),ink=true}),from,0) end
                K.put(c,K.frame(bar,{w=bw,h=p(8),border=p(1),radius=p(4)}),bx,y+p(31))
                right(r.to,y+p(24));y=y+p(70);rule(y)
            end
            local d=BatteryWidgetPlan.display(result)
            for _,r in ipairs(d.overview_details or {}) do
                if r.section=="Charging" then row(r) end
            end
        end
        if (self.tab==3 or self.tab==4) and #plan.rows>0 then
            K.pager(c,{w=w,h=h,offset=(self.page-1)*plan.limit,limit=plan.limit,total=plan.total,
                forwardEnabled=self.page<plan.pages,
                previous=function() self:turn(self.page-1) end,next=function() self:turn(self.page+1) end})
        end
        local old=self[1]
        self[1]=HomeWidgets.ui().Frame:new{padding=0,margin=0,bordersize=0,background=HomeWidgets.ui().BB.COLOR_WHITE,c}
        if old then old:free() end
        finish()
        -- Cold data may arrive after the page opens. Never reopen or steal reading focus.
        if result.pending and (self.attempts or 0)<5 then
            self.attempts=(self.attempts or 0)+1
            self.refresh=function()
                self.refresh=nil
                if UIManager:getTopmostVisibleWidget()==self then self:rebuild(); UIManager:setDirty(self,"ui") end
            end
            UIManager:scheduleIn(0.5,self.refresh)
        end
    end
    function Page:turn(page) self.page=page; self:rebuild(); UIManager:setDirty(self,"ui") end
    function Page:onCloseWidget()
        if self.unsubscribe then self.unsubscribe();self.unsubscribe=nil end
        self.changed=nil
        if BatteryUI.active==self then
            BatteryUI.active=nil
            Library.readingVisibilityChanged("battery-close")
            Library.flushReadingStats("battery-close")
        end
        if self.refresh then UIManager:unschedule(self.refresh); self.refresh=nil end
    end
    function Page:onClose() self:onCloseWidget(); UIManager:close(self); return true end
    return Page:new{}
end
function BatteryUI.show()
    local problem=Library.companion.workerProblem(_("for Battery"))
    if problem then
        UIManager:show(InfoMessage:new{text=problem}) -- gate: user action (Battery)
        return false
    end
    if BatteryUI.active then UIManager:close(BatteryUI.active) end
    BatteryUI.opening=true
    -- The user left the book for this page. Release the companion's work gate
    -- before asking for its refreshed battery projection, and close the current batch.
    Library.readingVisibilityChanged("battery")
    Library.flushReadingStats("battery")
    Library.retry()
    local ok,page=pcall(BatteryUI.create)
    BatteryUI.opening=nil
    if not ok then
        Library.readingVisibilityChanged("battery-error");Library.flushReadingStats("battery-error")
        error(page)
    end
    BatteryUI.active=page
    UIManager:show(page) -- gate: user action (Battery widget or Settings)
    return page
end
