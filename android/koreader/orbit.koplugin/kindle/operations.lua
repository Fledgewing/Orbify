-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Kindle basic support policy at the Library port. Never selects a server/route.
local P={}
local reads={}
for _,op in ipairs({'account.state','capabilities','window','book','library.summary','counts','sources','reader','progress','status','catalog.state','connector.root','connector.home','connector.catalog','local.light','device.clock','battery'}) do reads[op]=true end
local commands={}
for _,op in ipairs({'network.pair','network.status','login.save','login.remove','sync.read','sync.write','sync.activate','sync.capture','sync.override','sync.pull','sync.decide','sync.answer','sync.drain','sync.verify.next','sync.verify.result','catalog.window','catalog.control','catalog.action','downloads.start','device.sleep'}) do commands[op]=true end
local actions={}
for _,op in ipairs({'initialize','local.observe','download.prepare','download.start','download.status','download.resume','download.cancel','finish.download'}) do actions[op]=true end
function P.read(op) return reads[op]==true end
function P.command(op,args)
    return commands[op]==true and ((op~='login.save' and op~='login.remove') or args.kind=='sync') and (op~='catalog.action' or actions[args.action]==true)
        and (op~='catalog.control' or ({full=true,refresh=true,resume=true,stop=true})[args.action]==true)
end
function P.unsupported()
    return {error='unsupported',unavailable=true,pending=false,items={},row_count=1,
        freshness={saved=false},empty='Not available on this reader'}
end
function P.capabilities(caps)
    local out={};for k,v in pairs(caps or {}) do out[k]=v end
    for _,key in ipairs({'collections','readingStats','wantToRead','customFields','removeDownload','retainedFinishedYears','retainedSeriesNext','covers','reminders','readerHelpers'}) do out[key]=false end
    out.lists={read=false,save=false};out.series={read=false,downloadNext=false}
    out.status={read=true,write=false};out.ratings={read=false,write=false}
    out.stats={days=false,streak=false,hours=false,sessions=false,goal=false,finished=false,yearReview=false,activityDetails=false,celebrations=false}
    out.unsupportedSources={['want-to-read']=true,['series-next']=true,unopened=true,['pick-back-up']=true}
    out.widgets={}
    for _,id in ipairs({'lists','this-week','year-in-reading','when-you-read','reading-records','today','reading-streak','reading-goal','pages-read','monthly-reading','finish-forecast','next-stop','sync-controls','reader-toggles','dust','achievements','moon','glyph','word','buddy','highlight','yearago','recommended','discover'}) do out.widgets[id]=false end
    return out
end
return P
