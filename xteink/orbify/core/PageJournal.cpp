// SPDX-License-Identifier: GPL-3.0-or-later
#include "PageJournal.h"
#include <cstdio>
#include <cstdlib>
#if !defined(CROSSINK_TAILNET_TLS_PSRAM) || CROSSINK_TAILNET_TLS_PSRAM
namespace orbify::bulk {
bool readJsonRange(Files& files,const std::string& path,uint32_t offset,uint32_t length,JsonDocument& out) {
 // Read just the indexed logical value, never the enclosing manifest segment.
 // A const input makes ArduinoJson copy strings before this PSRAM scratch dies.
 auto* allocator=out.allocator();auto* bytes=static_cast<char*>(allocator->allocate(length?length:1));
 if(!bytes)return memoryFailure();
 if(!files.readRange(path,bytes,offset,length)){allocator->deallocate(bytes);return false;}
 const bool ok=readJsonBytes(bytes,length,out);allocator->deallocate(bytes);return ok;
}
namespace {
struct Header {
  uint32_t key, value;
};
struct Segment {
  uint32_t magic, count;
};
constexpr uint32_t MAGIC = 0x42535031;
} // namespace
std::string PageJournal::segment(uint32_t n,uint32_t whichEpoch) const {
  char path[64];
  if(whichEpoch==epoch&&n<flatSegments)std::snprintf(path,sizeof(path),"page-journal/%c/%u",whichEpoch?'b':'a',unsigned(n));
  else std::snprintf(path,sizeof(path),"page-journal/%c/segments/%u/%u/%u",whichEpoch?'b':'a',unsigned(n/4096),unsigned((n/64)%64),unsigned(n));
  return path;
}
bool PageJournal::publishHead(uint32_t n,uint32_t whichEpoch){
  char value[40];std::snprintf(value,sizeof(value),"%u %u %u",unsigned(n),unsigned(whichEpoch),unsigned(whichEpoch==epoch?flatSegments:0));
  return disk.write("page-journal/head",value);
}
void PageJournal::prune(std::string_view prefix) {
  for (auto it = table.lower_bound(prefix);
       it != table.end() && it->first.compare(0, prefix.size(), prefix) == 0;)
    it = table.erase(it);
}
void PageJournal::reset() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  abortBatch();
  table.clear();shelved.clear();readSegment=readCandidate=UINT32_MAX;
  head = epoch = flatSegments = 0;
  loaded = false;unpublishedPrepared=false;bypass=-1;disabled.store(false);
  ++revision;
}
int PageJournal::quarantineLevel(){
 if(bypass<0){std::string value;const bool interrupted=disk.exists(std::string(BYPASS)+".bak")||disk.exists(std::string(BYPASS)+".tmp");bypass=interrupted?2:(disk.exists(BYPASS)?(disk.read(BYPASS,value)&&value=="1"?1:2):0);disabled.store(bypass==2);}return bypass;
}
bool PageJournal::hidden(const std::string& p){const auto level=quarantineLevel();return level==2||(level==1&&(p=="bulk/stage"||p=="bulk/stage-owner"||p=="bulk/stage-previous"));}
bool PageJournal::quarantine(bool active,bool* changed){
 std::lock_guard<std::recursive_mutex> guard(mutex);const auto before=quarantineLevel();const auto wanted=std::max(before,active?2:1);
 if(changed)*changed=false;std::string durable;if(before==wanted&&disk.read(BYPASS,durable)&&durable==(wanted==2?"2":"1"))return true;
 bypass=wanted;if(wanted==2)disabled.store(true);const bool ok=disk.writeRecovery(BYPASS,bypass==2?"2":"1");if(changed)*changed=ok;return ok;
}
bool PageJournal::finishStage(){
 if(!beginBatch())return false;
 if(!erase("bulk/stage")||!erase("bulk/stage-owner")||!erase("bulk/stage-previous")){abortBatch();return false;}return endBatch();
}
bool PageJournal::repairQuarantine(){
 std::lock_guard<std::recursive_mutex> guard(mutex);const auto level=quarantineLevel();if(!level)return true;
 if(level==2){
  readSegment=readCandidate=UINT32_MAX;
  // Remove the suspect head before epochs, keeping the bypass durable until
  // a new logical tombstone also hides any legacy physical catalog.
  for(const char* p:{"page-journal/head","page-journal/head.bak","page-journal/head.tmp","page-journal/a/","page-journal/b/"})if(!disk.erase(p))return false;
  abortBatch();table.clear();shelved.clear();head=epoch=0;loaded=true;unpublishedPrepared=false;
  // Private repair can initialize a clean journal; public reads stay bypassed.
  bypass=1;if(!beginBatch()||!erase("bulk/")||!endBatch()){bypass=2;return false;}bypass=2;
 }else{
  if(!initialize())return false;
  std::string stage,active;Entry e{};
  if(locate("bulk/stage",e)&&e.length!=DELETED&&e.length<=8){stage.resize(e.length);if(!range(e,stage.data(),0,e.length))return false;}
  else disk.read("bulk/stage",stage);
  read("bulk/active",active);
  if(!beginBatch())return false;
  if((stage=="a"||stage=="b")&&stage!=active&&!erase("bulk/"+stage+"/")){abortBatch();return false;}
  if(!erase("bulk/stage")||!erase("bulk/stage-owner")||!erase("bulk/stage-previous")||!endBatch()){abortBatch();return false;}
 }
 if(!disk.erase(std::string(BYPASS)+".bak")||!disk.erase(std::string(BYPASS)+".tmp")||!disk.erase(BYPASS))return false;bypass=0;disabled.store(false);return true;
}
bool PageJournal::initialize() {
  if(quarantineLevel()==2)return false;
  if (loaded)
    return true;
  std::string saved;
  if (disk.exists("page-journal/head")) {
    if (!disk.read("page-journal/head", saved))
      return false;
    const char* cursor=saved.c_str();
    auto space=[&]{while(*cursor==' '||*cursor=='\t'||*cursor=='\r'||*cursor=='\n')++cursor;};
    auto number=[&](uint32_t& value){
      space();if(*cursor<'0'||*cursor>'9')return false;
      char* end=nullptr;const auto parsed=strtoul(cursor,&end,10);
      if(parsed>UINT32_MAX)return false;cursor=end;value=uint32_t(parsed);return true;
    };
    if(!number(head))return false;
    // Legacy heads had one or two fields and a flat committed prefix.
    epoch=0;flatSegments=head;space();
    if(*cursor){if(!number(epoch))return false;space();if(*cursor){if(!number(flatSegments))return false;space();}}
    if(*cursor||epoch>1||flatSegments>head)return false;
  }
  if(!replay(nullptr))return false;
  loaded = true;
  return true;
}
bool PageJournal::replay(const std::vector<std::string>* only) {
  auto within=[&](std::string_view key){for(const auto& prefix:*only)if(key.substr(0,prefix.size())==prefix)return true;return false;};
  for (uint32_t n = 0; n < head; ++n) {
    const auto p = segment(n,epoch);
    const size_t bytes=disk.size(p);if(bytes>UINT32_MAX)return false;
    const Entry source{n,0,uint32_t(bytes)};
    Segment h{};
    if (!range(source, &h, 0, sizeof(h)) || h.magic != MAGIC)
      return false;
    size_t offset = sizeof(h);
    for (uint32_t i = 0; i < h.count; ++i) {
      Header row{};
      if (!range(source, &row, offset, sizeof(row)) || !row.key ||
          row.key > 4096)
        return false;
      offset += sizeof(row);
      if (offset > bytes || row.key > bytes - offset)
        return false;
      Key name{IndexAllocator<char>(allocator)};
      if(!name.resize(row.key))return false;
      if (!range(source, name.data(), offset, row.key))
        return false;
      offset += row.key;
      if (row.value != DELETED &&
          (offset > bytes || row.value > bytes - offset))
        return false;
      const std::string_view key(name);
      if(only&&!within(key)) {
        // A tombstone above a shelved prefix clears only what this replay restores.
        if(row.value==DELETED&&key.back()=='/')for(const auto& prefix:*only)if(std::string_view(prefix).substr(0,key.size())==key)prune(prefix);
        if(row.value!=DELETED)offset+=row.value;
        continue;
      }
      if (row.value == DELETED && name.back() == '/')
        prune(name);
      auto inserted=indexEntry(table,key,Entry{n,uint32_t(offset),row.value});
      if(inserted==table.end())return false;inserted->second={n,uint32_t(offset),row.value};
      if (row.value != DELETED)
        offset += row.value;
    }
    if (offset != bytes)
      return false;
  }
  return true;
}
bool PageJournal::shelf(std::string_view p) const {
  for(const auto& prefix:shelved)if(p.substr(0,prefix.size())==prefix)return true;
  return false;
}
bool PageJournal::shelve(const std::string &prefix) {
  if(disabled.load())return false;
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if(prefix.empty()||prefix.back()!='/'||batching||!initialize())return false;
  if(shelf(prefix))return true;
  shelved.push_back(prefix);prune(prefix);++revision;readSegment=readCandidate=UINT32_MAX;
  return true;
}
bool PageJournal::unshelve() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if(shelved.empty())return true;
  if(batching||!loaded)return false;
  // A committed tombstone above the prefix (publication erased it) leaves nothing to restore.
  for(auto at=shelved.begin();at!=shelved.end();) {
    bool gone=false;
    for(auto slash=at->find('/');slash!=std::string::npos&&!gone;slash=at->find('/',slash+1)){
      auto t=table.find(std::string_view(at->data(),slash+1));gone=t!=table.end()&&t->second.length==DELETED;
    }
    at=gone?shelved.erase(at):at+1;
  }
  if(shelved.empty())return true;
  if(!replay(&shelved))return false;
  shelved.clear();++revision;readSegment=readCandidate=UINT32_MAX;
  return true;
}
bool PageJournal::legacyExists(const std::string &p) {
  for (auto slash = p.find('/'); slash != std::string::npos;
       slash = p.find('/', slash + 1)) {
    const auto parent = p.substr(0, slash + 1);
    std::string_view name(parent);
    auto it = table.find(name);
    if(it==table.end()){it=indexEntry(table,name,Entry{UINT32_MAX,0,disk.parentExists(parent)?0u:DELETED});if(it!=table.end())++revision;}
    if(it==table.end())return false;
    if (it->second.length == DELETED)
      return false;
  }
  return disk.exists(p);
}
bool PageJournal::locate(const std::string &p, Entry &out) {
  std::string_view name(p);
  if (batching && writer == thread()) {
    auto at = changes.find(name);
    if (at != changes.end()) {
      out = at->second;
      return true;
    }
  }
  if (batching && writer == thread())
    for (auto slash = p.find('/'); slash != std::string::npos;
         slash = p.find('/', slash + 1)) {
      auto t = changes.find(std::string_view(p.data(),slash+1));
      if (t != changes.end() && t->second.length == DELETED) {
        out = t->second;
        return true;
      }
    }
  auto at = table.find(name);
  if (at != table.end()) {
    out = at->second;
    return true;
  }
  // Prefix tombstones shadow files from the legacy layout after a reset.
  for (auto slash = p.find('/'); slash != std::string::npos;
       slash = p.find('/', slash + 1)) {
    std::string_view prefix(p.data(),slash+1);
    if (batching && writer == thread()) {
      auto t = changes.find(prefix);
      if (t != changes.end() && t->second.length == DELETED) {
        out = t->second;
        return true;
      }
    }
    auto t = table.find(prefix);
    if (t != table.end() && t->second.length == DELETED) {
      out = t->second;
      return true;
    }
  }
  // Shelved records read as absent, never through the legacy layout.
  if (shelf(p)) {
    out = Entry{UINT32_MAX, 0, DELETED};
    return true;
  }
  return false;
}
bool PageJournal::range(const Entry &e, void *out, size_t offset, size_t n) {
  if (e.length == DELETED || offset > e.length || n > e.length - offset)
    return false;
  if (!n)
    return true;
  if (e.segment == head) {
    if (e.offset + offset + n > pending.size())
      return false;
    if (n)
      memcpy(out, pending.data() + e.offset + offset, n);
    return true;
  }
  const auto at=size_t(e.offset)+offset;
  // Committed segments are immutable. One external 64 KiB window amortizes
  // SD seek/driver calls for adjacent values, including JSON records.
  if(n<=32*1024) {
    const bool sequential=readCandidate==e.segment&&at>=readEnd&&at-readEnd<=4096;
    readCandidate=e.segment;readEnd=at+n;
    if(readSegment==e.segment&&readEpoch==epoch&&at>=readOffset&&
       at+n<=size_t(readOffset)+readAhead.size()) {
      memcpy(out,readAhead.data()+at-readOffset,n);return true;
    }
    // Random book/state lookups must not amplify a small read into 64 KiB.
    if(!sequential)return disk.readRange(segment(e.segment,epoch),out,at,n);
    if(readAhead.capacity()>=64*1024||disk.room(128*1024)) {
      if(!readAhead.tryReserve(64*1024))return disk.readRange(segment(e.segment,epoch),out,at,n);
      const auto path=segment(e.segment,epoch);const auto base=(at/(32*1024))*(32*1024);
      const auto size=disk.size(path);
      if(base>size||at+n>size)return false;
      const auto length=std::min<size_t>(64*1024,size-base);
      readSegment=UINT32_MAX;
      if(!readAhead.resize(length)||!disk.readRange(path,readAhead.data(),base,length))return false;
      readSegment=e.segment;readEpoch=epoch;readOffset=base;
      memcpy(out,readAhead.data()+at-base,n);return true;
    }
  }
  return disk.readRange(segment(e.segment,epoch),out,at,n);
}
uint64_t PageJournal::readOrder(const std::string& p) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if(disabled.load()||hidden(p)||!initialize())return UINT64_MAX;
  Entry e{};return locate(p,e)&&e.length!=DELETED?(uint64_t(e.segment)<<32)|e.offset:UINT64_MAX;
}
bool PageJournal::readRange(const std::string &p, void *out, size_t offset,
                            size_t n) {
  if(disabled.load())return false;
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if(hidden(p))return false;
  if (!initialize())
    return false;
  Entry e{};
  return locate(p, e) ? range(e, out, offset, n)
                      : disk.readRange(p, out, offset, n);
}
bool PageJournal::exists(const std::string &p) {
  if(disabled.load())return false;
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if(hidden(p))return false;
  if (!initialize())
    return false;
  Entry e{};
  return locate(p, e) ? e.length != DELETED : legacyExists(p);
}
size_t PageJournal::size(const std::string &p) {
  if(disabled.load())return false;
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if(hidden(p))return false;
  if (!initialize())
    return 0;
  Entry e{};
  return locate(p, e) ? (e.length == DELETED ? 0 : e.length) : disk.size(p);
}
bool PageJournal::read(const std::string &p, std::string &out) {
  if(disabled.load())return false;
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!exists(p))
    return false;
  out.resize(size(p));
  return readRange(p, out.data(), 0, out.size());
}
[[gnu::noinline]] bool PageJournal::beginBatch() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!initialize() || batching || !disk.beginBatch())
    return false;
  // Retained capacity needs the spare-memory reserve, not another large
  // allocation admission. Rewalking the entire PSRAM heap per small page
  // made source saving grow with the number of allocated catalog blocks.
  const size_t needed=pending.capacity()<512*1024?512*1024:0;
  if(!disk.room(needed)){disk.abortBatch();return memoryFailure();}
  batching = true;
  writer = thread();
  if(!pending.reserve(512*1024)||!pending.resize(sizeof(Segment))){abortBatch();return false;}
  records = 0;
  return true;
}
void PageJournal::abortBatch() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  pending.clear();
  changes.clear();
  batching = false;
  disk.abortBatch();
}
bool PageJournal::append(const std::string &p, const void *data, size_t n) {
  if (p.empty() || p.size() > 4096 || n > UINT32_MAX ||
      pending.size() + p.size() + (n == DELETED ? 0 : n) + sizeof(Header) >
          UINT32_MAX)
    return false;
  const auto needed=sizeof(Header)+p.size()+(n==DELETED?0:n);
  if(pending.size()+needed>512*1024&&(!compact()||pending.size()+needed>512*1024))return memoryFailure();
  Header h{uint32_t(p.size()), uint32_t(n)};
  auto offset = pending.size();
  if(!pending.resize(offset+needed))return false;
  memcpy(pending.data() + offset, &h, sizeof(h));
  memcpy(pending.data() + offset + sizeof(h), p.data(), p.size());
  offset += sizeof(h) + p.size();
  if (n != DELETED && n)
    memcpy(pending.data() + offset, data, n);
  auto entry=indexEntry(changes,p,Entry{head,uint32_t(offset),uint32_t(n)});if(entry==changes.end())return false;entry->second={head,uint32_t(offset),uint32_t(n)};
  ++records;
  return true;
}
bool PageJournal::compact() {
  // Pack retained records in their original order, using memmove in the
  // existing bounded buffer. No second buffer or key allocation is needed.
  size_t read=sizeof(Segment),write=read;uint32_t count=0;
  while(read<pending.size()){
    Header h;std::memcpy(&h,pending.data()+read,sizeof(h));
    const auto n=sizeof(h)+h.key+(h.value==DELETED?0:h.value);
    auto found=changes.find(std::string_view(reinterpret_cast<char*>(pending.data()+read+sizeof(h)),h.key));
    if(found!=changes.end()&&found->second.offset==read+sizeof(h)+h.key){
      std::memmove(pending.data()+write,pending.data()+read,n);found->second.offset=write+sizeof(h)+h.key;write+=n;++count;
    }
    read+=n;
  }
  pending.resize(write);records=count;return true;
}
bool PageJournal::commit() {
  if(indexMemoryFailed||!compact())return false;
  Segment h{MAGIC, records};
  memcpy(pending.data(), &h, sizeof(h));
  // Only indices below head are published. Remove an orphan from an earlier
  // interrupted attempt once, then create each new immutable segment directly.
  const auto destination=segment(head,epoch);
  if(!unpublishedPrepared){
    for(const auto& path:{destination,destination+".tmp",destination+".bak"})if(!disk.erase(path))return false;
    unpublishedPrepared=true;
  }
  if (!disk.writeUnpublished(destination, pending.data(), pending.size()) ||
      !publishHead(head+1,epoch)) {
    unpublishedPrepared=false;return false;
  }
  for (auto &item : changes)
    if (item.second.length == DELETED && item.first.back() == '/')
      prune(item.first);
  // Reuse the admitted nodes: no allocation can fail after the durable head.
  table.merge(changes);
  for(auto& item:changes)table.find(std::string_view(item.first))->second=item.second;
  ++head;
  ++revision;
  pending.clear();
  changes.clear();
  batching = false;
  return disk.endBatch();
}
[[gnu::noinline]] bool PageJournal::endBatch() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!batching || writer != thread())
    return false;
  if (commit())
    return true;
  abortBatch();
  return false;
}
bool PageJournal::writeBytes(const std::string &p, const void *data, size_t n) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  bool one = !batching;
  if (one && !beginBatch())
    return false;
  if (writer != thread() || !append(p, data, n)) {
    if (one)
      abortBatch();
    return false;
  }
  return !one || endBatch();
}
bool PageJournal::erase(const std::string &p) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  bool one = !batching;
  if (one && !beginBatch())
    return false;
  if (!p.empty() && p.back() == '/') {
    std::string_view prefix(p);
    for (auto it = changes.lower_bound(prefix);
         it != changes.end() &&
         it->first.compare(0, prefix.size(), prefix) == 0;)
      it = changes.erase(it);
  }
  if (!append(p, nullptr, DELETED)) {
    if (one)
      abortBatch();
    return false;
  }
  return !one || endBatch();
}
bool PageJournal::writeJson(const std::string &p, JsonVariantConst value) {
  const auto length=measureJson(value);Buffer data{IndexAllocator<uint8_t>(allocator)};
  if(!disk.room(length+1))return memoryFailure();if(!data.resize(length+1))return false;
  return serializeJson(value,reinterpret_cast<char*>(data.data()),data.size())==length&&writeBytes(p,data.data(),length);
}
bool PageJournal::writeRows(const std::string &p, JsonArrayConst rows) {
  size_t length=0;for(auto row:rows)length+=measureJson(row)+1;
  Buffer data{IndexAllocator<uint8_t>(allocator)};if(!disk.room(length+1))return memoryFailure();if(!data.resize(length+1))return false;size_t at=0;
  for(auto row:rows){at+=serializeJson(row,reinterpret_cast<char*>(data.data()+at),data.size()-at);data[at++]='\n';}
  return at==length&&writeBytes(p,data.data(),length);
}
bool PageJournal::readRow(const std::string &p, uint32_t offset,
                          uint32_t length, JsonDocument &out) {
  if(disabled.load())return false;
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if(hidden(p))return false;
  if (!initialize())
    return false;
  Entry e{};
  if (!locate(p, e))
    return disk.readRow(p, offset, length, out);
  if (e.length == DELETED || offset > e.length || length > e.length - offset)
    return false;
  return readJsonRange(*this,p,offset,length,out);
}

bool PageJournal::consolidate(const std::function<bool()>& cancel,const std::function<void(size_t,size_t)>& progress){
  std::unique_lock<std::recursive_mutex> guard(mutex);
  // Consolidation rewrites only what the index holds: restore shelved records first.
  if(!initialize()||batching||!unshelve())return false;
  // No batch is active: reuse its retained page instead of keeping two
  // 512 KiB pages live at the tightest point of a full catalog. Both empty
  // vectors keep the same allocator, including a concurrent/new batch.
  Buffer bytes{IndexAllocator<uint8_t>(allocator)};
  bytes.swap(pending);
  bytes.clear();
  const size_t pageNeeded=bytes.capacity()<512*1024?512*1024:0;
  using Record=Table::value_type;
  IndexVector<Record*> order{IndexAllocator<Record*>(allocator)};
  if(table.size()>(SIZE_MAX-pageNeeded)/sizeof(Record*)||!disk.room(table.size()*sizeof(Record*)+pageNeeded))return memoryFailure();
  if(!order.reserve(table.size()))return false;
  for(auto& item:table)if(!order.push_back(&item))return false;
  // Logical keys are sharded by book ID, so key order repeatedly reopened old
  // FAT directory entries and sought backwards through the same segments.
  // Keep source reads sequential; the additional pointer index is in PSRAM.
  std::qsort(order.data(),order.size(),sizeof(Record*),[](const void* lhs,const void* rhs){
    const auto* a=*static_cast<Record* const*>(lhs);
    const auto* b=*static_cast<Record* const*>(rhs);
    const bool ap=a->second.length==DELETED&&a->first.back()=='/';
    const bool bp=b->second.length==DELETED&&b->first.back()=='/';
    // Reopening replays prefix tombstones. Emit them before retained children,
    // including absence-cache tombstones with no physical source segment.
    if(ap!=bp)return ap?-1:1;
    if(ap)return IndexLess{}(a->first,b->first)?-1:IndexLess{}(b->first,a->first)?1:0;
    if(a->second.segment!=b->second.segment)return a->second.segment<b->second.segment?-1:1;
    return a->second.offset<b->second.offset?-1:a->second.offset>b->second.offset?1:0;
  });
  if(!bytes.reserve(512*1024)||!bytes.resize(sizeof(Segment)))return false;
  const auto version=revision;const auto total=table.size();const auto newEpoch=epoch^1;
  const char* prefix=newEpoch?"page-journal/b/":"page-journal/a/";
  if(!disk.erase(prefix))return false;
  uint32_t count=0,number=0;
  auto flush=[&]{Segment h{MAGIC,count};std::memcpy(bytes.data(),&h,sizeof(h));if(!disk.writeUnpublished(segment(number++,newEpoch),bytes.data(),bytes.size()))return false;bytes.resize(sizeof(h));count=0;return true;};
  size_t source=0;guard.unlock();
  for(;;){
    if(cancel())return false;guard.lock();
    // Check before touching the saved pointer: a concurrent writer may have
    // retired its node. Defer optional collection without losing that write.
    if(revision!=version||batching)return true;
    if(source==order.size())break;
    const auto& item=*order[source];const auto& e=item.second;
    const size_t n=sizeof(Header)+item.first.size()+(e.length==DELETED?0:e.length);
    if(n>512*1024-sizeof(Segment))return memoryFailure();
    if(bytes.size()+n>512*1024&&!flush())return false;
    const auto at=bytes.size();Header h{uint32_t(item.first.size()),e.length};
    if(!bytes.resize(at+n))return false;
    std::memcpy(bytes.data()+at,&h,sizeof(h));std::memcpy(bytes.data()+at+sizeof(h),item.first.data(),h.key);
    if(h.value!=DELETED&&!range(e,bytes.data()+at+sizeof(h)+h.key,0,h.value))return false;
    ++count;++source;guard.unlock();progress(source,total);
  }
  if(!flush()||!publishHead(number,newEpoch))return false;
  // Packing depends only on immutable key/value lengths. Reconstruct offsets
  // after the durable head instead of retaining another Entry per live key.
  // The lock/version check keeps this allocation-free remap atomic to readers.
  uint32_t destination=0;size_t offset=sizeof(Segment);
  for(auto* item:order){const auto length=item->second.length;
    const size_t n=sizeof(Header)+item->first.size()+(length==DELETED?0:length);
    if(offset+n>512*1024){++destination;offset=sizeof(Segment);}
    item->second={destination,uint32_t(offset+sizeof(Header)+item->first.size()),length};offset+=n;
  }
  unpublishedPrepared=true;head=number;const auto oldEpoch=epoch;epoch=newEpoch;flatSegments=0;readSegment=readCandidate=UINT32_MAX;++revision;
  return disk.erase(oldEpoch?"page-journal/b/":"page-journal/a/");
}
bool PageJournal::readJson(const std::string &p, JsonDocument &out) {
  return exists(p) && readRow(p, 0, size(p), out);
}
} // namespace orbify::bulk
#endif
