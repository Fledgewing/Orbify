// SPDX-License-Identifier: GPL-3.0-or-later
#if __has_include(<CrossInkTailnetCuts.h>)
#include <CrossInkTailnetCuts.h>
#define ORBIFY_BULK_AVAILABLE CROSSINK_TAILNET_ORBIFY_MIRROR
#else
#define ORBIFY_BULK_AVAILABLE 1
#endif
#if ORBIFY_BULK_AVAILABLE
#include "BulkCatalog.h"
#include "CatalogWindow.h"
#include "BulkRefresh.h"
#include "CatalogCache.h"
#include "OfflineSearch.h"
#include <cctype>
#include <cstddef>
#include <cstring>
#include <cstdlib>
#include <map>
#include <set>

namespace orbify::bulk {
void project(JsonVariantConst value,JsonVariantConst filter,JsonVariant out) {
  if(filter==true||value.isNull()){out.set(value);return;}
  if(filter.is<JsonObjectConst>()) {
    auto object=out.to<JsonObject>();
    for(JsonPairConst field:filter.as<JsonObjectConst>()) {
      if(field.value()==false||field.value().isNull())continue;
      project(value[field.key()],field.value(),object[field.key()].to<JsonVariant>());
    }
  } else if(filter.is<JsonArrayConst>()) {
    auto array=out.to<JsonArray>();
    for(JsonVariantConst item:value.as<JsonArrayConst>())project(item,filter[0],array.add<JsonVariant>());
  }
}

#if !defined(CROSSINK_TAILNET_TLS_PSRAM) || CROSSINK_TAILNET_TLS_PSRAM
namespace {
void sortManifest(ManifestIndex& index) {
  std::qsort(index.data(),index.size(),sizeof(ManifestEntry),[](const void* lhs,const void* rhs){
    const auto a=static_cast<const ManifestEntry*>(lhs)->id;
    const auto b=static_cast<const ManifestEntry*>(rhs)->id;
    return a<b?-1:a>b?1:0;
  });
}

struct DefaultArena final : ArduinoJson::Allocator {
  void* allocate(size_t n) override {return std::malloc(n);}
  void deallocate(void* p) override {std::free(p);}
  void* reallocate(void* p,size_t n) override {return std::realloc(p,n);}
};
DefaultArena defaultArena;
const std::string BASE = "/plugin/catalog";
std::string leaf(int64_t id) {return std::to_string(static_cast<uint64_t>(id)&255)+"/"+std::to_string(id);}
std::string text(JsonVariantConst v) { return v.is<const char*>() ? v.as<std::string>() : v.isNull() ? "" : v.as<std::string>(); }
std::map<std::string,std::string> query(const std::string& url) {
  std::map<std::string,std::string> out;
  auto start = url.find('?');
  if(start == std::string::npos) return out;
  auto decode=[](const std::string& s) {
    std::string out;
    for(size_t i=0;i<s.size();++i) {
      if(s[i]=='%' && i+2<s.size() && std::isxdigit(s[i+1]) && std::isxdigit(s[i+2])) {
        out += static_cast<char>(strtoul(s.substr(i+1,2).c_str(),nullptr,16)); i+=2;
      } else out += s[i]=='+' ? ' ' : s[i];
    }
    return out;
  };
  while(++start < url.size()) {
    const auto end=url.find('&',start); const auto pair=url.substr(start,end-start); const auto eq=pair.find('=');
    out[decode(pair.substr(0,eq))]=eq==std::string::npos?"":decode(pair.substr(eq+1));
    if(end==std::string::npos) break;
    start=end;
  }
  return out;
}
std::string direction(const std::string& sort) { return sort=="recently_added" || sort=="recently_read" || sort=="recently_updated" ? "desc" : "asc"; }
}
std::string encode(const std::string& value) {
  constexpr char hex[]="0123456789ABCDEF"; std::string out;
  for(unsigned char c:value) {
    if(std::isalnum(c)||c=='-'||c=='_'||c=='.'||c=='~') out+=c;
    else {out+='%';out+=hex[c>>4];out+=hex[c&15];}
  }
  return out;
}
namespace {
struct SeriesKey {
  int64_t id; bool missing; double major, minor;
  std::string index; size_t title;
};
bool seriesLess(const SeriesKey& a,const SeriesKey& b,bool desc) {
  if(a.missing!=b.missing)return !a.missing;
  if(a.major!=b.major)return desc?a.major>b.major:a.major<b.major;
  if(a.minor!=b.minor)return desc?a.minor>b.minor:a.minor<b.minor;
  if(a.index!=b.index)return desc?a.index>b.index:a.index<b.index;
  return a.title!=b.title?a.title<b.title:a.id<b.id;
}
SeriesKey seriesKey(int64_t id,JsonVariantConst row,size_t title) {
  const std::string ix=text(row["seriesIndex"]);const auto dot=ix.find('.');
  return {id,row["seriesIndex"].isNull(),strtod(ix.substr(0,dot).c_str(),nullptr),dot==std::string::npos?-1:strtod(ix.substr(dot+1).c_str(),nullptr),ix,title};
}
}
namespace {struct Batch {Files& fs;bool owned,ready,done=false;Batch(Files& f,bool own=true):fs(f),owned(own),ready(!own||f.beginBatch()){}~Batch(){if(owned&&!done)fs.abortBatch();}bool commit(){done=!owned||fs.endBatch();return done;}};}
namespace {
// Index arrays and name markers are small logical records. Publishing each separately made
// thousands of physical FAT transactions, even with bounded directories.
struct IndexBatch {
  Files& fs;bool active=false;size_t bytes=0,records=0;
  explicit IndexBatch(Files& f):fs(f){}
  ~IndexBatch(){if(active)fs.abortBatch();}
  bool flush(){
    if(!active)return true;
    const bool ok=fs.endBatch();if(!ok)fs.abortBatch();
    active=false;bytes=records=0;return ok;
  }
  bool add(size_t n){
    constexpr size_t limit=256*1024;
    if(active&&(records>=256||bytes>=limit||n>limit-bytes)&&!flush())return false;
    if(!active){if(!fs.beginBatch())return false;active=true;}
    bytes+=n;++records;return true;
  }
};
}

Catalog::Catalog(Files& files, ArduinoJson::Allocator* a):fs(files),arena(a?a:&defaultArena),ids(IndexAllocator<int64_t>(a?a:&defaultArena)),
 manifestIndex(IndexAllocator<ManifestEntry>(a?a:&defaultArena)),previousIndex(IndexAllocator<ManifestEntry>(a?a:&defaultArena)),hydratedIds(IndexAllocator<int64_t>(a?a:&defaultArena)),hydrated(IndexAllocator<uint8_t>(a?a:&defaultArena)),manifestReadCache(IndexAllocator<uint8_t>(a?a:&defaultArena)),collected(IndexLess(),IndexAllocator<std::pair<const MemberKey,Ids>>(a?a:&defaultArena)) {}
std::string Catalog::root(const std::string& gen) const {return "bulk/"+(gen.empty()?generation:gen)+"/";}
// Keep encoded-key path construction shared on flash-constrained readers.
[[gnu::noinline]] std::string Catalog::keyPath(const char* directory,const std::string& key,const std::string& gen) const {
  auto path=root(gen);path+=directory;path+='/';path+=encode(key);return path;
}
std::string Catalog::record(int64_t id,const std::string& gen) const {return root(gen)+"books/"+leaf(id)+".json";}
std::string Catalog::sectionRowPath(const char* section,size_t pos) const {
  auto path=root();path+="sections/";path+=section;path+='/';path+=std::to_string(pos);return path;
}
bool Catalog::save(const std::string& path,JsonVariantConst value) {return !indexMemoryFailed&&fs.writeJson(path,value);}
bool Catalog::load(const std::string& path,JsonDocument& out) {return !indexMemoryFailed&&fs.readJson(path,out);}
bool Catalog::readIds(const std::string& path,Ids& out) {
  if(!fs.exists(path)||fs.size(path)%sizeof(int64_t))return false;
  if(!fs.room(fs.size(path))){error="memory";return memoryFailure();}
  if(!out.resize(fs.size(path)/sizeof(int64_t)))return false;if(!fs.readIds(path,out.data(),out.size()*sizeof(int64_t)))return false;if(!out.empty()&&out.front()<0)out.erase(out.begin());return true;
}
bool Catalog::writeIds(const std::string& path,const Ids& values) {
  if(indexMemoryFailed||!values.good())return false;
  return fs.writeBytes(path,values.data(),values.size()*sizeof(int64_t));
}
bool Catalog::loadHydrated() {
  if(!hydrated.assign(ids.size(),0))return false;
  hydratedIds.clear();hydratedChunks=0;
  auto restore=[&](const Ids& saved){for(auto id:saved){
    const auto at=std::lower_bound(ids.begin(),ids.end(),id);
    if(at!=ids.end()&&*at==id&&!hydrated[at-ids.begin()]){
      hydrated[at-ids.begin()]=1;if(!hydratedIds.push_back(id))return false;
    }
  }return true;};
  Ids saved{IndexAllocator<int64_t>(arena)};
  // Installed 0.11 checkpoints remain readable; new pages append to that base.
  if(fs.exists(root()+"rich.ids")&&(!readIds(root()+"rich.ids",saved)||!restore(saved)))return false;
  std::string count;
  if(fs.exists(root()+"rich.count")) {
    if(!fs.read(root()+"rich.count",count))return false;
    char* end=nullptr;hydratedChunks=strtoull(count.c_str(),&end,10);
    if(end==count.c_str()||*end||hydratedChunks>ids.size())return false;
  }
  for(size_t n=0;n<hydratedChunks;++n)
    if(!readIds(root()+"rich.pages/"+std::to_string(n),saved)||!restore(saved))return false;
  return true;
}
bool Catalog::saveHydrated(size_t before) {
  if(hydratedIds.size()==before)return true;
  if(!fs.writeBytes(root()+"rich.pages/"+std::to_string(hydratedChunks),
       hydratedIds.data()+before,(hydratedIds.size()-before)*sizeof(int64_t)))return false;
  return fs.write(root()+"rich.count",std::to_string(++hydratedChunks));
}
bool Catalog::manifestBook(int64_t id,JsonDocument& out,const std::string& gen) {
  const auto g=gen.empty()?generation:gen;
  auto& index=gen.empty()||gen==generation?manifestIndex:previousIndex;
  auto& indexed=gen.empty()||gen==generation?indexedGeneration:previousIndexedGeneration;
  if(indexed!=g){
    index.clear();const auto path=root(g)+"manifest.index";
    if(fs.exists(path)){
      const size_t size=fs.size(path);
      if(size%sizeof(ManifestEntry)||!fs.room(size))return false;
      if(!index.resize(size/sizeof(ManifestEntry)))return false;
      if(!fs.readIds(path,index.data(),size)){index.clear();return false;}
      if(!std::is_sorted(index.begin(),index.end(),[](const auto& a,const auto& b){return a.id<b.id;}))return false;
    }
    indexed=g;
  }
  const auto at=std::lower_bound(index.begin(),index.end(),id,[](const auto& row,int64_t value){return row.id<value;});
  if(at!=index.end()&&at->id==id) {
    const auto path=root(g)+"manifest/pages/"+std::to_string(at->page);
    // DMA stays in the SD driver's existing bounce buffer; CPU-owned
    // read-ahead amortizes the driver/SD mutex across up to 128 KiB of rows.
    if(fetch&&g==generation&&at->length<=64*1024) {
      if(manifestCachePath==path&&at->offset>=manifestCacheOffset&&
          uint64_t(at->offset)+at->length<=manifestCacheOffset+manifestReadCache.size())
        return readJsonBytes(manifestReadCache.data()+at->offset-manifestCacheOffset,at->length,out);
      const size_t start=(at->offset/(64*1024))*(64*1024),size=fs.size(path);
      if(start>size||uint64_t(at->offset)+at->length>size)return false;
      const auto length=std::min<size_t>(128*1024,size-start);
      if(manifestReadCache.capacity()>=length||fs.room(2*length)) {
        if(!manifestReadCache.resize(length)||!fs.readRange(path,manifestReadCache.data(),start,length))return false;
        manifestCachePath=path;manifestCacheOffset=start;
        return readJsonBytes(manifestReadCache.data()+at->offset-start,at->length,out);
      }
    }
    return fs.readRow(path,at->offset,at->length,out);
  }
  return load(root(g)+"manifest/"+leaf(id),out); // Existing installed catalogs remain readable.
}
bool Catalog::sameManifest(int64_t id){
  JsonDocument a(arena),b(arena);if(!manifestBook(id,a)||!manifestBook(id,b,previous))return false;
  // Full-field equality in the page arena; no SRAM-sized serialized copies.
  return a.as<JsonVariantConst>()==b.as<JsonVariantConst>();
}
bool Catalog::book(int64_t id,JsonDocument& out,const std::string& gen) {
  return fs.exists(record(id,gen))?load(record(id,gen),out):manifestBook(id,out,gen);
}
bool Catalog::active() const {return fs.exists("bulk/active");}
void Catalog::tick(unsigned n) {shown=std::max(shown,std::min(99u,n));progress(shown);if(observe)observe(stats);}
bool Catalog::ask(const std::string& path,JsonDocument& out,bool ranksOnly) {
  if(cancelled()) {error="cancelled";return false;}
  out.clear();++stats.requests;
  ranksOnlyRequest=ranksOnly;
  if(!fetch(path,out)) {error="network";return false;}
  const size_t bytes=measureJson(out);stats.bytes+=bytes;stats.peakPageBytes=std::max(stats.peakPageBytes,bytes);
  stats.peakJsonBytes=std::max(stats.peakJsonBytes,out.size()*sizeof(JsonVariant));
  if(out.overflowed()){error="memory";return memoryFailure();}return true;
}
bool Catalog::pages(const std::string& endpoint,const std::string& q,const std::string& key,
                    const std::function<bool(JsonObjectConst,size_t)>& row) {
  // 29 fixed lists: seven facets, five dashboard/root entries, fourteen ranks, three states.
  if(q.find("libraryId=")==0||q.find("collectionId=")==0||q.find("smartScopeId=")==0||
     q.find("seriesId=")==0||q.find("series=")==0) ++stats.listsTotal;
  // Fully hydrated source ranks only add ID checkpoints. Publish up to 64
  // together instead of opening and syncing a journal head for every 100 IDs.
  // Hydration, metadata, contextual series and fresh read-state retain their
  // existing page transaction; no progress is credited before a durable head.
  const bool grouped=sourcePhase&&endpoint=="/books"&&key.compare(0,7,"status:")!=0&&hydratedIds.size()==ids.size();
  const size_t groupPages=q.find("sort=")==0?64:8;
  IndexBatch checkpoints(fs);size_t pendingRows=0,pendingPos=0,pendingTotal=0;
  auto advanceSource=[&](size_t rows,size_t fresh){
    sourceWorkDone+=(2+(key.compare(0,7,"status:")==0))*rows+fresh;
    tick(18+std::min<uint64_t>(53,sourceWorkDone*54/std::max<uint64_t>(1,sourceWorkTotal)));
  };
  auto flushPages=[&]{
    if(!checkpoints.active)return true;
    if(!checkpoints.flush())return false;
    stats.stepDone=pendingPos;stats.stepTotal=pendingTotal;tick(shown);
    advanceSource(pendingRows,0);pendingRows=0;return true;
  };
  for(size_t page=1;;++page) {
    const auto marker=keyPath("pages",key)+"/"+std::to_string(page);
    const bool ranksOnly=endpoint=="/books"&&q.find("sort=")==0&&q.find("readStatus=")==std::string::npos&&
        !ids.empty()&&hydratedIds.size()==ids.size();
    JsonDocument body(arena);
    if(!load(marker,body)) {
      auto requestQuery=q;
      // Only the saved first page supplies jump buckets. Computing the whole
      // filtered book set again on every later page wastes server and reader IO.
      if(page>1) {const auto at=requestQuery.find("&buckets=1");if(at!=std::string::npos)requestQuery.erase(at,10);}
      if(!ask(BASE+endpoint+"?"+requestQuery+(requestQuery.empty()?"":"&")+"size="+std::to_string(catalog::FETCH_SIZE)+"&page="+std::to_string(page),body,ranksOnly))return false;
    }
    auto items=body["items"].as<JsonArrayConst>();
    if(items.isNull()) {error="items missing";return false;}
    const size_t total=body["total"]|items.size();
    if(items.size()==0 && (page-1)*100<total) {error="incomplete page";return false;}
    const size_t pageSize=body["size"]|size_t(100);
    if(!pageSize||pageSize>100){error="invalid page size";return false;}
    Batch batch(fs,!grouped);if(!batch.ready)return false;
    const auto hydratedBefore=hydratedIds.size();
    size_t pos=catalog::Window::page(page,pageSize).offset;
    for(JsonObjectConst item:items) {
      if(cancelled())return false;
      if(endpoint!="/books"&&q.empty()&&body["rowsStored"]==true) {
        JsonDocument saved(arena);
        if(!load(sectionRowPath(endpoint.c_str()+10,pos),saved)||saved["id"]!=item["id"]){error="metadata checkpoint mismatch";return false;}
        if(!row(saved.as<JsonObjectConst>(),pos++))return false;
      } else if(!row(item,pos++))return false;
    }
    // Page data and idempotent rows are durable before a completed page is reused.
    {
      const bool seriesContext=endpoint=="/books"&&(key.find("seriesId:")==0||key.find("series:")==0);
      // One reusable scratch document per page, not one allocation tree per
      // row. Preserve the existing compact checkpoint representation exactly.
      JsonDocument compact(arena);
      for(JsonObject item:body["items"].as<JsonArray>()) {
        compact["id"].set(item["id"]);
        if(seriesContext)for(const char* field:{"seriesId","seriesName","seriesIndex"})compact[field].set(item[field]);
        if(compact.overflowed())return memoryFailure();item.set(compact.as<JsonVariantConst>());
      }
    }
    // Full metadata rows, including previews, are already durable in this
    // batch. Keep only IDs in the page checkpoint and restore rows on resume.
    if(endpoint!="/books")body["rowsStored"]=true;
    if(body.overflowed())return memoryFailure();
    if(grouped){
      const size_t bytes=64+marker.size()+measureJson(body),limit=256*1024;
      if(checkpoints.active&&(checkpoints.records>=groupPages||checkpoints.bytes>=limit||bytes>limit-checkpoints.bytes)&&!flushPages())return false;
      if(!checkpoints.add(bytes))return false;
    }
    if(!save(marker,body.as<JsonVariantConst>()))return false;
    if(!saveHydrated(hydratedBefore))return false;
    if(!batch.commit())return false;
    const bool complete=page*pageSize>=total&&body["hasNext"]!=true;
    if(grouped){
      pendingRows+=items.size();pendingPos=pos;pendingTotal=total;
      if((checkpoints.records>=groupPages||complete)&&!flushPages())return false;
    }else{
      stats.stepDone=pos;stats.stepTotal=total;tick(shown);
      if(endpoint!="/books") {
        metadataWorkDone+=items.size()*(endpoint=="/sections/series"?2:1);
        tick(5+std::min<uint64_t>(12,metadataWorkDone*13/std::max<uint64_t>(1,metadataWorkTotal)));
      }else if(sourcePhase)advanceSource(items.size(),hydratedIds.size()-hydratedBefore);
    }
    if(complete){++stats.listsDone;tick(shown);return true;}
  }
}
bool Catalog::manifest() {
  ids.clear();
  ManifestCursor cursor;
  JsonDocument checkpoint(arena);
  const bool resumed=load(root()+"manifest.state",checkpoint);
  const bool chunked=!resumed||(checkpoint["chunkedIndex"]|false);
  if(resumed) {
    cursor.cursor=checkpoint["cursor"]|"";cursor.complete=checkpoint["complete"]|false;
    cursor.restarts=checkpoint["restarts"]|0;
    if(!chunked||cursor.complete) {if(!readIds(root()+"ids",ids))return false;}
  }
  uint64_t pageNumber=checkpoint["page"]|uint64_t(0);
  if(chunked&&!cursor.complete) {
    manifestIndex.clear();ManifestIndex part{IndexAllocator<ManifestEntry>(arena)};
    for(uint64_t n=0;n<pageNumber;++n) {
      const auto path=root()+"manifest/index/"+std::to_string(n);const auto bytes=fs.size(path);
      if(!fs.exists(path)||bytes%sizeof(ManifestEntry)||!fs.room(bytes)||!part.resize(bytes/sizeof(ManifestEntry))||!fs.readIds(path,part.data(),bytes))return false;
      for(const auto& entry:part) {
        if(entry.id<=0||entry.page!=n)return false;
        if(!manifestIndex.push_back(entry))return false;
      }
    }
    sortManifest(manifestIndex);
    for(const auto& entry:manifestIndex)if(!ids.push_back(entry.id))return false;
    ids.erase(std::unique(ids.begin(),ids.end()),ids.end());indexedGeneration=generation;
    checkpoint["chunkedIndex"]=true;
  }
  stats.stepTotal=checkpoint["total"]|uint64_t(0);
  if(!stats.stepTotal){JsonDocument count(arena);if(!ask(BASE+"/books?size=1&page=1",count))return false;stats.stepTotal=count["total"]|uint64_t(0);}
  stats.rows=stats.booksSaved=stats.stepDone=ids.size();
  if(cursor.complete){tick(4);return true;}
  while(!cursor.complete) {
    JsonDocument page(arena);
    if(!ask(BASE+"/manifest?size=200"+(cursor.cursor.empty()?"":"&cursor="+encode(cursor.cursor)),page))return false;
    // Discovery has begun; retaining 0 until the whole manifest commits hides
    // slow SD work. One percent is a phase marker, not a guessed book total.
    if(page["total"].is<uint64_t>())stats.stepTotal=page["total"].as<uint64_t>();
    tick(stats.stepTotal?std::min<uint64_t>(3,ids.size()*4/stats.stepTotal):1);
    Batch batch(fs);if(!batch.ready)return false;
    const std::string next=page["nextCursor"]|"";
    const auto requestCursor=cursor.cursor;
    if(!next.empty() && fs.exists(keyPath("manifest-seen",next))) {error="manifest cursor loop";return false;}
    if(!cursor.accept(page.as<JsonVariantConst>(),error))return false;
    if(page["restartRequired"]==true) {
      if(!fs.erase(root()))return false;
      ids.clear();manifestIndex.clear();manifestCachePath.clear();indexedGeneration.clear();pageNumber=0;if(!writeIds(root()+"ids",ids))return false;
    } else {
      // The page body is synced/published once. Offsets retain bounded single-row
      // reads, including before rich hydration; no JSON page is decoded for a book.
      const auto rows=page["items"].as<JsonArrayConst>();
      if(!rows.isNull() && !rows.size() && page["hasNext"]==true){error="empty manifest page";return false;}
      JsonDocument ignored(arena);
      if(!ids.empty() && indexedGeneration!=generation && !manifestBook(ids.front(),ignored))return false;
      uint64_t offset=0;
      ManifestIndex entries{IndexAllocator<ManifestEntry>(arena)};
      for(JsonObjectConst row:rows) {
        if(cancelled()){error="cancelled while saving manifest";return false;}
        const int64_t id=row["id"]|int64_t(0);const auto length=measureJson(row);
        if(id<=0 || offset+length+1>UINT32_MAX){error="invalid manifest row";return false;}
        entries.push_back({id,pageNumber,static_cast<uint32_t>(offset),static_cast<uint32_t>(length)});offset+=length+1;
      }
      if(!fs.writeRows(root()+"manifest/pages/"+std::to_string(pageNumber),rows))return false;
      if(cancelled()){error="cancelled while saving manifest";return false;}
      if(!fs.room(2*(manifestIndex.size()+entries.size())*sizeof(ManifestEntry))){error="memory";return memoryFailure();}
      if(chunked&&!fs.writeBytes(root()+"manifest/index/"+std::to_string(pageNumber),entries.data(),entries.size()*sizeof(ManifestEntry)))return false;
      for(auto& entry:entries){
        ids.push_back(entry.id);
        const auto old=std::lower_bound(manifestIndex.begin(),manifestIndex.end(),entry.id,[](const auto& x,int64_t id){return x.id<id;});
        if(old!=manifestIndex.end()&&old->id==entry.id){*old=entry;entry.id=0;}
      }
      for(const auto& entry:entries)if(entry.id)manifestIndex.push_back(entry);
      sortManifest(manifestIndex);
      if(indexMemoryFailed||((!chunked||cursor.complete)&&!fs.writeBytes(root()+"manifest.index",manifestIndex.data(),manifestIndex.size()*sizeof(ManifestEntry))))return false;
      indexedGeneration=generation;

      if(cancelled()){error="cancelled while saving manifest";return false;}
      std::sort(ids.begin(),ids.end());ids.erase(std::unique(ids.begin(),ids.end()),ids.end());
      if((!chunked||cursor.complete)&&!writeIds(root()+"ids",ids))return false;
      if(chunked&&cursor.complete&&!fs.erase(root()+"manifest/index/"))return false;
      if(!requestCursor.empty()&&!fs.write(keyPath("manifest-seen",requestCursor),"1"))return false;
    }
    if(cancelled()){error="cancelled while saving manifest";return false;}
    checkpoint["total"]=stats.stepTotal;
    if(page["restartRequired"]!=true)++pageNumber;
    checkpoint["page"]=pageNumber;
    checkpoint["cursor"]=cursor.cursor;checkpoint["complete"]=cursor.complete;checkpoint["restarts"]=cursor.restarts;
    if(checkpoint.overflowed())return memoryFailure();
    if(!save(root()+"manifest.state",checkpoint.as<JsonVariantConst>())||!batch.commit())return false;
    stats.rows=stats.booksSaved=stats.stepDone=ids.size();tick(stats.stepTotal?std::min<uint64_t>(3,ids.size()*4/stats.stepTotal):1);
  }
  stats.phase=Stats::ManifestIndex;stats.rows=stats.booksSaved=stats.stepDone=ids.size();stats.stepTotal=ids.size();tick(4);
  return true;
}
bool Catalog::rich(JsonObjectConst row, bool freshState) {
  if(indexMemoryFailed)return false;
  const int64_t id=row["id"]|int64_t(0);
  if(!std::binary_search(ids.begin(),ids.end(),id)) {error="catalog changed during enumeration";return false;}
  const auto pos=std::lower_bound(ids.begin(),ids.end(),id)-ids.begin();
  const bool already=hydrated[pos];
  if(already&&(!freshState||row.size()==1))return true;  // compact durable page replay
  JsonDocument body(arena);
  if(!(already?book(id,body):manifestBook(id,body)))return false;
  bool changed=false;
  for(const char* key:{"seriesId","progressPercentage","lastReadAt","readStatus","addedAt","updatedAt","hasCover","thumbnailUrl","detailUrl"}) {
    if(body[key]!=row[key]){body[key].set(row[key]);changed=true;}
  }
  if(body.overflowed())return memoryFailure();
  if((changed||!already)&&!save(record(id),body.as<JsonVariantConst>()))return false;
  if(!already){hydrated[pos]=1;hydratedIds.push_back(id);}
  return true;
}
bool Catalog::metadata() {
  // The dashboard already supplies the browse counts used for the whole
  // metadata walk. Load the five entry documents first; do not count twelve
  // differently sized lists as twelve equal amounts of book work.
  metadataWorkDone=metadataWorkTotal=sourceMemberships=seriesCount=sectionRowTotal=0;
  for(const char* entry:{"/root","/dashboard","/dashboard/discover","/dashboard/sections/want-to-read","/dashboard/sections/up-next-in-series"}) {
    const auto path=keyPath("entries",entry);const bool cached=fs.exists(path);
    JsonDocument doc(arena);
    if(cached) {if(std::strcmp(entry,"/dashboard")==0&&!load(path,doc))return false;}
    else {
      if(!ask(BASE+entry,doc))return false;
      if(!manualRun&&!previous.empty()) {
        JsonDocument prior(arena);
        if(load(keyPath("entries",entry,previous),prior)&&!prior["discover"].isNull())doc["discover"].set(prior["discover"]);
      }
    }
    if(std::strcmp(entry,"/dashboard")==0) {
      const auto counts=doc["browseCounts"];
      for(const char* name:{"libraries","collections","smartScopes","authors","series"}) {
        const uint64_t count=counts[name]|uint64_t(0);
        sectionRowTotal+=count;
        if(std::strcmp(name,"series")==0)seriesCount=count;
        metadataWorkTotal+=count*(std::strcmp(name,"series")==0?4:std::strcmp(name,"authors")==0?2:1);
      }
    }
    if(!cached&&!save(path,doc.as<JsonVariantConst>()))return false;
    ++stats.listsDone;tick(4+std::min<size_t>(1,stats.listsDone/5));
  }
  if(!metadataWorkTotal){metadataWorkTotal=std::max<uint64_t>(1,4*ids.size());sectionRowTotal=metadataWorkTotal/2;}
  tick(5);
  seriesCount=sectionRowTotal=0;
  for(const char* section:{"libraries","collections","smart-scopes","authors","series"}) {
    if(!pages(std::string("/sections/")+section,"",std::string("section:")+section,[&](JsonObjectConst row,size_t pos){
      ++sectionRowTotal;if(std::strcmp(section,"series")==0)++seriesCount;
      if(std::strcmp(section,"libraries")==0||std::strcmp(section,"collections")==0||std::strcmp(section,"smart-scopes")==0)
        sourceMemberships+=row["count"]|uint64_t(ids.size());
      if(std::strcmp(section,"series")==0 && !row["seriesId"].isNull() && !members("series-name-ids:"+text(row["title"]),row["seriesId"].as<int64_t>()))return false;
      return save(sectionRowPath(section,pos),row) &&
        fs.write(root()+"section-pos/"+section+"/"+encode(text(row["id"])),std::to_string(pos));
    }))return false;
  }
  for(const char* section:{"authors","series"}) {
    Ids positions{IndexAllocator<int64_t>(arena)};
    if(!pages(std::string("/sections/")+section,"sort=name_desc",std::string("section-desc:")+section,[&](JsonObjectConst row,size_t){
      std::string pos;if(!fs.read(root()+"section-pos/"+section+"/"+encode(text(row["id"])),pos))return false;
      positions.push_back(strtoll(pos.c_str(),nullptr,10));return true;
    })||!writeIds(root()+"section-ranks/"+section+":name_desc",positions))return false;
  }
  return true;
}

bool Catalog::members(const std::string& key,int64_t id) {
  if(collecting){
    // Bound accounted working storage, rather than flushing every 100 keys. Sparse
    // authors/series otherwise republish common format lists hundreds of times.
    constexpr size_t limit=128*1024;
    const size_t entry=sizeof(Memberships::value_type)+8*sizeof(void*)+3*alignof(std::max_align_t)+key.size()+1;
    auto it=collected.find(std::string_view(key));
    size_t extra=it==collected.end()?entry+8*sizeof(int64_t):
        it->second.size()==it->second.capacity()?std::max<size_t>(8,it->second.capacity())*sizeof(int64_t):0;
    if(collectedBytes&&extra>limit-collectedBytes){if(!flushMembers())return false;it=collected.end();extra=entry+8*sizeof(int64_t);}
    if(extra>limit-collectedBytes)return memoryFailure();
    if(it==collected.end())it=indexEntry(collected,key,IndexAllocator<int64_t>(arena));
    if(it==collected.end()||!it->second.push_back(id))return false;
    collectedBytes+=extra;return true;
  }
  Ids values{IndexAllocator<int64_t>(arena)};const auto path=keyPath("members",key);
  if(fs.exists(path)&&!readIds(path,values)){error="SD read error";return false;}
  // Membership append is idempotent across interrupted page replay.
  auto at=std::lower_bound(values.begin(),values.end(),id);
  if(at==values.end()||*at!=id) {
    if((values.size()==values.capacity()&&!fs.room(2*(values.size()+1)*sizeof(int64_t)))){error="memory";return memoryFailure();}
    values.insert(at,id);
  }
  return writeIds(path,values);
}
bool Catalog::sources() {
  // Fourteen ranks and disjoint status partitions account for fifteen
  // catalogs. In half-row units, hydration and persisted state rereads each
  // add one more catalog. Source work dominates elapsed time, so it owns
  // 18–72%; metadata owns 4–18%. No percentage advances on a clock.
  sourceWorkTotal=32*ids.size()+2*sourceMemberships;
  sourceWorkDone=hydratedIds.size();sourcePhase=true;
  struct EndSource {bool& active;~EndSource(){active=false;}} endSource{sourcePhase};
  const std::pair<const char*,const char*> scopes[]={{"libraries","libraryId"},{"collections","collectionId"},{"smart-scopes","smartScopeId"}};
  for(const auto& s:scopes) {
    for(size_t n=0;;++n) {
      JsonDocument entry(arena);const auto entryPath=sectionRowPath(s.first,n);
      if(!fs.exists(entryPath))break;if(!load(entryPath,entry)){error="SD read error";return false;}
      const auto value=text(entry["id"]),key=std::string(s.second)+":"+value;
      Ids membersInScope{IndexAllocator<int64_t>(arena)};
      // Compact completed pages are the resume source. Rewriting an N-book
      // member vector N times copied O(N^2) bytes into the pending journal.
      if(!pages("/books",std::string(s.second)+"="+encode(value),key,[&](JsonObjectConst row,size_t){
        return rich(row)&&membersInScope.push_back(row["id"].as<int64_t>());
      }))return false;
      std::sort(membersInScope.begin(),membersInScope.end());
      membersInScope.erase(std::unique(membersInScope.begin(),membersInScope.end()),membersInScope.end());
      if(!writeIds(keyPath("members",key),membersInScope))return false;
    }
  }
  // Each global sequence is a server rank; no assumptions about database
  // collation, hidden primary-author keys or descending NULL/tie behavior.
  for(const char* sort:{"recently_added","recently_read","recently_updated","title","author","series","published"})for(const char* order:{"asc","desc"}) {
    Ids rank{IndexAllocator<int64_t>(arena)};
    // Cardinality is known: admit once before network/SD work, rather than
    // repeatedly walking the fragmented PSRAM heap as the vector grows.
    if(!fs.room(ids.size()*sizeof(int64_t))||!rank.reserve(ids.size()))return memoryFailure();
    if(!pages("/books",std::string("sort=")+sort+"&order="+order+"&buckets=1",std::string(sort)+":"+order,[&](JsonObjectConst row,size_t){
      if((rank.size()==rank.capacity()&&!fs.room(2*(rank.size()+1)*sizeof(int64_t)))){error="memory";return memoryFailure();}
      rank.push_back(row["id"].as<int64_t>());return rich(row);
    }))return false;
    if(!writeIds(root()+"ranks/"+sort+":"+order,rank))return false;
  }
  // Dynamic read-state must be refreshed even if manifest files did not change.
  for(const char* state:{"reading","finished","unread"}) {
    Ids values{IndexAllocator<int64_t>(arena)};
    if(!pages("/books",std::string("sort=recently_read&readStatus=")+state,std::string("status:")+state,[&](JsonObjectConst row,size_t){
      if((values.size()==values.capacity()&&!fs.room(2*(values.size()+1)*sizeof(int64_t)))){error="memory";return memoryFailure();}
    values.push_back(row["id"].as<int64_t>());return rich(row,true);
    }))return false;
    std::sort(values.begin(),values.end());
    if(!writeIds(keyPath("members",std::string("status:")+state),values))return false;
  }
  // Only remaining unhydrated manifest IDs use ids[] batches.
  Ids missing{IndexAllocator<int64_t>(arena)};
  for(size_t i=0;i<ids.size();++i)if(!hydrated[i])missing.push_back(ids[i]);
  for(size_t i=0;i<missing.size();i+=100) {
    Batch batch(fs);if(!batch.ready)return false;
    const auto hydratedBefore=hydratedIds.size();
    std::string q;
    for(size_t n=i;n<std::min(i+100,missing.size());++n)q+=(q.empty()?"":",")+std::to_string(missing[n]);
    JsonDocument doc(arena);if(!ask(BASE+"/books?size=100&ids="+q,doc))return false;
    for(JsonObjectConst row:doc["items"].as<JsonArrayConst>())if(!rich(row))return false;
    for(size_t n=i;n<std::min(i+100,missing.size());++n)if(std::find(hydratedIds.begin(),hydratedIds.end(),missing[n])==hydratedIds.end()) {
      const auto it=std::lower_bound(ids.begin(),ids.end(),missing[n]);if(it!=ids.end()&&*it==missing[n])ids.erase(it);
      if(!fs.erase(record(missing[n]))||!fs.erase(root()+"manifest/"+leaf(missing[n])))return false;
    }
    if(!saveHydrated(hydratedBefore)||!writeIds(root()+"ids",ids)||!batch.commit())return false;
  }
  return writeIds(root()+"ids",ids);
}
bool Catalog::flushMembers(){
 while(!collected.empty()){
  Batch batch(fs);if(!batch.ready)return false;size_t bytes=0;auto end=collected.begin();
  while(end!=collected.end()){
   const auto path=keyPath("members",std::string(end->first.data(),end->first.size()));
   int64_t previousPass=0;Ids values{IndexAllocator<int64_t>(arena)};
   if(fs.exists(path)&&fs.readRange(path,&previousPass,0,sizeof(previousPass))&&previousPass==-memberPass&&!readIds(path,values))return false;
   const size_t n=values.size()+end->second.size()+1;
   if(n>128*1024/sizeof(int64_t)||!fs.room(n*2*sizeof(int64_t)))return memoryFailure();
   if(bytes&&bytes+n*sizeof(int64_t)+path.size()+8>128*1024)break;
   if(!values.reserve(n))return false;
   values.insert(values.end(),end->second.begin(),end->second.end());std::sort(values.begin(),values.end());values.erase(std::unique(values.begin(),values.end()),values.end());
   values.insert(values.begin(),-memberPass);
   if(!writeIds(path,values))return false;bytes+=values.size()*sizeof(int64_t)+path.size()+8;++end;
  }
  if(!batch.commit())return false;collected.erase(collected.begin(),end);
 }
 collectedBytes=0;return true;
}
bool Catalog::derive() {
 if(!fs.erase(root()+"named/")||!fs.erase(root()+"reindex/"))return false;
 seriesIndexWork=0;collecting=true;collected.clear();collectedBytes=0;std::string savedPass;fs.read(root()+"derive.pass",savedPass);const auto pass=strtoull(savedPass.c_str(),nullptr,10);memberPass=pass>=uint64_t(INT64_MAX)?1:int64_t(pass+1);if(!fs.write(root()+"derive.pass",std::to_string(memberPass)))return false;stats.phase=Stats::Index;stats.stepDone=0;stats.stepTotal=ids.size();tick(72);
  // ID order scatters reads through server-ordered journal pages. Membership
  // arrays are sorted on publication, so visit records in physical order.
  struct Work {uint64_t position;int64_t id;};
  IndexVector<Work> order{IndexAllocator<Work>(arena)};
  if(ids.size()>(SIZE_MAX-128*1024)/(2*sizeof(Work))||!fs.room(ids.size()*2*sizeof(Work)+128*1024))return memoryFailure();
  if(!order.reserve(ids.size()))return false;
  for(int64_t id:ids){if(cancelled())return false;if(!order.push_back({fs.readOrder(record(id)),id}))return false;}
  std::qsort(order.data(),order.size(),sizeof(Work),[](const void* lhs,const void* rhs){
    const auto& a=*static_cast<const Work*>(lhs);const auto& b=*static_cast<const Work*>(rhs);
    return a.position<b.position?-1:a.position>b.position?1:a.id<b.id?-1:a.id>b.id?1:0;
  });
  // Rebuild only deterministic local memberships. Scoped server sets stay intact.
  for(const auto& work:order) {
    const auto id=work.id;
    if(stats.stepDone&&stats.stepDone%1000==0&&!flushMembers())return false;
    if(cancelled())return false;
    JsonDocument row(arena);if(!book(id,row))return false;
    for(JsonVariantConst a:row["authors"].as<JsonArrayConst>())if(!members("author:"+text(a),id))return false;
    for(JsonVariantConst f:row["formats"].as<JsonArrayConst>())if(!members("format:"+text(f),id))return false;
    if(!row["seriesId"].isNull()) {
      if(!members("seriesId:"+text(row["seriesId"]),id))return false;
      ++seriesIndexWork;
    }
    if(!row["seriesName"].isNull()) {
      const auto name=text(row["seriesName"]);
      if(!members("series:"+name,id))return false;
      // Metadata name-to-id lists have no derive-pass sentinel. Count the
      // actual alias indexes, including shared names, without rereading JSON.
      seriesIndexWork+=fs.size(keyPath("members","series-name-ids:"+name))/sizeof(int64_t);
    }
    ++stats.stepDone;tick(72+stats.stepDone*3/std::max<uint64_t>(1,stats.stepTotal));
  }
  if(!flushMembers())return false;collecting=false;return true;
}
bool Catalog::copyContexts(const std::string& key,const Ids& values) {
  const auto suffix="secondary/"+encode(key)+"/",from=root(previous)+suffix,to=root()+suffix;
  for(size_t first=0;first<values.size();first+=100){
    Batch batch(fs);if(!batch.ready)return false;
    const auto end=std::min(first+100,values.size());
    for(size_t i=first;i<end;++i){std::string body;const auto id=leaf(values[i]);if(cancelled()||!fs.read(from+id,body)||!fs.write(to+id,body))return false;}
    if(!batch.commit())return false;stats.stepDone=end;stats.stepTotal=values.size();tick(shown);
  }
  return true;
}
bool Catalog::secondary() {
  for(size_t n=0;;++n) {
    tick(85+std::min<uint64_t>(3,n*4/std::max<uint64_t>(1,seriesCount)));
    JsonDocument entry(arena);const auto entryPath=sectionRowPath("series",n);
    if(!fs.exists(entryPath))break;if(!load(entryPath,entry)){error="SD read error";return false;}
    const std::string value=text(entry["seriesId"].isNull()?entry["id"]:entry["seriesId"]);
    const auto key="seriesId:"+value;Ids primary{IndexAllocator<int64_t>(arena)};readIds(keyPath("members",key),primary);
    const size_t total=entry["count"]|size_t(0);
    if(!needsSecondary(primary.size(),total))continue;
    bool unchanged=!previous.empty();Ids saved{IndexAllocator<int64_t>(arena)};
    unchanged=unchanged&&readIds(keyPath("secondary",key,previous)+"/ids",saved)&&saved.size()==total;
    if(unchanged) {
      // A membership replacement advances updatedAt, even when files and the
      // primary series did not change. Compare old/new record state as well as
      // exact manifest records for every known old/primary member.
      Ids affected=primary;affected.insert(affected.end(),saved.begin(),saved.end());
      for(int64_t id:affected) {
        JsonDocument a(arena),b(arena);
        if(!book(id,a)||!book(id,b,previous)||text(a["updatedAt"])!=text(b["updatedAt"])||
           !sameManifest(id)){unchanged=false;break;}
      }
    }
    if(unchanged) {
      if(!copyContexts(key,saved))return false;
    } else {
      const auto before=stats.requests;saved.clear();
      if(!pages("/books","seriesId="+encode(value)+"&sort=series&order=asc",key,[&](JsonObjectConst row,size_t){
        const int64_t id=row["id"]|int64_t(0);
        if(!std::binary_search(ids.begin(),ids.end(),id))return false;
        saved.push_back(id);
        JsonDocument context(arena);for(const char* f:{"seriesId","seriesName","seriesIndex"})context[f].set(row[f]);
        return context.overflowed()?memoryFailure():save(keyPath("secondary",key)+"/"+leaf(id),context.as<JsonVariantConst>());
      }))return false;
      stats.seriesRequests+=stats.requests-before;
      Ids unique=saved;std::sort(unique.begin(),unique.end());
      if(saved.size()!=total||std::adjacent_find(unique.begin(),unique.end())!=unique.end()){error="incomplete series";return false;}
    }
    // A complete contextual series replaces the primary set only at this point.
    if(!writeIds(keyPath("secondary",key)+"/ids",saved))return false;
    std::sort(saved.begin(),saved.end());
    if(!writeIds(keyPath("members",key),saved))return false;
    if(!fs.write(keyPath("reindex",key),"1"))return false;
    seriesIndexWork+=saved.size();
  }
  return true;
}
bool Catalog::seriesNames() {
  IndexBatch writes(fs);
  for(size_t n=0;;++n) {
    tick(89+std::min<uint64_t>(4,n*5/std::max<uint64_t>(1,seriesCount)));
    const auto entryPath=sectionRowPath("series",n);
    if(!fs.exists(entryPath))break;
    JsonDocument entry(arena);if(!load(entryPath,entry))return false;
    const auto name=text(entry["title"]),key="series:"+name;
    const auto marker=keyPath("named",name);
    if(fs.exists(marker))continue;
    Ids series{IndexAllocator<int64_t>(arena)},expected{IndexAllocator<int64_t>(arena)};
    if(!readIds(keyPath("members","series-name-ids:"+name),series))return false;
    for(int64_t sid:series) {
      Ids set{IndexAllocator<int64_t>(arena)};readIds(keyPath("members","seriesId:"+std::to_string(sid)),set);
      if(!fs.room(2*(expected.size()+set.size())*sizeof(int64_t))){error="memory";return memoryFailure();}
      expected.insert(expected.end(),set.begin(),set.end());
    }
    std::sort(expected.begin(),expected.end());expected.erase(std::unique(expected.begin(),expected.end()),expected.end());
    Ids selected=expected;bool contextual=series.size()!=1;
    if(series.size()!=1) {
      // Network pages and context copying own their own batches.
      if(!writes.flush())return false;
      Ids oldSeries{IndexAllocator<int64_t>(arena)},oldNames{IndexAllocator<int64_t>(arena)};
      bool reuse=!previous.empty()&&fs.exists(keyPath("named",name,previous))&&
        readIds(keyPath("members","series-name-ids:"+name,previous),oldSeries)&&oldSeries==series&&
        readIds(keyPath("members",key,previous),oldNames)&&oldNames==expected;
      if(reuse)for(int64_t id:expected) {
        JsonDocument a(arena),b(arena);
        if(!book(id,a)||!book(id,b,previous)||text(a["updatedAt"])!=text(b["updatedAt"])||
          !sameManifest(id)){reuse=false;break;}
      }
      if(reuse) {
        if(!copyContexts(key,expected))return false;
      } else {
        const auto before=stats.requests;selected.clear();
        if(!pages("/books","series="+encode(name)+"&sort=series&order=asc",key,[&](JsonObjectConst row,size_t){
          const auto id=row["id"].as<int64_t>();
          if(!std::binary_search(ids.begin(),ids.end(),id)){error="catalog changed during enumeration";return false;}
          selected.push_back(id);JsonDocument context(arena);
          for(const char* field:{"seriesId","seriesName","seriesIndex"})context[field].set(row[field]);
          return context.overflowed()?memoryFailure():save(keyPath("secondary",key)+"/"+leaf(id),context.as<JsonVariantConst>());
        }))return false;
        stats.seriesRequests+=stats.requests-before;
        std::sort(selected.begin(),selected.end());
        if(selected!=expected){error="incomplete series";return false;}
      }
    } else {
      const auto idKey="seriesId:"+std::to_string(series.front());
      for(int64_t id:expected) {
        JsonDocument context(arena);
        if(!load(keyPath("secondary",idKey)+"/"+leaf(id),context))continue;
        contextual=true;
        const auto path=keyPath("secondary",key)+"/"+leaf(id);
        if(!writes.add(64+path.size()+measureJson(context))||!save(path,context.as<JsonVariantConst>()))return false;
      }
    }
    Ids primary{IndexAllocator<int64_t>(arena)};
    const auto membership=keyPath("members",key);
    const bool known=fs.exists(membership);
    if(known&&!readIds(membership,primary))return false;
    if(contextual||primary!=selected) {
      const auto path=keyPath("reindex",key);
      if(!writes.add(65+path.size())||!fs.write(path,"1"))return false;
      seriesIndexWork+=selected.size()*series.size();
    }
    if((!known||primary!=selected)&&(!writes.add(64+membership.size()+selected.size()*8)||!writeIds(membership,selected)))return false;
    if(!writes.add(65+marker.size())||!fs.write(marker,"1"))return false;
  }
  return writes.flush();
}
bool Catalog::refresh(const std::string& owner,const Fetch& transport,const std::function<bool()>& cancel,
                      const std::function<void(unsigned)>& notify,bool fresh,bool manual) {
  indexMemoryFailed=false;
  struct MemoryResult {std::string& error;~MemoryResult(){if(indexMemoryFailed)error="memory";}} memoryResult{error};
  if(fs.quarantined()&&(!fresh||!fs.repairQuarantine())){error="quarantined";return false;}
  collecting=false;collected.clear();collectedBytes=0;
  manifestIndex.clear();previousIndex.clear();manifestCachePath.clear();manifestReadCache=IndexVector<uint8_t>(IndexAllocator<uint8_t>(arena));indexedGeneration.clear();previousIndexedGeneration.clear();
  fetch=transport;cancelled=[cancel]{return indexMemoryFailed||cancel();};progress=notify;identity=owner;manualRun=manual;stats={};error.clear();shown=0;
  std::string stageOwner;fs.read("bulk/active",previous);fs.read("bulk/stage-owner",stageOwner);
  if(stageOwner==owner&&fs.read("bulk/stage",generation)) {
    if(fs.deferStageRetirement()&&fs.exists(root()+"complete")){if(!readIds(root()+"ids",ids))return false;stats.rows=stats.booksSaved=ids.size();stats.phase=Stats::Publish;notify(100);return true;}
    fs.read("bulk/stage-previous",previous);
    std::string p;if(fs.read(root()+"percent",p))shown=strtoul(p.c_str(),nullptr,10);
  } else {
    generation=previous=="a"?"b":"a";
    if(!fs.erase(root())||!fs.write("bulk/stage",generation)||!fs.write("bulk/stage-owner",owner)||!fs.write("bulk/stage-previous",previous)||!fs.write(root()+"at",std::to_string(fs.now())))return false;
  }
  // Only the previous manifest, entries and secondary contexts stay resident:
  // book() falls back to the manifest row. Shelved named/members make series
  // reuse miss, so those series are fetched again as on a first refresh.
  if(shelvePrevious&&!previous.empty()&&previous!=generation)
    for(const char* part:{"books/","members/","named/","sections/","section-pos/","section-ranks/","series-ranks/","pages/","rich.pages/"})
      if(!fs.shelve(root(previous)+part))return false;
  auto run=[&] {
    if(!manifest())return false;tick(4);
    if(!loadHydrated())return false;
    stats.phase=Stats::Lists;stats.stepDone=stats.stepTotal=0;tick(4);
    if(!metadata())return false;tick(18);
    if(!sources())return false;manifestReadCache=IndexVector<uint8_t>(IndexAllocator<uint8_t>(arena));manifestCachePath.clear();stats.rows=ids.size();tick(72);
    if(!derive()||!indexes(75,10,false))return false;tick(84);stats.phase=Stats::Lists;stats.stepDone=stats.stepTotal=0;tick(84);
    // Keep the prior catalog published while secondary memberships and their
    // ranks are still fallible. Publication is one journal transaction below.
    tick(85);
    seriesIndexWork=0;
    if(!secondary())return false;tick(89);if(!seriesNames())return false;tick(94);if(!indexes(94,4,true))return false;stats.phase=Stats::Publish;stats.stepDone=stats.stepTotal=0;tick(99);
    if(cancelled())return false;
    {Batch publication(fs);if(!publication.ready||!fs.write(root()+"at",std::to_string(fs.now()))||
        !fs.write(root()+"complete","1")||!fs.write("bulk/owner",owner)||!fs.write("bulk/active",generation)||!publication.commit())return false;}
    if(!previous.empty()&&previous!=generation&&!fs.erase(root(previous)))return false;
    if(!fs.deferStageRetirement()&&(!fs.erase("bulk/stage")||!fs.erase("bulk/stage-owner")||!fs.erase("bulk/stage-previous")))return false;
    progress(100);return true;
  };
  const bool ok=run();
  if(!ok){fs.write(root()+"percent",std::to_string(shown));
    if(error=="catalog changed during enumeration" || error=="incomplete series") {fs.erase("bulk/stage");fs.erase("bulk/stage-owner");}
    if(error.empty())error=cancelled()?"cancelled":"SD write error";}
  return ok;
}
bool Catalog::indexes(unsigned base,unsigned span,bool seriesOnly) {
  IndexBatch writes(fs);
  auto rank=[&](const std::string& path,const Ids& values){
    if(cancelled()){error="cancelled";return false;}
    // Header/key allowance bounds the journal payload below its 512 KiB cap.
    return writes.add(64+path.size()+values.size()*sizeof(int64_t))&&writeIds(path,values);
  };
  uint64_t work=0,total=std::max<uint64_t>(1,(seriesOnly?seriesCount:sectionRowTotal)+seriesIndexWork);
  stats.phase=Stats::Index;stats.stepDone=0;stats.stepTotal=total;
  auto advance=[&]{stats.stepDone=++work;tick(base+std::min<uint64_t>(span-1,work*span/total));};
  Ids titles{IndexAllocator<int64_t>(arena)};
  if(!readIds(root()+"ranks/title:asc",titles))return false;
  // Title ranks supply the server's collation/tie breaker without retaining titles.
  struct TitleRank {int64_t id;size_t rank;};
  IndexVector<TitleRank> titleRanks{IndexAllocator<TitleRank>(arena)};
  if(!fs.room(2*titles.size()*sizeof(TitleRank))){error="memory";return memoryFailure();}
  titleRanks.reserve(titles.size());
  for(size_t i=0;i<titles.size();++i)titleRanks.push_back({titles[i],i});
  std::qsort(titleRanks.data(),titleRanks.size(),sizeof(TitleRank),[](const void* lhs,const void* rhs){
    const auto a=static_cast<const TitleRank*>(lhs)->id,b=static_cast<const TitleRank*>(rhs)->id;
    return a<b?-1:a>b?1:0;
  });
  auto titleRank=[&](int64_t id) {auto at=std::lower_bound(titleRanks.begin(),titleRanks.end(),id,[](const auto& a,int64_t b){return a.id<b;});return at==titleRanks.end()?size_t(-1):at->rank;};
  for(const char* section:{"libraries","collections","smart-scopes","authors","series"}) {
    if(seriesOnly&&std::strcmp(section,"series")!=0)continue;
    struct Counts {int64_t pos,count,reading,finished;};
    IndexVector<Counts> counts{IndexAllocator<Counts>(arena)};
    Ids positions{IndexAllocator<int64_t>(arena)};
    for(size_t n=0;;++n) {
      JsonDocument row(arena);const auto entryPath=sectionRowPath(section,n);
      if(!fs.exists(entryPath))break;if(!load(entryPath,row)){error="SD read error";return false;}
      positions.push_back(n);
      if(!seriesOnly&&!counts.push_back({int64_t(n),row["count"]|int64_t(0),row["readingCount"]|int64_t(0),row["finishedCount"]|int64_t(0)}))return false;
      advance();
      if(std::strcmp(section,"series")!=0)continue;
      for(const auto& key:{"seriesId:"+text(row["seriesId"].isNull()?row["id"]:row["seriesId"]),"series:"+text(row["title"])}) {
        if(seriesOnly&&!fs.exists(keyPath("reindex",key)))continue;
        Ids set{IndexAllocator<int64_t>(arena)};readIds(keyPath("members",key),set);
        IndexVector<SeriesKey> keys{IndexAllocator<SeriesKey>(arena)};
        if(!fs.room(set.size()*sizeof(SeriesKey))||!keys.reserve(set.size()))return memoryFailure();
        for(int64_t id:set) {
          if(cancelled()){error="cancelled";return false;}
          JsonDocument b(arena),ctx(arena);if(!book(id,b))return false;
          if(load(keyPath("secondary",key)+"/"+leaf(id),ctx))b["seriesIndex"].set(ctx["seriesIndex"]);
          if((keys.size()==keys.capacity()&&!fs.room(2*(keys.size()+1)*sizeof(SeriesKey)))){error="memory";return memoryFailure();}
          keys.push_back(seriesKey(id,b.as<JsonVariantConst>(),titleRank(id)));advance();
        }
        IndexVector<const SeriesKey*> order{IndexAllocator<const SeriesKey*>(arena)};
        if(!fs.room(keys.size()*sizeof(const SeriesKey*))||!order.reserve(keys.size()))return memoryFailure();
        for(const auto& item:keys)if(!order.push_back(&item))return false;
        for(const char* dir:{"asc","desc"}) {
          auto asc=[](const void* lhs,const void* rhs){
            const auto& a=**static_cast<const SeriesKey* const*>(lhs);const auto& b=**static_cast<const SeriesKey* const*>(rhs);
            return seriesLess(a,b,false)?-1:seriesLess(b,a,false)?1:0;
          };
          auto desc=[](const void* lhs,const void* rhs){
            const auto& a=**static_cast<const SeriesKey* const*>(lhs);const auto& b=**static_cast<const SeriesKey* const*>(rhs);
            return seriesLess(a,b,true)?-1:seriesLess(b,a,true)?1:0;
          };
          // Sort pointers, never the nontrivial strings held by SeriesKey.
          std::qsort(order.data(),order.size(),sizeof(const SeriesKey*),std::strcmp(dir,"desc")==0?+desc:+asc);
          set.clear();for(const auto* item:order)set.push_back(item->id);
          if(!rank(root()+"series-ranks/"+encode(key)+":"+dir,set))return false;
        }
      }
    }
    if(seriesOnly)continue;
    if(!rank(root()+"section-ranks/"+section+":name_asc",positions))return false;
    if(std::strcmp(section,"authors")!=0&&std::strcmp(section,"series")!=0) {
      std::reverse(positions.begin(),positions.end());if(!rank(root()+"section-ranks/"+section+":name_desc",positions))return false;
    }
    for(const char* field:{"count","readingCount","finishedCount","unreadCount"}) {
      struct Key {int64_t pos,count;};IndexVector<Key> keys{IndexAllocator<Key>(arena)};
      for(const auto& row:counts) {
        const int64_t value=std::strcmp(field,"count")==0?row.count:std::strcmp(field,"readingCount")==0?row.reading:std::strcmp(field,"finishedCount")==0?row.finished:row.count-row.reading-row.finished;
        keys.push_back({row.pos,value});
      }
      for(const char* dir:{"asc","desc"}) {
        auto asc=[](const void* lhs,const void* rhs){
          const auto& a=*static_cast<const Key*>(lhs);const auto& b=*static_cast<const Key*>(rhs);
          const auto av=a.count==b.count?a.pos:a.count,bv=a.count==b.count?b.pos:b.count;
          return av<bv?-1:av>bv?1:0;
        };
        auto desc=[](const void* lhs,const void* rhs){
          const auto& a=*static_cast<const Key*>(lhs);const auto& b=*static_cast<const Key*>(rhs);
          if(a.count==b.count)return a.pos<b.pos?-1:a.pos>b.pos?1:0;
          return a.count>b.count?-1:1;
        };
        std::qsort(keys.data(),keys.size(),sizeof(Key),std::strcmp(dir,"desc")==0?+desc:+asc);
        Ids order{IndexAllocator<int64_t>(arena)};for(const auto& k:keys)order.push_back(k.pos);
        std::string name=std::strcmp(field,"count")==0?"count":std::strcmp(field,"readingCount")==0?"reading":std::strcmp(field,"finishedCount")==0?"finished":"unread";
        if(!rank(root()+"section-ranks/"+section+":"+name+"_"+dir,order))return false;
      }
    }
  }
  return writes.flush();
}
bool Catalog::recognizes(const std::string& requested) {
  const auto start=requested.find(BASE);if(start==std::string::npos)return false;
  const auto path=requested.substr(start+BASE.size(),requested.find('?',start)-start-BASE.size());
  auto q=query(requested);
  if(path=="/root"||path=="/dashboard"||path=="/dashboard/discover"||path=="/dashboard/sections/want-to-read"||path=="/dashboard/sections/up-next-in-series")return true;
  if(path.find("/books/")==0)return strtoll(path.substr(7).c_str(),nullptr,10)>0;
  if(path.find("/sections/")==0) {
    const auto section=path.substr(10);
    return (section=="authors"||section=="series"||section=="libraries"||section=="collections"||section=="smart-scopes") &&
      (q["sort"].empty()||q["sort"]=="name"||q["sort"]=="name_desc"||q["sort"]=="books") &&
      (q["filter"].empty()||q["filter"]=="reading"||q["filter"]=="finished");
  }
  const auto sort=q["sort"].empty()?"recently_added":q["sort"];
  return path=="/books"&&(q["order"].empty()||q["order"]=="asc"||q["order"]=="desc")&&
    (sort=="title"||sort=="author"||sort=="series"||sort=="published"||sort=="recently_read"||sort=="recently_added"||sort=="recently_updated");
}
bool Catalog::reply(const std::string& requested,JsonDocument& out) {
  indexMemoryFailed=false;
  if(!recognizes(requested))return false;
  if(!fs.read("bulk/active",generation))return false;
  const auto start=requested.find(BASE);if(start==std::string::npos)return false;
  const auto path=requested.substr(start+BASE.size(),requested.find('?',start)-start-BASE.size());
  auto q=query(requested);
  if(path=="/root"||path=="/dashboard"||path.find("/dashboard/")==0)return load(keyPath("entries",path),out);
  if(path.find("/books/")==0) {
    const auto id=strtoll(path.substr(7).c_str(),nullptr,10);
    Ids present{IndexAllocator<int64_t>(arena)};
    return id>0&&readIds(root()+"ids",present)&&std::binary_search(present.begin(),present.end(),id)&&book(id,out);
  }
  const size_t size=std::max(1,std::min(200,q["size"].empty()?static_cast<int>(catalog::BROWSE_SIZE):atoi(q["size"].c_str())));
  const size_t page=std::max(1,q["page"].empty()?1:atoi(q["page"].c_str()));
  const catalog::Window window{q["offset"].empty()?catalog::Window::page(page,size).offset:strtoul(q["offset"].c_str(),nullptr,10),size};
  const size_t offset=window.offset;
  if(path.find("/sections/")==0) {
    const auto section=path.substr(10);
    if(section.find('/')!=std::string::npos)return false;
    // Stable source positions are the server's index order. Additional index
    // sort orders have their own compact position ranks, generated at refresh.
    Ids positions{IndexAllocator<int64_t>(arena)};
    const std::string sort=(q["sort"].empty()||q["sort"]=="name")?"name_asc":q["sort"]=="books"?"count_desc":q["sort"];
    if(!readIds(root()+"section-ranks/"+section+":"+sort,positions))return false;
    if(!q["filter"].empty()) {
      if(q["filter"]!="reading"&&q["filter"]!="finished")return false;
      Ids filtered{IndexAllocator<int64_t>(arena)};
      for(auto pos:positions){JsonDocument row(arena);if(!load(sectionRowPath(section.c_str(),pos),row))return false;if((row[(q["filter"]+"Count").c_str()]|0)>0)filtered.push_back(pos);}
      positions.swap(filtered);
    }
    out.clear();out["page"]=page;out["size"]=size;out["total"]=positions.size();out["hasNext"]=offset+size<positions.size();
    auto items=out["items"].to<JsonArray>();
    for(size_t i=offset;i<window.end(positions.size());++i){JsonDocument row(arena);if(!load(sectionRowPath(section.c_str(),positions[i]),row))return false;items.add(row.as<JsonVariantConst>());}
    return !out.overflowed();
  }
  if(path!="/books")return false;
  if(!q["q"].empty()) {
    // Stream the existing numeric rank in fixed chunks, then decode one saved
    // rich row. Neither the rank, manifest index nor match set enters RAM.
    const auto sort=q["sort"].empty()?"title":q["sort"];
    const auto order=q["order"].empty()?direction(sort):q["order"];
    const auto path=root()+"ranks/"+sort+":"+order;
    const size_t bytes=fs.size(path);
    if(!fs.exists(path)||bytes%sizeof(int64_t))return false;
    auto member=[&](const std::string& path,int64_t id,bool& ok) {
      if(!fs.exists(path))return false;
      const size_t bytes=fs.size(path);if(bytes%sizeof(int64_t)){ok=false;return false;}
      size_t lo=0,hi=bytes/sizeof(int64_t);
      while(lo<hi){size_t mid=lo+(hi-lo)/2;int64_t value;
        if(!fs.readRange(path,&value,mid*sizeof(value),sizeof(value))){ok=false;return false;}
        if(value<id)lo=mid+1;else if(value>id)hi=mid;else return true;
      }return false;
    };
    out.clear();out["page"]=page;out["size"]=size;
    auto items=out["items"].to<JsonArray>();size_t found=0;
    int64_t chunk[64];
    for(size_t at=0;at<bytes;at+=sizeof(chunk)) {
      const auto length=std::min(sizeof(chunk),bytes-at);
      if(!fs.readRange(path,chunk,at,length))return false;
      for(size_t n=0;n<length/sizeof(int64_t);++n){
        const auto id=chunk[n];if(id<=0)continue;
        // A complete mirror has rich records: never load the manifest index.
        // Check the search text and the browser's ordinary EPUB predicate
        // from this row before touching optional scope membership indexes.
        JsonDocument row(arena);if(!load(record(id),row))return false;
        if(!search::matches(row.as<JsonVariantConst>(),q["q"]))continue;
        if(!q["format"].empty()) {
          bool format=false;
          for(JsonVariantConst value:row["formats"].as<JsonArrayConst>())if(text(value)==q["format"]){format=true;break;}
          if(!format)continue;
        }
        bool match=true,ok=true;
        for(const char* field:{"author","seriesId","series","collectionId","smartScopeId","libraryId","readStatus"}) {
          if(q[field].empty())continue;
          const auto key=(std::strcmp(field,"readStatus")==0?"status":field)+std::string(":")+q[field];
          if(!member(keyPath("members",key),id,ok)){match=false;break;}
        }
        if(!ok)return false;if(!match)continue;
        if(found>=offset&&found-offset<size)items.add(row.as<JsonVariantConst>());
        ++found;
      }
    }
    out["total"]=found;out["hasNext"]=offset<found&&size<found-offset;
    return !out.overflowed();
  }
  const auto sort=q["sort"].empty()?"recently_added":q["sort"];
  const auto order=q["order"].empty()?direction(sort):q["order"];
  Ids rank{IndexAllocator<int64_t>(arena)};
  if(q["seriesId"].empty() && q["series"].find("series:")==0){q["seriesId"]=q["series"].substr(7);q.erase("series");}
  const bool smart=!q["smartScopeId"].empty();
  const std::string seriesKey=smart?"":!q["seriesId"].empty()?"seriesId:"+q["seriesId"]:!q["series"].empty()?"series:"+q["series"]:"";
  bool contextual=sort=="series"&&!seriesKey.empty();
  if(!readIds(root()+(contextual?"series-ranks/"+encode(seriesKey)+":"+order:"ranks/"+sort+":"+order),rank))return false;
  // Intersections operate only on numeric IDs. No rich row is decoded until it
  // belongs to the requested window.
  std::vector<Ids> filters;
  for(const char* field:{"author","seriesId","series","collectionId","smartScopeId","libraryId","format","readStatus"}) {
    if((smart&&std::string(field)!="smartScopeId") || q[field].empty() || (std::strcmp(field,"series")==0&&!q["seriesId"].empty()))continue;
    const std::string key=(std::strcmp(field,"readStatus")==0?"status":field)+std::string(":")+q[field];
    Ids set{IndexAllocator<int64_t>(arena)};
    readIds(keyPath("members",key),set);filters.push_back(std::move(set));
  }
  if(!smart&&!q["ids"].empty()) {
    Ids set{IndexAllocator<int64_t>(arena)};std::string values=q["ids"];size_t at=0;
    while(at<values.size()&&set.size()<200){auto end=values.find(',',at);set.push_back(strtoll(values.substr(at,end-at).c_str(),nullptr,10));if(end==std::string::npos)break;at=end+1;}
    std::sort(set.begin(),set.end());filters.push_back(std::move(set));
  }
  Ids selected{IndexAllocator<int64_t>(arena)};
  for(int64_t id:rank) {
    bool match=true;
    for(const auto& set:filters)if(!std::binary_search(set.begin(),set.end(),id)){match=false;break;}
    if(match){if((selected.size()==selected.capacity()&&!fs.room(2*(selected.size()+1)*sizeof(int64_t))))return false;selected.push_back(id);}
  }
  out.clear();out["page"]=page;out["size"]=size;out["total"]=selected.size();out["hasNext"]=offset+size<selected.size();
  auto items=out["items"].to<JsonArray>();
  for(size_t i=offset;i<window.end(selected.size());++i) {
    JsonDocument row(arena);if(!book(selected[i],row))return false;
    if(!seriesKey.empty()) {
      JsonDocument ctx(arena);
      if(load(keyPath("secondary",seriesKey)+"/"+leaf(selected[i]),ctx))
        for(const char* field:{"seriesId","seriesName","seriesIndex"})row[field].set(ctx[field]);
    }
    items.add(row.as<JsonVariantConst>());
  }
  if((sort=="title"||sort=="author")&&!q["buckets"].empty()) {
    JsonDocument first(arena);
    if(!load(keyPath("pages",sort+":"+order)+"/1",first))return false;
    auto buckets=out["buckets"].to<JsonArray>();
    size_t selectedAt=0;std::string last;
    for(size_t i=0;i<rank.size();++i) {
      if(selectedAt>=selected.size())break;
      if(rank[i]!=selected[selectedAt])continue;
      std::string letter="#";
      for(JsonObjectConst b:first["buckets"].as<JsonArrayConst>())if((b["index"]|size_t(0))<=i)letter=b["key"]|"#";
      if(letter!=last){auto b=buckets.add<JsonObject>();b["key"]=letter;b["index"]=selectedAt;last=letter;}
      ++selectedAt;
    }
  }
  return !out.overflowed();
}
bool Catalog::patch(int64_t id,JsonObjectConst fields) {
  indexMemoryFailed=false;
  if(!fs.read("bulk/active",generation))return false;
  JsonDocument row(arena);if(!book(id,row))return false;
  const auto before=status(row["readStatus"]|"");
  for(JsonPairConst f:fields)row[f.key()].set(f.value());
  const auto after=status(row["readStatus"]|"");
  if(!save(record(id),row.as<JsonVariantConst>()))return false;
  if(fields["readStatus"].isNull())return true;
  for(const char* group:{"unread","reading","finished"}) {
    Ids set{IndexAllocator<int64_t>(arena)};const auto path=keyPath("members",std::string("status:")+group);
    if(!readIds(path,set))return false;
    auto at=std::lower_bound(set.begin(),set.end(),id);
    if(at!=set.end()&&*at==id)set.erase(at);
    if(after==group)set.insert(std::lower_bound(set.begin(),set.end(),id),id);
    if(!writeIds(path,set))return false;
  }
  for(const char* dir:{"asc","desc"}) {
    Ids rank{IndexAllocator<int64_t>(arena)};const auto path=root()+"ranks/recently_read:"+dir;
    if(!readIds(path,rank))return false;
    rank.erase(std::remove(rank.begin(),rank.end(),id),rank.end());
    rank.insert(std::strcmp(dir,"desc")==0?rank.begin():rank.end(),id);
    if(!writeIds(path,rank))return false;
  }
  if(before!=after)for(const char* section:{"authors","series"})for(size_t n=0;;++n) {
    const auto path=sectionRowPath(section,n);JsonDocument entry(arena);
    if(!load(path,entry))break;
    const auto key=std::strcmp(section,"authors")==0?"author:"+text(entry["id"]):"seriesId:"+text(entry["seriesId"]);
    Ids set{IndexAllocator<int64_t>(arena)};if(!readIds(keyPath("members",key),set)||!std::binary_search(set.begin(),set.end(),id))continue;
    for(const char* group:{"reading","finished"}) {
      const auto field=std::string(group)+"Count";
      if(!entry[field].isNull())entry[field]=std::max<int64_t>(0,(entry[field]|int64_t(0))+(after==group)-(before==group));
    }
    if(!save(path,entry.as<JsonVariantConst>()))return false;
  }
  return true;
}

#endif
}  // namespace orbify::bulk

#endif  // ORBIFY_BULK_AVAILABLE: no bulk code or static initialization on X3
