-- SPDX-License-Identifier: AGPL-3.0-or-later
-- One bounded nonblocking socket operation per event-loop turn. No paints or IO fallback.
return function(C)
    local T = {}; T.__index = T
    function T.new(opts)
        assert(opts.product and opts.connect and opts.now and opts.schedule and opts.unschedule)
        return setmetatable({ opts = opts, id = C.zero }, T)
    end
    function T:request(command, body, token, done, expected_epoch)
        assert(C.commands[command] and command ~= 1)
        body, token = body or '', token or C.token_zero
        assert(command ~= 2 or (#body == 0 and token == C.token_zero))
        -- Capture is experimental only. Caller must persist the immutable body/token before send.
        assert(command ~= 3 or (#body >= 1 and #body <= 1024 and #token == 16 and token ~= C.token_zero))
        assert(command < 16 or token == C.token_zero)
        if self.active then return nil, 'busy' end
        local o = self.opts
        self.view = C.nextID(self.view or C.zero)
        local timeout = o.timeout or 5000
        assert(timeout > 0 and timeout <= 30000)
        local mutating = command == 3 or command == 16 or command == 20 or command == 22 or command == 32
        local a = { command = command, token = token, done = done, mutating = mutating,
            expires = o.now() + timeout, received = '', sent = 0, phase = 'hello', dispatched = false }
        self.active = a
        local function finish(err, result, known_rejection)
            if self.active ~= a then return end
            self.active = nil
            o.unschedule(a.tick)
            if a.socket then a.socket:close() end
            -- A missing ACK never acknowledges or removes caller-owned durable intent.
            a.out, a.received, body = nil, nil, nil
            done(err, result, err ~= nil and not known_rejection and a.dispatched and mutating, a.epoch)
        end
        local function prepare(cmd, payload, epoch, view, tok)
            self.id = C.nextID(self.id)
            a.header = { command = cmd, id = self.id, epoch = epoch, view = view,
                token = tok, deadline = C.uint(a.expires, 8) }
            a.out = C.frame(a.header, payload); a.sent = 0; a.received = ''; a.response = nil; a.written = false
        end
        local required = o.required or C.uint(3,8)
        prepare(1, C.hello(o.product, required), C.zero, C.zero, C.token_zero)
        a.finish = finish
        a.tick = function()
            if self.active ~= a then return end
            if o.now() >= a.expires then finish('timeout'); return end
            if not a.socket then
                local s = o.connect()
                if not s then finish('unavailable'); return end
                a.socket = s
            end
            if not a.connected then
                local ok, err = a.socket:connected()
                if err then finish('unavailable'); return end
                a.connected = ok
            elseif not a.written then
                local n, err = a.socket:write(a.out:sub(a.sent + 1))
                if err then finish('disconnected'); return end
                if n > 0 and a.phase == 'command' then a.dispatched = true end
                a.sent = a.sent + n
                if a.sent == #a.out then a.out = ''; a.sent = 0; a.written = true end
            else
                local target = a.response and (72 + a.response.length) or 72
                if #a.received < target then
                    local chunk, err = a.socket:read(math.min(4096, target - #a.received))
                    if err then finish('truncated'); return end
                    a.received = a.received .. chunk
                end
                if not a.response and #a.received == 72 then
                    a.response = C.header(a.received)
                    local h, sent = a.response, a.header
                    if not h or h.command ~= sent.command or h.id ~= sent.id or h.view ~= sent.view
                        or h.deadline ~= sent.deadline or h.token ~= sent.token
                        or (a.phase == 'command' and h.epoch ~= sent.epoch) then finish('protocol'); return end
                end
                if a.response and #a.received == 72 + a.response.length then
                    local h, payload = a.response, a.received:sub(73)
                    if h.result ~= 0 then
                        if #payload ~= 0 then finish('protocol'); return end
                        finish(h.result == 2 and 'version' or ('result_' .. h.result), nil, h.result ~= 7); return
                    end
                    if a.phase == 'hello' then
                        if h.epoch == C.zero or not C.checkHello(payload, o.product, required) then finish('version'); return end
                        a.epoch = h.epoch
                        if expected_epoch and h.epoch ~= expected_epoch then finish('stale'); return end
                        a.phase = 'command'
                        prepare(command, body, h.epoch, o.view or self.view, token)
                        body = nil
                    else
                        local sizes = { [2]=16, [3]=8, [16]=0, [17]=2, [20]=8, [21]=27, [22]=0 }
                        if sizes[command] and #payload ~= sizes[command] then finish('protocol'); return end
                        finish(nil, payload); return
                    end
                end
            end
            o.schedule(0.02, a.tick)
        end
        o.schedule(0, a.tick)
        return { cancel = function() finish('cancelled') end }
    end
    function T:cancel()
        if self.active then self.active.finish('cancelled') end
    end
    return T
end
