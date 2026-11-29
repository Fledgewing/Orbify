-- Real plugin connection and statement handling, in a process separate from AndroidSql.
local root, dbroot = arg[1], arg[2]
dofile(root .. '/android/koreader/test/sqlite_shim.lua')
OC = { dir = function() return dbroot end }
now_s = os.clock
log = function() error('cache contention must be silent') end
reading = function() return false end
dofile(root .. '/android/koreader/orbit.koplugin/ko/db.lua')
dofile(root .. '/android/koreader/orbit.koplugin/ko/store.lua')
Store.directory = function() return dbroot end
local conn = assert(Store.conn())
local function answer(s) io.write(s .. '\n'); io.flush() end
for cmd in io.lines() do
    if cmd == 'hold' then
        conn:exec('BEGIN')
        assert(Store.rows(conn, 'SELECT name FROM cover_keep')[1][1] == 'old')
        answer('held')
    elseif cmd == 'release' then
        conn:exec('COMMIT')
        answer('released')
    elseif cmd == 'read' then
        assert(Store.coverKept(nil, 'new'))
        local open = Db.conn
        Db.conn = function() return nil, 'ljsqlite3[busy] database is locked' end
        assert(Store.coverKept(nil, 'new')) -- memo, silently
        assert(not Store.coverKept(nil, 'not-saved')) -- cold miss, silently
        Db.conn = open
        -- Failed bind/step must close the statement too, without waiting for GC.
        assert(not pcall(Store.rows, conn, 'SELECT name FROM cover_keep WHERE name=?', {}))
        answer('read')
    else error('unknown reader command') end
end
Db.close(Store.path())
