-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Fake byte-stream daemon; no device, network, filesystem or credentials.
local here = (arg[0]:match('^(.*)/') or '.')
local dir = here .. '/../orbit.koplugin'
local C = dofile(dir .. '/kindle/codec.lua')
local T = dofile(dir .. '/kindle/transport.lua')(C)
local count = 0
local function test(name, fn) fn(); count = count + 1; print('ok ' .. name) end
local epoch = '\255\254\253\252\251\250\249\248' -- >2^53, must round trip unchanged
local function world(mode)
    local w = { now = 1234, queue = {}, writes = {}, closed = 0, calls = 0 }
    local s = { incoming = '', outgoing = '' }
    function s:connected() return true end
    function s:close() w.closed = w.closed + 1 end
    function s:write(bytes)
        local n = math.min(#bytes, 7) -- short writes, including split header integers
        self.outgoing = self.outgoing .. bytes:sub(1,n)
        if #self.outgoing >= 72 then
            local len = C.number(self.outgoing:sub(9,12))
            if #self.outgoing == 72 + len then
                local req = self.outgoing; self.outgoing = ''
                w.writes[#w.writes+1] = req
                local cmd = C.number(req:sub(7,8))
                assert(req:sub(1,8) == 'BSIP\1\0' .. C.uint(cmd,2))
                assert(req:sub(13,16) == '\0\0\0\0')
                assert(req:sub(65,72) == string.rep('\0',8))
                assert(req:sub(25,32) == (cmd == 1 and C.zero or epoch))
                local body = cmd == 1 and C.hello('test-product', C.uint(3,8))
                    or cmd == 2 and C.uint(1,4) .. C.uint(16,4) .. C.uint(100,4) .. C.uint(4096,4)
                    or epoch
                local h = { command = cmd, flags = 1, id = req:sub(17,24), epoch = epoch,
                    view = req:sub(33,40), deadline = req:sub(41,48), token = req:sub(49,64) }
                if mode == 'version' then h.result = 2; body = '' end
                if mode == 'product' and cmd == 1 then body = C.hello('other-product', C.uint(3,8)) end
                if mode == 'capability' and cmd == 1 then body = C.hello('test-product', C.uint(1,8)) end
                if mode == 'bad_token' then h.token = string.rep('x',16) end
                if mode == 'deadline' then h.deadline = epoch end
                if mode == 'bad_flags' then h.flags = 0 end
                if mode == 'bad_result' then h.result = 9; body = '' end
                if mode == 'status_shape' and cmd == 2 then body = 'x' end
                if mode == 'id' then h.id = epoch end
                if mode == 'view' then h.view = epoch end
                if mode == 'epoch' and cmd ~= 1 then h.epoch = C.zero end
                self.incoming = C.frame(h, body)
                if mode == 'magic' then self.incoming = 'FAIL' .. self.incoming:sub(5) end
                if mode == 'wire_version' then self.incoming = self.incoming:sub(1,4) .. '\2\0' .. self.incoming:sub(7) end
                if mode == 'oversize' then self.incoming = self.incoming:sub(1,8) .. C.uint(4097,4) .. self.incoming:sub(13) end
                if mode == 'reserved' then self.incoming = self.incoming:sub(1,68) .. '\1\0\0\0' .. body end
                if mode == 'truncated' then self.incoming = self.incoming:sub(1,17) end
                if mode == 'truncated_body' then self.incoming = self.incoming:sub(1,75) end
                if mode == 'lost_ack' and cmd == 3 then self.incoming = '' end
            end
        end
        return n
    end
    function s:read(n)
        if mode == 'timeout' then return '' end
        if #self.incoming == 0 then return '', 'eof' end
        local chunk = self.incoming:sub(1, math.min(n,3))
        self.incoming = self.incoming:sub(#chunk+1)
        return chunk
    end
    local opts = {
        product = 'test-product', timeout = 3000, view = epoch,
        now = function() return w.now end,
        schedule = function(delay, fn) w.queue[#w.queue+1] = {fn = fn, at = w.now + delay*1000} end,
        unschedule = function(fn) for i = #w.queue,1,-1 do if w.queue[i].fn == fn then table.remove(w.queue,i) end end end,
        connect = function() if mode ~= 'absent' then return s end end,
    }
    w.transport = T.new(opts)
    function w:start(command)
        self.handle = self.transport:request(command or 2, command == 3 and 'immutable intent' or '',
            command == 3 and string.rep('\42',16) or nil,
            function(err, result, unknown) self.calls = self.calls+1; self.err=err; self.result=result; self.unknown=unknown end)
    end
    function w:step()
        local q = table.remove(self.queue,1)
        if q then self.now = q.at; q.fn() end
    end
    function w:drain() local n=0; while #self.queue > 0 do n=n+1; assert(n<1000); self:step() end end
    return w
end

test('u64 golden bytes and carry', function()
    assert(C.uint(0x12345678,8) == '\120\86\52\18\0\0\0\0')
    assert(C.nextID('\255\255\0\0\0\0\0\0') == '\0\0\1\0\0\0\0\0')
    assert(not pcall(C.number,epoch))
end)
test('fragmented handshake and status, exact epoch/view/id correlation', function()
    local w=world(); w:start(); w:drain(); assert(not w.err and #w.result==16 and w.calls==1 and w.closed==1)
    assert(#w.writes==2 and w.writes[1]:sub(17,24) ~= w.writes[2]:sub(17,24))
    w:start(); w:drain(); assert(w.calls==2 and #w.writes==4) -- reconnect and re-handshake every time
end)
for _, pair in ipairs{
    {'absent','unavailable'}, {'version','version'}, {'product','version'}, {'capability','version'},
    {'truncated','truncated'}, {'truncated_body','truncated'}, {'timeout','timeout'},
    {'magic','protocol'}, {'wire_version','protocol'}, {'bad_flags','protocol'}, {'bad_result','protocol'},
    {'bad_token','protocol'}, {'deadline','protocol'}, {'status_shape','protocol'}, {'oversize','protocol'}, {'reserved','protocol'}, {'id','protocol'}, {'view','protocol'}, {'epoch','protocol'},
} do
    test(pair[1], function() local w=world(pair[1]); w:start(); w:drain(); assert(w.err==pair[2], tostring(w.err)); assert(w.calls==1) end)
end
test('cancel before connect cancels timer and completes once', function()
    local w=world(); w:start(); w.handle.cancel(); w.handle.cancel(); w:drain()
    assert(w.calls==1 and w.err=='cancelled' and #w.writes==0)
end)
test('cancel partial read closes socket', function()
    local w=world(); w:start(); for _=1,20 do w:step() end; w.transport:cancel(); w:drain()
    assert(w.calls==1 and w.err=='cancelled' and w.closed==1)
end)
test('busy requests cannot interleave ordered intent', function()
    local w=world(); w:start(); local h,err=w.transport:request(2,'',nil,function() error('busy callback') end)
    assert(not h and err=='busy'); w:drain(); assert(w.calls==1)
end)
test('lost capture ACK retains immutable caller token and unknown outcome', function()
    local w=world('lost_ack'); w:start(3); w:drain()
    assert(w.err=='truncated' and w.unknown and w.writes[2]:sub(49,64)==string.rep('\42',16))
end)
test('native Linux socket module loads without a desktop fallback', function()
    local socket=dofile(dir .. '/kindle/socket.lua'); assert(socket.connect('relative/library.sock')==nil)
end)
test('Library envelope has a separate bounded ceiling; legacy frames keep 4 KiB', function()
    local h={command=32,id=C.uint(1,8),epoch=C.uint(2,8),view=C.zero,deadline=C.uint(100,8),token=C.token_zero,flags=1}
    local wire=C.frame(h,string.rep('x',131072))
    assert(C.header(wire:sub(1,72)).length==131072)
    assert(not pcall(C.frame,h,string.rep('x',131073)))
    h.command=2
    assert(not pcall(C.frame,h,string.rep('x',4097)))
end)
print(count .. ' Kindle transport tests passed')
