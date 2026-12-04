-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Linux/Kindle private Unix socket. No TCP, DNS, subprocess, or blocking operation.
local ffi = require('ffi')
if ffi.os ~= 'Linux' then return { connect = function() return nil end } end
-- Prefixed aliases avoid conflicting with KOReader's existing FFI declarations.
ffi.cdef[[
int bs_socket(int, int, int) __asm__("socket");
int bs_connect(int, const void *, unsigned int) __asm__("connect");
int bs_getsockopt(int, int, int, void *, unsigned int *) __asm__("getsockopt");
long bs_send(int, const void *, unsigned long, int) __asm__("send");
long bs_recv(int, void *, unsigned long, int) __asm__("recv");
int bs_close(int) __asm__("close");
unsigned int bs_geteuid(void) __asm__("geteuid");
struct bs_sockaddr_un { unsigned short family; char path[108]; };
struct bs_ucred { int pid; unsigned int uid; unsigned int gid; };
]]
local S = {}; S.__index = S
local function again() local n = ffi.errno(); return n == 11 or n == 4 end
function S.connect(path)
    if type(path) ~= 'string' or path:sub(1,1) ~= '/' or #path > 107 or path:find('\0',1,true)
        or not path:match('/library%.sock$') then return nil end
    -- SOCK_NONBLOCK | SOCK_CLOEXEC atomically: no descriptor leak during fork/exec.
    local fd = ffi.C.bs_socket(1, 1 + 2048 + 524288, 0)
    if fd < 0 then return nil end
    local addr = ffi.new('struct bs_sockaddr_un'); addr.family = 1
    ffi.copy(addr.path, path)
    local rc = ffi.C.bs_connect(fd, addr, 2 + #path + 1)
    if rc ~= 0 and ffi.errno() ~= 115 then ffi.C.bs_close(fd); return nil end
    return setmetatable({fd = fd}, S)
end
function S:connected()
    local err, len = ffi.new('int[1]'), ffi.new('unsigned int[1]', ffi.sizeof('int'))
    if ffi.C.bs_getsockopt(self.fd, 1, 4, err, len) ~= 0 then return false, 'socket' end
    if err[0] == 115 then return false end
    if err[0] ~= 0 then return false, 'socket' end
    local cred = ffi.new('struct bs_ucred'); len[0] = ffi.sizeof(cred)
    if ffi.C.bs_getsockopt(self.fd, 1, 17, cred, len) ~= 0 or len[0] ~= ffi.sizeof(cred)
        or cred.uid ~= ffi.C.bs_geteuid() then return false, 'peer' end
    return true
end
function S:write(s)
    local n = tonumber(ffi.C.bs_send(self.fd, s, #s, 16384)) -- MSG_NOSIGNAL
    if n < 0 then if again() then return 0 end; return 0, 'socket' end
    return n
end
function S:read(n)
    assert(n > 0 and n <= 4096)
    local buf = ffi.new('char[?]', n)
    local got = tonumber(ffi.C.bs_recv(self.fd, buf, n, 0))
    if got < 0 then if again() then return '' end; return '', 'socket' end
    if got == 0 then return '', 'eof' end
    return ffi.string(buf, got)
end
function S:close()
    if self.fd then ffi.C.bs_close(self.fd); self.fd = nil end
end
return S
