-- A small JSON decoder for the tests (KOReader has its own; plain LuaJIT has none).
-- Enough for the recorded responses in shared/fixtures: objects, arrays, strings with
-- the common escapes, numbers, true/false/null (null becomes nil by default).
-- Optional typed mode retains object/array/null tags for layout round-trip tests.
local M = {}

local function skip(s, i)
    return s:find("[^ \t\r\n]", i) or #s + 1
end

local decode_value

local function decode_string(s, i)
    local out, j = {}, i + 1
    while true do
        local c = s:sub(j, j)
        if c == "" then error("unterminated string at " .. i) end
        if c == '"' then return table.concat(out), j + 1 end
        if c == "\\" then
            local e = s:sub(j + 1, j + 1)
            local map = { b = "\b", f = "\f", n = "\n", r = "\r", t = "\t", ['"'] = '"', ["\\"] = "\\", ["/"] = "/" }
            if e == "u" then
                local code = tonumber(s:sub(j + 2, j + 5), 16)
                out[#out + 1] = code < 128 and string.char(code) or "?"
                j = j + 6
            else
                out[#out + 1] = map[e] or error("bad escape at " .. j)
                j = j + 2
            end
        else
            out[#out + 1] = c
            j = j + 1
        end
    end
end

function decode_value(s, i, typed)
    i = skip(s, i)
    local c = s:sub(i, i)
    if c == "{" then
        local obj = typed and setmetatable({}, {__jsontype="object"}) or {}
        i = skip(s, i + 1)
        if s:sub(i, i) == "}" then return obj, i + 1 end
        while true do
            local key
            key, i = decode_string(s, skip(s, i))
            i = skip(s, i)
            assert(s:sub(i, i) == ":", "expected : at " .. i)
            obj[key], i = decode_value(s, i + 1, typed)
            i = skip(s, i)
            local d = s:sub(i, i)
            if d == "}" then return obj, i + 1 end
            assert(d == ",", "expected , at " .. i)
            i = i + 1
        end
    elseif c == "[" then
        local arr = typed and setmetatable({}, {__jsontype="array"}) or {}
        i = skip(s, i + 1)
        if s:sub(i, i) == "]" then return arr, i + 1 end
        while true do
            arr[#arr + 1], i = decode_value(s, i, typed)
            i = skip(s, i)
            local d = s:sub(i, i)
            if d == "]" then return arr, i + 1 end
            assert(d == ",", "expected , at " .. i)
            i = i + 1
        end
    elseif c == '"' then
        return decode_string(s, i)
    elseif s:sub(i, i + 3) == "true" then return true, i + 4
    elseif s:sub(i, i + 4) == "false" then return false, i + 5
    elseif s:sub(i, i + 3) == "null" then return typed and setmetatable({}, {__jsontype="null"}) or nil, i + 4
    end
    local num = s:match("^-?%d+%.?%d*[eE]?[-+]?%d*", i)
    if not num or num == "" then error("unexpected '" .. c .. "' at " .. i) end
    return tonumber(num), i + #num
end

function M.decode(s, typed)
    local v, pos = decode_value(s, 1, typed)
    if typed then assert(skip(s, pos) > #s, "trailing JSON") end
    return v
end

-- Reads a file under the repo's shared/fixtures/ (path relative to it).
function M.fixture(here, rel)
    local f = assert(io.open(here .. "/../../../shared/fixtures/" .. rel, "rb"))
    local text = f:read("*a")
    f:close()
    return M.decode(text)
end

-- A data-only writer for transport harnesses; empty objects retain dkjson tags.
function M.encode(value)
    local function encode(v,depth)
        assert(depth<40,"JSON nesting")
        local kind=type(v)
        if kind=="string" then
            return '"'..v:gsub('[%c"\\]',function(c)
                local escapes={['"']='\\"',['\\']='\\\\',['\n']='\\n',['\r']='\\r',['\t']='\\t'}
                return escapes[c] or string.format('\\u%04x',c:byte())
            end)..'"'
        end
        if kind=="nil" then return "null" end
        if kind=="boolean" then return tostring(v) end
        if kind=="number" then assert(v==v and math.abs(v)~=math.huge);return string.format("%.17g",v) end
        assert(kind=="table","JSON data only")
        local meta=getmetatable(v)
        if meta and meta.__jsontype=="null" then return "null" end
        local parts={}
        if v[1]~=nil or meta and meta.__jsontype=="array" then
            for _,item in ipairs(v) do parts[#parts+1]=encode(item,depth+1) end
            return "["..table.concat(parts,",").."]"
        end
        for key,item in pairs(v) do assert(type(key)=="string");parts[#parts+1]=encode(key,depth+1)..":"..encode(item,depth+1) end
        table.sort(parts)
        return "{"..table.concat(parts,",").."}"
    end
    return encode(value,0)
end

return M
