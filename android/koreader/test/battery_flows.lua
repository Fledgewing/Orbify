-- SPDX-License-Identifier: AGPL-3.0-or-later
return function(test,eq,ok,E,W,withHost)
    local function click(node,label)
        if node.text==label and node.callback then node.callback(); return true end
        for _,child in ipairs(node) do if type(child)=='table' and click(child,label) then return true end end
        return false
    end
    local function model()
        local daily={}
        for i=1,14 do daily[i]={day='Day '..i,used='4%',screen='1 h',pages='212',refreshes='17 full',fraction=.04,graph_fraction=.5} end
        return {level=78,display={level='78%',estimate='≈ 2 d 6 h at your usual use',
            narrow_estimate='≈ 2 d 6 h · usual use',page_estimate='≈ 2 d 6 h left at your usual use',
            reading='19 h reading non-stop',standby='5 d standby only',
            overview_details={{section='How the estimate is made',title='Your usual use',value='screen on 25% of the time',sub='last 7 days'}},overview_details_count=1,
            rate_details={{section='Reading',title='All reading',value='4.1 ± 0.3 %/h'}},rate_details_count=1,daily=daily,daily_count=14,
            charge_details={{title='Sun 21:10',duration='2 h 20 m',from='12%',to='100%',from_fraction=.12,to_fraction=1}},charge_details_count=1}}
    end
    test('battery: every approved Home size reads one row in the host batch and opens the page',function()
        withHost(function(batches,reads)
            local read=E.LibraryAdapter.read
            E.LibraryAdapter.read=function(raw)
                if E.Cache.decode(raw).op=='battery' then return model(),2500 end
                return read(raw)
            end
            for _,size in ipairs(E.WidgetRegistry.battery.sizes['android-tablet']) do
                local layout=E.Layout.default()
                layout.pages={{id='battery',tab='Insights',placements={{instance='bat',widget='battery',version=1,
                    x=0,y=0,w=size[1],h=size[2],settings={}}}}}
                E.S.home_layout=layout
                local h=E.HomeHost.create(); E.HomeHost.active=h
                eq(#batches[#batches],2); eq(h.metrics.roundTrips,1); eq(h.metrics.spawns,0); eq(h.metrics.network,0)
                local request=E.Cache.decode(batches[#batches][2])
                eq(request.op,'battery'); eq(request.limit,1)
                ok(click(h,'Battery ›'),'registered battery renderer must succeed')
                local page=W.shown[#W.shown]
                eq(page.name,'booksync_battery'); eq(page.metrics.rows,1); eq(page.metrics.roundTrips,1)
                for _,control in ipairs(page[1][1]) do if control.callback then
                    ok(control.width>=50 and control.height>=50,'Battery touch minimum: '..control.text)
                    ok(control.overlap_offset[2]+control.height<=page.dimen.h,'Battery control in bounds')
                end end
                ok(click(page,'Rates'));eq(page.tab,2)
                ok(click(page,'Daily')); eq(page.tab,3)
                ok(click(page,'Next')); eq(page.page,2)
                ok(click(page,'Previous'));eq(page.page,1)
                ok(click(page,'Charges')); eq(page.tab,4)
                ok(click(page,'Next'));eq(page.page,1)
                local caption=false;local function find(w) if type(w)~='table' then return end;if w.text=='Page 1 of 1' then caption=true end;for _,v in ipairs(w) do find(v) end end;find(page);ok(caption)
                page:onClose(); eq(E.BatteryUI.active,nil); h:onCloseWidget()
            end
        end)
    end)
    test('battery: a ready old snapshot refreshes on publication without replacing the host listener',function()
        withHost(function()
            local value=model()
            value.display.page_estimate='Learning your usage'
            E.LibraryAdapter.read=function() return value,2500 end
            local page=E.BatteryUI.show()
            local changed=page.changed;ok(changed);ok(E.Library.observers[changed])
            local rebuild=page.rebuild;local paints=0
            page.rebuild=function(self) paints=paints+1;return rebuild(self) end
            local listener=E.Library.listener
            value=model();E.Library.changed({kind='library'})
            eq(paints,1);eq(E.Library.listener,listener)
            page:onClose();eq(E.Library.observers[changed],nil)
            changed({kind='library'});eq(paints,1)
        end)
    end)
    test('battery: opening over a book reports the paused foreground before requesting its snapshot',function()
        withHost(function()
            local live,wifi,signal,send=E.liveUI,E.Wifi.state,E.Library.readingVisibilityChanged,E.Stats.send
            local reported={}
            local success,err=pcall(function()
                E.liveUI=function() return {document={file='/books/fixture.epub'}} end
                E.Wifi.state=function() return {foreground=true} end
                E.Library.readingVisibilityChanged=function(reason) reported[#reported+1]={reason,E.reading()} end
                E.Stats.send=function(reason) reported[#reported+1]={reason..'-sample',E.reading()} end
                E.LibraryAdapter.read=function() return model(),2500 end
                local page=E.BatteryUI.show()
                eq(reported[1][1],'battery');eq(reported[1][2],false)
                eq(reported[2][1],'battery-sample');eq(reported[2][2],false)
                page:onClose();eq(reported[3][1],'battery-close');eq(reported[3][2],true)
            end)
            E.liveUI,E.Wifi.state,E.Library.readingVisibilityChanged,E.Stats.send=live,wifi,signal,send
            ok(success,err)
        end)
    end)
    test('battery: user-opened page lifts the book gate only while opening or visible',function()
        local live,top,state=E.liveUI,E.topWidget,E.Wifi.state
        local success,err=pcall(function()
            E.liveUI=function() return {document={}} end
            E.Wifi.state=function() return {foreground=true} end
            local page={}; local visible={}
            E.topWidget=function() return visible end
            E.BatteryUI.active=page
            eq(E.reading(),true)
            visible=page; eq(E.reading(),false)
            E.BatteryUI.active=nil; eq(E.reading(),true)
            E.BatteryUI.opening=true; eq(E.reading(),false)
            E.BatteryUI.opening=nil; eq(E.reading(),true)
        end)
        E.liveUI,E.topWidget,E.Wifi.state=live,top,state
        E.BatteryUI.active,E.BatteryUI.opening=nil,nil
        ok(success,err)
    end)
    test('battery: missing or mismatched companion stops the screen before reading',function()
        withHost(function(_,reads)
            E.Companion.workerProblem=function() return 'Update BookSync Companion' end
            eq(E.BatteryUI.show(),false); eq(#reads,0)
            eq(W.shown[#W.shown].text,'Update BookSync Companion')
        end)
    end)
    test('battery: cold and oversized snapshots remain bounded and late callbacks never reopen a page',function()
        withHost(function()
            E.LibraryAdapter.read=function() return nil end
            local card=E.HomeWidgets.renderers.battery({w=2,h=2},E.HomeHostPlan.snapshot({items={},pending=true}),function() end,{w=280,h=220})
            local loading=false
            for _,child in ipairs(card[1]) do if child.text=='Loading battery…' then loading=true end end
            ok(loading,'host loading state remains distinct from learning')
            local page=E.BatteryUI.show()
            eq(page.metrics.rows,0); eq(page.metrics.spawns,0); eq(page.metrics.network,0)
            eq(E.reading(),false); local refresh=page.refresh; ok(refresh)
            page:onClose(); eq(page.refresh,nil)
            local shown=#W.shown
            refresh(); eq(#W.shown,shown)
            E.LibraryAdapter.read=function() return model(),16385 end
            eq(pcall(E.BatteryUI.create),false)
            eq(E.Budgets.screens.battery.rows,1); eq(E.Budgets.widgets.battery.snapshotBytes,16384)
        end)
    end)
end
