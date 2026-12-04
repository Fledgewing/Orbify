-- SPDX-License-Identifier: AGPL-3.0-or-later
-- One owned supervisor child per reader process. EOF ends its lifetime even on
-- SIGKILL/crash. No shell interpolation, PID files, process-name kills or waits.
local ffi=require('ffi')
if ffi.os~='Linux' then return {start=function() return nil end} end
ffi.cdef[[
int bs_pipe2(int [2], int) __asm__("pipe2");
int bs_proc_getpid(void) __asm__("getpid");
int bs_proc_getppid(void) __asm__("getppid");
int bs_prctl(int, unsigned long, unsigned long, unsigned long, unsigned long) __asm__("prctl");
int bs_fcntl(int, int, ...) __asm__("fcntl");
int bs_fork(void) __asm__("fork");
int bs_dup2(int, int) __asm__("dup2");
int bs_execv(const char *, char *const []) __asm__("execv");
int bs_open(const char *, int, ...) __asm__("open");
int bs_proc_close(int) __asm__("close");
int bs_proc_kill(int, int) __asm__("kill");
int bs_waitpid(int, int *, int) __asm__("waitpid");
void bs_exit(int) __asm__("_exit");
]]
local P={};P.__index=P
function P.start(script)
    if type(script)~='string' or #script>4096 or script:find('\0',1,true) then return nil end
    -- Resolve optional/new libc symbols before fork. A rejected old runtime must
    -- never unwind a child back into the reader's Lua startup.
    local ok,c=pcall(function() return {pipe2=ffi.C.bs_pipe2,fork=ffi.C.bs_fork,
        getpid=ffi.C.bs_proc_getpid,getppid=ffi.C.bs_proc_getppid,prctl=ffi.C.bs_prctl,
        close=ffi.C.bs_proc_close,dup2=ffi.C.bs_dup2,fcntl=ffi.C.bs_fcntl,
        open=ffi.C.bs_open,execv=ffi.C.bs_execv,exit=ffi.C.bs_exit} end)
    if not ok then return nil end
    local pipe=ffi.new('int[2]')
    if c.pipe2(pipe,524288)~=0 then return nil end -- O_CLOEXEC
    local argv=ffi.new('char *[2]')
    local path=ffi.new('char[?]',#script+1,script);argv[0]=path
    local fdflags=ffi.cast("int",0)
    local parent=c.getpid()
    local pid=c.fork()
    if pid==0 then
        -- Also stop on parent death when an unrelated reader subprocess inherited
        -- a copy of the lifetime pipe. Verify the fork/prctl race before exec.
        if c.prctl(1,15,0,0,0)~=0 or c.getppid()~=parent then c.exit(126) end
        c.close(pipe[1])
        if c.dup2(pipe[0],0)<0 or c.fcntl(0,2,fdflags)<0 then c.exit(126) end
        if pipe[0]~=0 then c.close(pipe[0]) end
        local null=c.open('/dev/null',1)
        if null<0 or c.dup2(null,1)<0 or c.dup2(null,2)<0 then c.exit(126) end
        if null>2 then c.close(null) end
        c.execv(path,argv)
        c.exit(127)
    end
    ffi.C.bs_proc_close(pipe[0])
    if pid<0 then ffi.C.bs_proc_close(pipe[1]);return nil end
    return setmetatable({pid=tonumber(pid),writer=tonumber(pipe[1])},P)
end
function P:poll()
    if not self.pid then return false end
    local status=ffi.new('int[1]')
    local result=ffi.C.bs_waitpid(self.pid,status,1) -- WNOHANG, never a UI wait
    if result==self.pid or result<0 and ffi.errno()==10 then
        self.pid=nil
        if self.writer then ffi.C.bs_proc_close(self.writer);self.writer=nil end
        return false
    end
    return true
end
function P:stop()
    if self.writer then ffi.C.bs_proc_close(self.writer);self.writer=nil end
    if self:poll() and not self.stopping then
        -- The child remains ours until this object's waitpid reaps it. TERM
        -- covers copied writer FDs during an explicit plugin stop as well.
        self.stopping=true;ffi.C.bs_proc_kill(self.pid,15)
    end
end
return P
