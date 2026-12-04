-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Real Linux fork/exec/EOF and parent-death checks, with a synthetic supervisor.
local ffi=require('ffi')
if ffi.os~='Linux' then print('SKIP Kindle Linux process integration (host is not Linux)');return end
local here=(arg[0]:match('^(.*)/') or '.')
local Process=dofile(here..'/../orbit.koplugin/kindle/process.lua')
ffi.cdef[[
int bs_test_chmod(const char *, unsigned int) __asm__("chmod");
int bs_test_kill(int, int) __asm__("kill");
int bs_test_usleep(unsigned int) __asm__("usleep");
]]
local scripts={};local ownedReader
local function exists(path) local f=io.open(path,'rb');if f then f:close();return true end;return false end
local function untilTrue(fn)
    for _=1,250 do if fn() then return end;ffi.C.bs_test_usleep(20000) end
    error('owned supervisor did not settle before its deadline')
end
local function script()
    local path=os.tmpname();scripts[#scripts+1]=path
    local f=assert(io.open(path,'wb'))
    f:write([[#!/bin/sh
trap ': > "$0.done"; exit 0' TERM INT HUP
: > "$0.started"
while IFS= read -r unused; do :; done
: > "$0.done"
]])
    f:close();assert(ffi.C.bs_test_chmod(path,448)==0) -- 0700
    return path
end
local ok,why=xpcall(function()
    local first=script();local p=assert(Process.start(first))
    untilTrue(function() return exists(first..'.started') end)
    assert(p:poll());p:stop();p:stop()
    untilTrue(function() return not p:poll() end)
    assert(exists(first..'.done'))
    local second=script()
    local reader=ffi.C.bs_fork();assert(reader>=0)
    if reader==0 then
        if not Process.start(second) then ffi.C.bs_exit(2) end
        while true do ffi.C.bs_test_usleep(20000) end
    end
    ownedReader=tonumber(reader)
    untilTrue(function() return exists(second..'.started') end)
    assert(ffi.C.bs_test_kill(ownedReader,9)==0)
    local status=ffi.new('int[1]');assert(ffi.C.bs_waitpid(ownedReader,status,0)==ownedReader);ownedReader=nil
    untilTrue(function() return exists(second..'.done') end)
end,debug.traceback)
if ownedReader then
    ffi.C.bs_test_kill(ownedReader,9);ffi.C.bs_waitpid(ownedReader,ffi.new('int[1]'),0)
end
for _,path in ipairs(scripts) do os.remove(path);os.remove(path..'.started');os.remove(path..'.done') end
assert(ok,why)
print('2 Kindle Linux process integration tests passed')
