-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Private Library IPC v1. u64 identities stay opaque little-endian strings.
local C = { zero = string.rep('\0', 8), token_zero = string.rep('\0', 16),
    commands = { [1]=true, [2]=true, [3]=true, [16]=true, [17]=true, [18]=true, [19]=true, [20]=true, [21]=true, [22]=true, [32]=true } }
function C.uint(n, width)
    assert(type(n) == 'number' and n >= 0 and n == math.floor(n) and n <= 9007199254740991)
    local out = {}
    for i = 1, width do out[i] = string.char(n % 256); n = math.floor(n / 256) end
    assert(n == 0)
    return table.concat(out)
end
function C.number(s)
    assert(#s <= 4) -- Never decode a wire u64 into a double.
    local n = 0
    for i = #s, 1, -1 do n = n * 256 + s:byte(i) end
    return n
end
function C.nextID(s)
    local bytes = { s:byte(1, 8) }
    for i = 1, 8 do
        bytes[i] = (bytes[i] + 1) % 256
        if bytes[i] ~= 0 then return string.char(unpack(bytes)) end
    end
    error('request ID exhausted')
end
function C.frame(h, body)
    body = body or ''
    assert(#body <= (h.command == 32 and 131072 or 4096) and h.id ~= C.zero and #h.id == 8)
    assert(#h.epoch == 8 and #h.view == 8 and #h.deadline == 8 and #h.token == 16)
    return 'BSIP' .. C.uint(1, 2) .. C.uint(h.command, 2) .. C.uint(#body, 4)
        .. C.uint(h.flags or 0, 4) .. h.id .. h.epoch .. h.view .. h.deadline .. h.token
        .. C.uint(h.result or 0, 4) .. C.uint(0, 4) .. body
end
function C.header(s)
    if #s ~= 72 or s:sub(1,4) ~= 'BSIP' or C.number(s:sub(5,6)) ~= 1 then return nil end
    local h = { command = C.number(s:sub(7,8)), length = C.number(s:sub(9,12)),
        flags = C.number(s:sub(13,16)), id = s:sub(17,24), epoch = s:sub(25,32),
        view = s:sub(33,40), deadline = s:sub(41,48), token = s:sub(49,64),
        result = C.number(s:sub(65,68)) }
    if not C.commands[h.command] or h.length > (h.command == 32 and 131072 or 4096) or h.flags ~= 1
        or h.id == C.zero or h.result > 8 or s:sub(69,72) ~= '\0\0\0\0' then return nil end
    return h
end
function C.hello(product, mask)
    assert(#product >= 1 and #product <= 64 and not product:find('\0', 1, true) and #mask == 8)
    return C.uint(#product, 2) .. product .. mask
end
function C.checkHello(body, product, required)
    if #body < 11 then return false end
    local n = C.number(body:sub(1,2))
    if n < 1 or n > 64 or #body ~= 2 + n + 8 or body:sub(3,2+n) ~= product then return false end
    local mask = body:sub(3+n)
    local bit = require('bit')
    for i = 1,8 do if bit.band(mask:byte(i), required:byte(i)) ~= required:byte(i) then return false end end
    return true
end
function C.decimal(bytes)
    assert(#bytes == 8)
    local digits = {0}
    for i = 8,1,-1 do
        local carry = bytes:byte(i)
        for j = 1,#digits do
            local n = digits[j] * 256 + carry
            digits[j], carry = n % 10, math.floor(n / 10)
        end
        while carry > 0 do digits[#digits+1], carry = carry % 10, math.floor(carry / 10) end
    end
    local out = {}
    for i = #digits,1,-1 do out[#out+1] = tostring(digits[i]) end
    return table.concat(out)
end
return C
