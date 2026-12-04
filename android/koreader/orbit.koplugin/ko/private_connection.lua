-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Explicit Kindle setup page; only Library owns connection work and state.
PrivateConnectionView={}
function PrivateConnectionView.open()
    if not Library.privateConnection then return end
    if PrivateConnectionView.active then PrivateConnectionView.active:close() end
    local v=setmetatable({alive=true},{__index=PrivateConnectionView})
    PrivateConnectionView.active=v
    v.page=SettingsView.open('Private connection',function()
        local s=Library.privateConnection()
        return {{text=s.label,enabled=false},{text=s.message,enabled=false,multiline=true},
            {text='Connect',enabled=s.wifi and not s.problem and not s.connected,callback=function() v.session.connect() end}}
    end,'private-connection',function() v:close() end)
    v.session=Library.privateConnectionSession(function(url)
        local top=UIManager:getTopmostVisibleWidget()
        if not v.alive or not Library.isForeground() or (top~=v.page.dialog and (not v.qr or top~=v.qr)) then
            url=nil;v:close();return
        end
        local status=Library.privateConnection()
        if not status.wifi or status.problem then url=nil end
        if v.qr and (status.connected or not status.wifi or status.problem) then v:clearQR() end
        if url then
            v:clearQR()
            local QRMessage=require('ui/widget/qrmessage')
            local qr=QRMessage:new{text=url,width=Device.screen:getWidth(),height=Device.screen:getHeight(),timeout=120}
            local image=qr[1] and qr[1][1] and qr[1][1][1]
            if image then
                -- Keep the source QR bitmap owned here. Native close events
                -- visit children before parents; cleanup must be idempotent.
                image.image_disposable=false
                if image._bb==image.image then image._bb_disposable=false end
                image.onCloseWidget=function(widget)
                    widget.text=nil
                    local buffer=widget.image
                    if widget.free then widget:free() end
                    widget.image=nil
                    if buffer and buffer.free then buffer:free() end
                end
            end
            url=nil;v.qr=qr
            local nativeClose=qr.onCloseWidget
            qr.onCloseWidget=function(widget)
                widget.text=nil
                local image=widget[1] and widget[1][1] and widget[1][1][1]
                if image and image.onCloseWidget then image:onCloseWidget() end
                v.qr=nil;v.session.dismiss()
                if nativeClose then nativeClose(widget) end
            end
            UIManager:show(qr) -- gate: explicit user pairing; still-visible initiating settings page
        elseif not v.qr then v.page:paint() end
    end)
    v.session.refresh();return v
end
function PrivateConnectionView:clearQR()
    if self.qr then
        local qr=self.qr;self.qr=nil
        qr.text=nil;UIManager:close(qr)
    end
end
function PrivateConnectionView:close()
    if not self.alive then return end
    self.alive=false
    if self.session then self.session.close() end
    self:clearQR()
    if self.page and self.page.alive then self.page:close() end
    if PrivateConnectionView.active==self then PrivateConnectionView.active=nil end
end
