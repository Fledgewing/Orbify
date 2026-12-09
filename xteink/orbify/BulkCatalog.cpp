// SPDX-License-Identifier: GPL-3.0-or-later
#include "BulkCatalog.h"
#include "RefreshProfile.h"
#if CROSSINK_TAILNET_ORBIFY_MIRROR
#if !CROSSINK_TAILNET_TLS_PSRAM
#include "SmallCatalog.inc"
#else
#include <HalStorage.h>
#include <Logging.h>
#include <WiFi.h>
#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#ifdef SIMULATOR
#include <orbify_sim_flash.h>
#endif
#include <atomic>
#include <cstddef>
#include <cstdio>
#include <ctime>
#include <mutex>
#include "BookOrbitCredentialStore.h"
#include "BookOrbitSyncClient.h"
#include "CacheStore.h"
#include "Settings.h"
#include "RefreshRunner.h"
#include "HeapFloor.h"
#include "core/BulkCatalog.h"
#include "core/PageJournal.h"
#include "core/BufferedSink.h"
#include "core/ReadHandles.h"
#include "core/KnownDirectories.h"
#include "network/BookOrbitCatalogClient.h"
namespace OrbifyBulk {
namespace {
constexpr const char* DIR="/.crosspoint/orbify-catalog";
std::atomic<uint64_t> diskBytes{0};
std::atomic<bool> diskKnown{false};
// A UI usage estimate is not a completed worker preflight.
std::atomic<bool> inventoryPrepared{false};
#ifdef SIMULATOR
unsigned writesSinceClear=0;
#endif
std::atomic<TaskHandle_t> fetching{nullptr};
class Arena final:public ArduinoJson::Allocator {
 public:
  struct alignas(std::max_align_t) Header {size_t size;};
  static_assert(sizeof(Header)%alignof(std::max_align_t)==0,"PSRAM allocation alignment");
  size_t live=0,peak=0;
  void* allocate(size_t n) override {
    auto p=static_cast<Header*>(heap_caps_malloc(n+sizeof(Header),MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT));
    if(!p){OrbifyHeap::noteBulkMemoryFailure();return nullptr;}p->size=n;live+=n;peak=std::max(peak,live);return p+1;
  }
  void deallocate(void* p) override {if(!p)return;auto base=static_cast<Header*>(p)-1;live-=base->size;heap_caps_free(base);}
  void* reallocate(void* p,size_t n) override {
    if(!p)return allocate(n);auto base=static_cast<Header*>(p)-1;const size_t old=base->size;
    auto result=static_cast<Header*>(heap_caps_realloc(base,n+sizeof(Header),MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT));
    if(!result){OrbifyHeap::noteBulkMemoryFailure();return nullptr;}result->size=n;live=live-old+n;peak=std::max(peak,live);return result+1;
  }
};
// Iterate the already-open child. Reopening every file by its full path makes
// large FAT directories quadratic, and used to exhaust one absolute deadline.
bool inventoryFile(HalFile& file,uint64_t& total,unsigned depth=0,bool initial=true) {
  if(OrbifyMirror::cancelCatalogRequest())return false;
  if(!OrbifyHeap::roomForStorage(initial))return false;
  if(!file.isDirectory()){total+=file.fileSize64();return true;}
  if(depth>=32)return false;
  for(;;) {
    if(OrbifyMirror::cancelCatalogRequest()||!OrbifyHeap::roomForStorage(initial))return false;
    HalFile child=file.openNextFile();
    if(!child)return !file.allocationFailed()&&!file.iterationFailed();
    if(!inventoryFile(child,total,depth+1,initial))return false;
    child.close();
    // Only completed IO is progress. A blocked call still trips the watchdog.
    if(OrbifyMirror::catalogTask())OrbifyMirror::catalogStorageStep("catalog storage inventory");
    delay(1);
  }
}
bool treeBytes(const std::string& path,uint64_t& total,bool initial=true) {
  if(OrbifyMirror::cancelCatalogRequest()||!OrbifyHeap::roomForStorage(initial))return false;
  if(!Storage.exists(path.c_str()))return true;
  HalFile file=Storage.open(path.c_str());
  return file&&inventoryFile(file,total,0,initial);
}

std::string owner() {
  return BOOKORBIT_STORE.getBaseUrl()+"|"+BOOKORBIT_STORE.getUsername()+"|"+BookOrbitSyncClient::deviceId()+"|bulk-v2";
}
class StorageStep {
  bool owned;
 public:
  explicit StorageStep(const char* step):owned(OrbifyMirror::beginCatalogStorage(step)) {}
  void stage(const char* step) { if(OrbifyMirror::catalogTask())OrbifyMirror::catalogStorageStep(step); }
  ~StorageStep() { if(owned)OrbifyMirror::endCatalogStorage(); }
};
class SdFiles final:public orbify::bulk::Files {
  orbify::bulk::KnownDirectories<2> parents;
  bool ensureParent(const std::string& p){return parents.ensure(p,[&](const std::string& name){return checkedExists(name.c_str())||Storage.mkdir(name.c_str());});}
  uint64_t freeSnapshot=0,diskSnapshot=0,cacheSnapshot=0,fixedBytes=0;uint32_t budgetAt=0;bool haveBudget=false;
  orbify::bulk::ReadHandles<HalFile,orbify::bulk::CatalogReadHandleCount> reads;std::mutex readMutex;
 public:
  bool checkedExists(const char* p){REFRESH_IO();REFRESH_COUNT(opens,1);return Storage.exists(p);}
  bool writeRecovery(const std::string& p,const std::string& value)override{
    // Boot recovery must not initialize the journal or scan the cache budget.
    const auto file=path(p),tmp=file+".tmp",bak=file+".bak";const auto parent=file.substr(0,file.find_last_of('/'));
    if(!checkedExists(DIR)&&!Storage.mkdir(DIR))return false;
    if(!checkedExists(parent.c_str())&&!Storage.mkdir(parent.c_str()))return false;
    HalFile f;if(!Storage.openFileForWrite("ORBB",tmp,f))return false;
    const bool ok=f.write(value.data(),value.size())==value.size()&&f.sync();f.close();if(!ok)return false;
    invalidateRead(file);
    Storage.remove(bak.c_str());if(checkedExists(file.c_str())&&!Storage.rename(file.c_str(),bak.c_str()))return false;
    if(!Storage.rename(tmp.c_str(),file.c_str()))return false;Storage.remove(bak.c_str());return true;
  }
  bool parentExists(const std::string& p)override{return checkedExists(path(p).c_str());}
  uintptr_t thread()const override{return reinterpret_cast<uintptr_t>(xTaskGetCurrentTaskHandle());}
  void closeRead(){std::lock_guard<std::mutex> lock(readMutex);reads.clear();}
  void invalidateRead(const std::string& file){std::lock_guard<std::mutex> lock(readMutex);reads.invalidate(file);}
  void resetBudget(){haveBudget=false;parents.clear();closeRead();}
  bool prepareBudget(){
    if(!haveBudget&&!OrbifyHeap::roomForStorage())return false;
    const auto total=Storage.totalBytes(),taken=Storage.usedBytes();freeSnapshot=total>taken?total-taken:0;
    diskSnapshot=diskBytes.load();cacheSnapshot=OrbifyCache::bytesOnSd();
    if(!haveBudget){fixedBytes=0;if(!treeBytes("/.crosspoint/bookorbit_home",fixedBytes)||!treeBytes("/.crosspoint/orbify_sleep",fixedBytes))return false;}
    budgetAt=millis();haveBudget=true;return true;
  }
  bool readRange(const std::string& p,void* out,size_t offset,size_t n)override{
    REFRESH_IO();REFRESH_COUNT(reads,1);REFRESH_COUNT(readBytes,n);
    StorageStep step("catalog page read");std::lock_guard<std::mutex> lock(readMutex);
    auto* file=reads.get(path(p),[](const std::string& name,HalFile& handle){REFRESH_COUNT(opens,1);return Storage.openFileForRead("ORBB",name,handle);},[]{
      constexpr unsigned caps=MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT;
      return heap_caps_get_free_size(caps)>=48*1024&&heap_caps_get_largest_free_block(caps)>=24*1024;
    });
    return file&&offset<=file->fileSize()&&n<=file->fileSize()-offset&&file->seekSet(offset)&&(!n||file->read(out,n)==int(n));
  }
  uint32_t now() const override {const auto t=std::time(nullptr);return t>1700000000?static_cast<uint32_t>(t):0;}
  // Tiny checked allocations need the reserve, not a walk of every PSRAM
  // block. The nullable arena reports fragmentation failure without fallback.
  bool room(size_t n) override {
    // The strict nullable arena checks contiguous allocation itself. A largest
    // block query walks every PSRAM block under the SDK heap lock and made
    // large membership updates stall despite ample external free memory.
    const auto available=heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
    return available>1024*1024 && n<available-1024*1024;
  }
  std::string path(const std::string& p) {
    std::string result=DIR;size_t start=0;
    while(start<p.size()) {
      const auto end=p.find('/',start);auto part=p.substr(start,end-start);
      // FAT components have a finite length. Keep arbitrary UTF-8 facet/query
      // identities bounded in the filesystem without truncating their names.
      if(part.size()>120) {
        uint64_t a=14695981039346656037ULL,b=7809847782465536322ULL;
        for(unsigned char c:part){a=(a^c)*1099511628211ULL;b=(b+c)*14029467366897019727ULL;}
        char digest[40];snprintf(digest,sizeof(digest),"k%016llx%016llx",static_cast<unsigned long long>(a),static_cast<unsigned long long>(b));part=digest;
      }
      result+="/"+part;if(end==std::string::npos)break;start=end+1;
    }
    return result;
  }
  bool exists(const std::string& p) override {
    StorageStep step("catalog file lookup");
    const auto file=path(p);if(!checkedExists(file.c_str())&&checkedExists((file+".bak").c_str()))Storage.rename((file+".bak").c_str(),file.c_str());
    return checkedExists(file.c_str());
  }
  size_t size(const std::string& p) override {
    {std::lock_guard<std::mutex> lock(readMutex);if(auto* file=reads.find(path(p)))return file->fileSize();}
    StorageStep step("catalog file size");if(!exists(p))return 0;REFRESH_COUNT(opens,1);HalFile file=Storage.open(path(p).c_str());return file?file.fileSize():0;}
  bool read(const std::string& p,std::string& out) override {
    REFRESH_IO();
    StorageStep step("catalog marker read");
    if(!exists(p))return false;
    // Only small records/markers use strings. Pages stream through readJson;
    // numeric indexes read directly into PSRAM.
    if(size(p)>16*1024)return false;
    REFRESH_COUNT(opens,1);const bool ok=Storage.readFileToString("ORBB",path(p),16*1024,out);if(ok){REFRESH_COUNT(reads,1);REFRESH_COUNT(readBytes,out.size());}return ok;
  }
  // Journal reads use readRange/readRow; only small physical markers use read().
  bool readJson(const std::string&,JsonDocument&) override {return false;}
  bool readIds(const std::string&,void*,size_t) override {return false;}
  bool put(const std::string& p,const void* data,size_t length,bool unpublished=false) {
    REFRESH_IO();REFRESH_COUNT(writes,1);REFRESH_COUNT(writeBytes,length);REFRESH_COUNT(opens,1);
    StorageStep step("catalog write budget");
    step.stage("catalog write budget");
    if(OrbifyMirror::cancelCatalogRequest())return false;
    // All generated and temporary bytes participate in the existing shared
    // storage budget. Refuse before writing; the published generation survives.
#ifdef SIMULATOR
    if(const char* count=std::getenv("ORBIFY_SIM_SD_FULL_AFTER"))if(writesSinceClear>=strtoul(count,nullptr,10)) {
      OrbifyCache::setStorageStop(orbify::mirror::Stop::SdFull);return false;
    }
#endif
    if(!haveBudget||millis()-budgetAt>=30000)if(!prepareBudget())return false;
    const uint64_t limit=OrbifySettings::storageBytes();
    const auto used=OrbifyCache::bytesOnSd()+diskBytes.load()+fixedBytes;
    const auto delta=(diskBytes.load()>diskSnapshot?diskBytes.load()-diskSnapshot:0)+(OrbifyCache::bytesOnSd()>cacheSnapshot?OrbifyCache::bytesOnSd()-cacheSnapshot:0);
    const auto available=freeSnapshot>delta?freeSnapshot-delta:0;
    if(OrbifyMirror::cancelCatalogRequest())return false;
    const auto budget=orbify::mirror::budget(used,0,length+4096,limit,available);
    if(budget!=orbify::mirror::Stop::None){OrbifyCache::setStorageStop(budget);return false;}
    step.stage("catalog file open");
    const auto file=path(p),tmp=file+".tmp",bak=file+".bak";const auto parent=file.substr(0,file.find_last_of('/'));
    if(!ensureParent(parent))return false;
    const size_t old=unpublished?0:size(p);HalFile f;
    auto open=[&]{
      if(unpublished){f=Storage.open(file.c_str(),O_WRONLY|O_CREAT|O_EXCL);return bool(f);}
      return Storage.openFileForWrite("ORBB",tmp,f);
    };
    if(!open()){parents.clear();if(!ensureParent(parent)||!open())return false;}
    step.stage("catalog serialization");
#ifdef SIMULATOR
    if(p.find("/manifest/")!=std::string::npos) {
      if(const char* ms=std::getenv("ORBIFY_SIM_MANIFEST_WRITE_MS"))delay(strtoul(ms,nullptr,10));
    }
    if(p.find("/manifest/")!=std::string::npos && std::getenv("ORBIFY_SIM_BLOCK_MANIFEST_WRITE")) {
      LOG_INF("ORB","SIMRESOURCE manifest write blocked after first HTTP page");
      while(!OrbifyMirror::cancelCatalogRequest())delay(10);
      return false;
    }
#endif
#ifdef SIMULATOR
    if(const char* ms=std::getenv("ORBIFY_SIM_SD_SYNC_MS"))delay(strtoul(ms,nullptr,10));
#endif
    const bool written=!length||f.write(data,length)==length;
    if(OrbifyMirror::cancelCatalogRequest()){f.close();Storage.remove((unpublished?file:tmp).c_str());if(unpublished)invalidateInventory();return false;}
    step.stage("catalog file sync");
    const bool ok=written&&f.sync();f.close();if(!ok){Storage.remove((unpublished?file:tmp).c_str());if(unpublished)invalidateInventory();return false;}
    if(unpublished){
#ifdef SIMULATOR
      ++writesSinceClear;
#endif
      diskBytes.fetch_add(length);return true;
    }
    step.stage("catalog file publication");
    invalidateRead(file);
    Storage.remove(bak.c_str());
    if(checkedExists(file.c_str())&&!Storage.rename(file.c_str(),bak.c_str()))return false;
    if(!Storage.rename(tmp.c_str(),file.c_str())){if(checkedExists(bak.c_str()))Storage.rename(bak.c_str(),file.c_str());return false;}
    Storage.remove(bak.c_str());
#ifdef SIMULATOR
    ++writesSinceClear;
#endif
    diskBytes.fetch_add(length);diskBytes.fetch_sub(std::min<uint64_t>(diskBytes.load(),old));return true;
  }
  bool write(const std::string& p,const std::string& s) override {return writeBytes(p,s.data(),s.size());}
  bool writeBytes(const std::string& p,const void* data,size_t length) override {return writePhysical(p,data,length,false);}
  bool writeUnpublished(const std::string& p,const void* data,size_t length) override {return writePhysical(p,data,length,true);}
  bool writePhysical(const std::string& p,const void* data,size_t length,bool unpublished) {
#ifdef SIMULATOR
      const char marker[]="/manifest/pages/";const auto* bytes=static_cast<const char*>(data);
      if(p.find("page-journal/")==0&&length&&std::search(bytes,bytes+length,marker,marker+sizeof(marker)-1)!=bytes+length){
        StorageStep step("catalog serialization");
        if(const char* ms=std::getenv("ORBIFY_SIM_MANIFEST_WRITE_MS"))delay(strtoul(ms,nullptr,10));
        if(std::getenv("ORBIFY_SIM_BLOCK_MANIFEST_WRITE")){LOG_INF("ORB","SIMRESOURCE manifest write blocked after first HTTP page");while(!OrbifyMirror::cancelCatalogRequest())delay(10);return false;}
      }
#endif
    return put(p,data,length,unpublished);
  }

  // Logical JSON/row writes are serialized by PageJournal into one segment.
  // This physical backend accepts only the resulting byte stream.
  bool writeJson(const std::string&,JsonVariantConst) override {return false;}
  bool writeRows(const std::string&,JsonArrayConst) override {return false;}
  bool readRow(const std::string& p,uint32_t offset,uint32_t length,JsonDocument& out) override {
    return orbify::bulk::readJsonRange(*this,p,offset,length,out);
  }

  bool erase(const std::string& p) override {
    REFRESH_IO();
    StorageStep step("catalog cleanup");
    parents.clear();closeRead();
    const auto file=path(p);if(!checkedExists(file.c_str()))return true;
    HalFile f=Storage.open(file.c_str());const bool directory=f.isDirectory();f.close();
    uint64_t old=0;if(!treeBytes(file,old,false)||OrbifyMirror::cancelCatalogRequest())return false;
    const bool ok=directory?Storage.removeDir(file.c_str()):Storage.remove(file.c_str());
    if(ok)diskBytes.fetch_sub(std::min<uint64_t>(diskBytes.load(),old));return ok;
  }
};
SdFiles rawFiles;
orbify::bulk::PageJournal files(rawFiles,OrbifyHeap::jsonAllocator());
}
uint64_t bytes(){
  if(!diskKnown.exchange(true)) {
    std::string usage;if(Storage.readFileToString("ORBB",std::string(DIR)+"/usage",128,usage))diskBytes.store(strtoull(usage.c_str(),nullptr,10));
  }
  return diskBytes.load();
}
bool quarantine(bool disableActive){bool changed=false;const bool ok=files.quarantine(disableActive,&changed);if(changed&&disableActive)LOG_ERR("ORB","Full refresh: early-boot breaker disabled saved catalog pointer (journal bypass)");return ok;}
bool active(){std::string saved;return files.exists("bulk/active")&&files.read("bulk/owner",saved)&&orbify::bulk::compatibleOwner(saved,owner());}
std::string generation(){std::string g;if(active())files.read("bulk/active",g);return g;}
uint32_t savedAt(){const auto g=generation();std::string at;return !g.empty()&&files.read("bulk/"+g+"/at",at)?strtoul(at.c_str(),nullptr,10):0;}
bool wasObserved(const std::string& url,const std::string& g){return !g.empty()&&files.exists("bulk/"+g+"/observed/"+std::to_string(orbify::cache::keyHash(url)));}
void noteObserved(const std::string& url,const std::string& g){
  if(!g.empty()&&g==generation())files.write("bulk/"+g+"/observed/"+std::to_string(orbify::cache::keyHash(url)),"1");
}
bool inventory(){
#ifdef BOOKSYNC_REFRESH_PROFILE
  RefreshProfile::calibrate();RefreshProfile::reset();
#endif
  if(inventoryPrepared.load())return true;
  StorageStep step("catalog storage inventory");uint64_t total=0;
  rawFiles.resetBudget();
  if(!treeBytes(DIR,total))return false;
  diskBytes.store(total);diskKnown.store(true);
  // prepareBudget asks the shared cache for usage, which calls bytes(). Publish
  // the authoritative total first so it cannot reload an older usage marker.
  if(!rawFiles.prepareBudget())return false;
  inventoryPrepared.store(true);return true;
}
void invalidateInventory(){inventoryPrepared.store(false);}
bool networkFetch(){return fetching.load()==xTaskGetCurrentTaskHandle();}
bool refresh(bool fresh,bool (*cancelled)(),const std::function<void(unsigned)>& progress,bool manual) {
#ifdef SIMULATOR
  writesSinceClear=0;
#endif
  if(!inventory())return false;
  if(cancelled())return false;
  rawFiles.closeRead();
  Arena arena;orbify::bulk::Stats savedStats;std::string savedError;
  const auto start=millis();bool ok=false;size_t releasedScratch=0;
  {
    orbify::bulk::Catalog catalog(files,&arena);
    // Two generations of per-book index entries do not fit beside the catalog
    // scratch and the 1 MiB PSRAM floor (second Full refresh over 10k books).
    catalog.shelvePrevious=true;
    unsigned long rowLogAt=millis();
    uint64_t loggedRows=0;unsigned loggedPhase=~0u;unsigned long stepLogAt=0;
    catalog.observe=[&](const orbify::bulk::Stats& s){
#ifdef BOOKSYNC_REFRESH_PROFILE
      static uint32_t profileAt=0;
      if(RefreshProfile::phase!=1+unsigned(s.phase)||millis()-profileAt>=5000){RefreshProfile::report();profileAt=millis();}
      RefreshProfile::select(1+unsigned(s.phase));
#endif
      OrbifyMirror::catalogProgress(s.listsDone,s.listsTotal,s.booksSaved);
      OrbifyMirror::catalogStep(s.phase,s.stepDone,s.stepTotal);
      if(loggedPhase!=unsigned(s.phase)||millis()-stepLogAt>=5000){LOG_INF("ORB","Catalog phase=%u done=%llu total=%llu lists=%u",unsigned(s.phase),static_cast<unsigned long long>(s.stepDone),static_cast<unsigned long long>(s.stepTotal),unsigned(s.listsDone));loggedPhase=s.phase;stepLogAt=millis();}
      if(s.rows!=loggedRows && (millis()-rowLogAt>=5000 || s.phase==orbify::bulk::Stats::ManifestIndex)) {
        LOG_INF("ORB","Bulk manifest saved: rows=%llu",static_cast<unsigned long long>(s.rows));
        rowLogAt=millis();loggedRows=s.rows;
      }
    };
    ok=catalog.refresh(owner(),[&](const std::string& path,JsonDocument& out){
      // The cached SD handle is useful within a page, not while TLS is reading.
      rawFiles.closeRead();
      if(!OrbifyHeap::roomForBulk())return false;
  #ifdef SIMULATOR
      // The simulator omits Tailscale. Inject its synchronous resolver-side
      // rememberServer/storePin NVS write, with ESP-IDF's cache-disabled stack rule.
      orbify_sim_flash::write();
  #endif
      OrbifyHeap::logHeap("before bulk HTTP");
      fetching.store(xTaskGetCurrentTaskHandle());
      const bool result=BookOrbitCatalogClient::fetchBulk(path+(path.find("/manifest?")!=std::string::npos?"&deviceId="+orbify::bulk::encode(BookOrbitSyncClient::deviceId()):""),out,catalog.ranksOnlyRequest);
      fetching.store(nullptr);OrbifyHeap::logHeap("after bulk HTTP and JSON");return result;
    },[&]{if(heap_caps_get_free_size(MALLOC_CAP_SPIRAM)<1024*1024)OrbifyHeap::noteBulkMemoryFailure("catalog PSRAM floor");return cancelled()||OrbifyHeap::bulkMemoryBlocked();},[&](unsigned p){progress(std::min(97u,p));},fresh,manual);
    savedStats=catalog.stats;savedError=std::move(catalog.error);releasedScratch=arena.live;
  } // Release completed catalog indexes and scratch before consolidation.
  // A stopped refresh keeps the previous catalog: make its records readable again.
  if(!ok&&!files.unshelve())LOG_ERR("ORB","Catalog records stay shelved until restart");
  if(ok){

#ifdef BOOKSYNC_REFRESH_PROFILE
    RefreshProfile::select(6);
#endif
    StorageStep step("catalog page consolidation");
    OrbifyHeap::logHeap("before catalog consolidation");
    LOG_INF("ORB","Catalog consolidation started: releasedScratchBytes=%u",unsigned(releasedScratch));const auto began=millis();
    ok=files.consolidate(cancelled,[&](size_t done,size_t total){OrbifyMirror::catalogStep(4,done,total);progress(97+std::min<size_t>(2,done*2/std::max<size_t>(1,total)));});
    if(ok)ok=files.finishStage();
    LOG_INF("ORB","Catalog consolidation finished: ok=%d elapsedMs=%lu",ok,millis()-began);
  }
  LOG_INF("ORB","Bulk catalog: ok=%d requests=%llu secondaryRequests=%llu bytes=%llu elapsedMs=%lu rows=%llu psramPeakBytes=%u bytesOnSD=%llu result=%s",ok,
    static_cast<unsigned long long>(savedStats.requests),static_cast<unsigned long long>(savedStats.seriesRequests),
    static_cast<unsigned long long>(savedStats.bytes),millis()-start,static_cast<unsigned long long>(savedStats.rows),
    static_cast<unsigned>(arena.peak),static_cast<unsigned long long>(bytes()),savedError.c_str());
#ifdef BOOKSYNC_REFRESH_PROFILE
  RefreshProfile::report();
#endif
  if(savedError=="memory"||orbify::bulk::indexMemoryFailed)OrbifyHeap::noteBulkMemoryFailure("catalog scratch allocation/floor");
  // Keep the concrete card/budget cause recorded by the storage adapter.
  if(!ok&&!cancelled()&&!OrbifyHeap::bulkMemoryBlocked()&&savedError!="network"&&OrbifyCache::storageStop()==orbify::mirror::Stop::None)OrbifyCache::setStorageStop(orbify::mirror::Stop::Io);
  if(ok)progress(100);
  HalFile usage;if(Storage.openFileForWrite("ORBB",std::string(DIR)+"/usage",usage)) {
    const auto count=std::to_string(bytes());usage.write(count.data(),count.size());usage.sync();
  }
  return ok;
}
bool available(const std::string& url,bool detailSaved) {
  if(networkFetch()||!active()||!orbify::bulk::Catalog::recognizes(url))return false;
  const bool detail=url.find("/plugin/catalog/books/")!=std::string::npos;
  return !detail || (!detailSaved && WiFi.status()!=WL_CONNECTED);
}
bool read(const std::string& url,JsonVariantConst filter,JsonDocument& out) {
  {
    Arena arena;JsonDocument reply(&arena);orbify::bulk::Catalog catalog(files,&arena);
    if(!catalog.reply(url,reply))return false;
    out.clear();orbify::bulk::project(reply.as<JsonVariantConst>(),filter,out.to<JsonVariant>());
  }
  OrbifyHeap::logHeap("after saved catalog window");
  return !out.overflowed();
}
bool detailCurrent(const std::string& url,const std::string& path) {
  if(url.find("/plugin/catalog/books/")==std::string::npos||!active())return true;
  Arena arena;JsonDocument canonical(&arena),saved(&arena);orbify::bulk::Catalog catalog(files,&arena);
  if(!catalog.reply(url,canonical))return true;
  HalFile file;if(!Storage.openFileForRead("ORBB",path,file)||deserializeJson(saved,file))return false;
  for(const char* key:{"updatedAt","title","authors"}) {
    if(orbify::cache::canonicalHash(canonical[key])!=orbify::cache::canonicalHash(saved[key]))return false;
  }
  for(JsonObjectConst file:canonical["files"].as<JsonArrayConst>()) {
    bool found=false;
    for(JsonObjectConst old:saved["files"].as<JsonArrayConst>())if(old["id"]==file["id"]) {
      found=true;
      for(const char* key:{"contentVersion","fileHash","devicePath"})if(old[key]!=file[key])return false;
    }
    if(!found)return false;
  }
  return true;
}
void patch(int64_t id,JsonObjectConst fields) {
  Arena arena;orbify::bulk::Catalog catalog(files,&arena);catalog.patch(id,fields);
}
void dropAll(){rawFiles.resetBudget();files.reset();rawFiles.erase("");diskBytes.store(0);}
}  // namespace OrbifyBulk
#endif
#endif
