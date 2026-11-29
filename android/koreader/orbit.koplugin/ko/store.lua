-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Copyright (c) 2026 Fledgewing. Part of BookSync (see android/koreader/LICENSE).
-- Part of orbit.koplugin: loaded by main.lua into the plugin's shared environment, in the
-- order main.lua lists (docs/design/orbit-plugin.md "Module layout").

-- The offline cache's reads (docs/design/sqlite-cache.md "How KOReader reads"): orbit-cache/orbit.db,
-- which only Orbit Companion writes (CacheStore.kt). A list page is one primary-key range of
-- positions joined to the books they name, a detail one row by book id, anything else one row by
-- key, an offline search one scan of the books' short search text. Each read is one read
-- transaction (one snapshot) and decodes only the rows it returns: nothing here reads a whole file.
-- A busy or broken database is a miss, never an error on screen.
---------------------------------------------------------------------------------------------

Store = { ui_pid = Db.pid(), VERSION = 1, FILE = "orbit.db", memo = {}, memo_order = {} }

local lfs_ok,lfs=pcall(require,"libs/libkoreader-lfs")
function Store.defaultDirectory()
    if Store._dir then return Store._dir end
    local okd, DataStorage = pcall(require, "datastorage")
    local base = okd and DataStorage:getSettingsDir() or "."
    Store._dir = base .. "/orbit-cache"
    if lfs_ok then
        lfs.mkdir(Store._dir)
        lfs.mkdir(Store._dir .. "/events")
    end
    return Store._dir
end

-- Explicit open action only; never called from paint or background catalog work.
function Store.fileExists(path) return lfs_ok and lfs.attributes(path,"mode")=="file" end

function Store.readFile(path, max)
    local f = io.open(path, "rb")
    if not f then return nil end
    local s = f:read(max or "*a")
    f:close()
    return s
end

-- Atomic: a temp file renamed over the target.
function Store.writeFile(path, s)
    local tmp = path .. ".tmp" .. tostring(math.random(1, 1e9))
    local f = io.open(tmp, "wb")
    if not f then return false end
    local okw = f:write(s)
    f:close()
    if not okw then os.remove(tmp); return false end
    if not os.rename(tmp, path) then os.remove(tmp); return false end
    return true
end


Store.directory=Store.defaultDirectory
Store.directoryReady=function() return Store._dir~=nil end
Store.inChild=function() return false end
Store.now=os.time
function Store.dir() return Store.directory() end

function Store.path() return Store.dir() .. "/" .. Store.FILE end

local function txt(v) return Db.value(v) end
local function val(v)
    local s = Db.value(v)
    if type(s) ~= "string" then return nil end
    return Cache.decode(s)
end

-- The connection, when the file is there, of our schema and owned by owner.
function Store.conn(owner)
    local conn, err = Db.conn(Store.path())
    if not conn then return nil, err end
    local okv, v = pcall(Db.single, conn, "PRAGMA user_version")
    if not okv then return nil, v end
    if tonumber(Db.value(v)) ~= Store.VERSION then return nil, "version " .. tostring(Db.value(v)) end
    if owner then
        local oko, o = pcall(Store.meta, conn, "owner")
        if not oko then return nil, o end
        if o ~= owner then return nil, "another owner" end
    end
    return conn
end

-- Runs fn(conn) in one read transaction. -> fn's result, or nil (logged once per kind of failure).
local function within(owner, what, fn, user_surface)
    local while_reading = Db.pid() == Store.ui_pid and not Store.inChild() and reading and reading()
        and not (Library and Library.catalog_opening) and not user_surface
    if while_reading and not Store.directoryReady() then return nil end
    local memo_key = Store.path() .. "|" .. tostring(owner) .. "|" .. what
    local function contention(err) return Db.code(err) == "busy" or Db.code(err) == "locked" end
    local function fallback(err)
        if contention(err) then
            local m = Store.memo[memo_key]
            if m then return m[1], m[2] end
        end
    end
    -- No SQLite open/stat/PRAGMA/queries on the reading path, even on a miss.
    -- Several short busy waits in one event can still exceed the tap budget.
    -- Only a previously decoded result is safe here; refresh outside reading.
    if while_reading then
        local m = Store.memo[memo_key]
        if m then return m[1], m[2] end
        return nil
    end
    local conn, err = Store.conn(owner)
    if not conn then
        if err ~= "missing" and not contention(err) and Store.last_err ~= tostring(err) then log("store:", what, "not read:", tostring(err)) end
        Store.last_err = tostring(err)
        return fallback(err)
    end
    local okb, begin_err = pcall(Db.single, conn, "BEGIN")
    if not okb then
        -- A failed transaction cannot authorize an unguarded read. Retire any
        -- earlier incomplete native statement/transaction before the next paint.
        Db.close(Store.path())
        return fallback(begin_err)
    end
    local okf, r1, r2 = pcall(fn, conn)
    local ended, end_err = pcall(Db.single, conn, okf and "COMMIT" or "ROLLBACK")
    if not ended then
        pcall(Db.single,conn,"ROLLBACK")
        Db.close(Store.path())
        return fallback(end_err)
    end
    if not okf then
        if not contention(r1) then log("store:", what, "failed:", (tostring(r1):gsub("\n.*", ""))) end
        return fallback(r1)
    end
    Store.last_err = nil
    if r1 ~= nil then
        if not Store.memo[memo_key] then
            table.insert(Store.memo_order, memo_key)
            if #Store.memo_order > 64 then Store.memo[table.remove(Store.memo_order, 1)] = nil end
        end
        Store.memo[memo_key] = { r1, r2 }
    else Store.memo[memo_key] = nil end
    return r1, r2
end

-- Rows of a prepared query: { row, ... }, each { col1, col2, ... } as Lua values (blobs as strings).
local function rows(conn, sql, ...)
    local st = conn:prepare(sql)
    local args = { n = select("#", ...), ... }
    local okr, result = pcall(function()
        if args.n > 0 then st:bind(unpack(args, 1, args.n)) end
        local out, ncol = {}, st:_ncol()
        while true do
            local r = st:step()
            if not r then break end
            local row = {}
            for i = 1, ncol do row[i] = txt(r[i]) end
            table.insert(out, row)
        end
        return out
    end)
    st:close()
    if not okr then error(result, 0) end
    return result
end
Store.rows = rows
Store.within = within

-- Ready-to-draw 0.12 results: one row, size checked by SQLite before decoding.
-- Reuse the same owner/reading/busy gate as all existing cache reads.
function Store.library(owner, request, maxBytes, user_surface)
    maxBytes=math.min(maxBytes or 16384,16384)
    -- Device rows share this DB without claiming or reading the catalog's owner.
    local catalog_owner = owner ~= "device-local" and owner or nil
    return within(catalog_owner, "library:" .. request .. ":" .. maxBytes, function(conn)
        local r = rows(conn, "SELECT CASE WHEN length(body)<=? THEN body END FROM library_views WHERE owner=? AND request=?",
            maxBytes, owner, request)[1]
        local body = r and r[1]
        if type(body) == "string" then return Cache.decode(body), #body end
        if r then return nil end
        local args=Cache.decode(request)
        if type(args)~="table" or (args.op~="window" and args.op~="counts") then return nil end
        -- Layouts and preceding reads change the byte/row allowance, not the
        -- selection. Reuse one bounded saved page while its exact window refreshes.
        local count=args.op=="counts"
        if count then args.op="window";args.offset=0;args.projection=nil end
        local limit=tonumber(args.limit) or 24
        args.bytes="BOOKSYNC_BYTES";args.limit="BOOKSYNC_ROWS"
        local function pattern(a)
            return Cache.encode(a):gsub("!","!!"):gsub("%%","!%%"):gsub("_","!_")
                :gsub('"BOOKSYNC!_BYTES"',"%%"):gsub('"BOOKSYNC!_ROWS"',"%%")
        end
        local pattern1=pattern(args)
        -- Initial list entry and its filter sheet use the same default selection.
        local query=args.query or {}
        if FilterSheet then
            local normalized=FilterSheet.new{source=args.source,query=query}.query
            local defaults=FilterSheet.new{source=args.source}.query
            args.query=normalized
            pattern1=pattern(args)
            if Cache.encode(normalized)==Cache.encode(defaults) then args.query={} end
        end
        local found=rows(conn,"SELECT body,request FROM library_views WHERE owner=? AND (request LIKE ? ESCAPE '!' OR request LIKE ? ESCAPE '!') AND length(body)<=? ORDER BY at DESC LIMIT 1",
            owner,pattern1,pattern(args),maxBytes)[1]
        if not found then return nil end
        local saved=Cache.decode(found[2])
        if type(saved)~="table" then return nil end
        saved.bytes=args.bytes;saved.limit=args.limit
        if FilterSheet then
            saved.query=FilterSheet.new{source=saved.source,query=saved.query}.query
            args.query=FilterSheet.new{source=args.source,query=args.query}.query
        end
        -- LIKE is only an index candidate: never let wildcard/case matching
        -- substitute a different source, filter or offset.
        if Cache.encode(saved)~=Cache.encode(args) then return nil end
        local result=Cache.decode(found[1])
        if type(result)~="table" or not (result.freshness and result.freshness.saved) then return nil end
        if count then result={total=result.total,freshness=result.freshness,row_count=1}
        elseif result.items then
            while #result.items>limit do table.remove(result.items) end
            local offset=tonumber(args.offset) or 0
            result.next=result.total and offset+#result.items<result.total and offset+#result.items or nil
            result.row_count=#result.items
        end
        local bytes=#Cache.encode(result)
        if bytes>maxBytes then return nil end
        return result,bytes
    end,user_surface)
end

function Store.meta(conn, k)
    local r = rows(conn, "SELECT v FROM meta WHERE k = ?", k)[1]
    return r and r[1] or nil
end

-- The companion's last storage count: { totals = { used, kept, cache, cover, mirror_cover }, at } or nil.
function Store.storage(owner)
    return within(owner, "storage", function(conn)
        local v = Store.meta(conn, "storage")
        local t = v and Cache.decode(v)
        return type(t) == "table" and t or nil
    end)
end

-- "Save every cover for offline" keeps this cover file (the plugin's pruner asks per file).
function Store.coverKept(owner, name)
    return within(owner, "cover:" .. name, function(conn)
        return rows(conn, "SELECT 1 FROM cover_keep WHERE name = ?", name)[1] ~= nil
    end) == true
end
