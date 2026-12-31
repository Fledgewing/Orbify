// SPDX-License-Identifier: GPL-3.0-or-later
#include "core/JsonInput.h"
#include "core/DirectorySet.h"
#include "core/PrivateLog.h"
#include "CacheStore.h"
#include "BulkCatalog.h"
#include "HeapFloor.h"
#include "Mirror.h"
#include "core/BulkCatalog.h"
#include "core/CatalogWindow.h"
#include "core/BufferedReader.h"
#include "core/CacheReply.h"
#include "core/JsonArrayStream.h"
#include "core/StreamRewrite.h"
#include "core/ReferenceLog.h"
#include "core/UsageLedger.h"
#include "core/ReplaceFile.h"
#include "core/RevisionSnapshot.h"
#include "core/ReplyRecord.h"
#include "core/ReplyBody.h"
#include "RefreshProfile.h"

#if CROSSINK_TAILNET_ORBIFY_CACHE
#include <Arduino.h>
#include <HalStorage.h>
#include <Logging.h>
#include <WiFi.h>
#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <algorithm>
#include <atomic>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <map>
#include <memory>
#include <mutex>

#include "BookOrbitCredentialStore.h"
#include "network/BookOrbitCatalogClient.h"
#include "Settings.h"
#include "core/LocalFirst.h"

namespace OrbifyCache {
namespace {

using namespace orbify::cache;

constexpr char TAG[] = "ORBC";
constexpr char DIR[] = "/.crosspoint/bookorbit-cache";
constexpr char INDEX_PATH[] = "/.crosspoint/bookorbit-cache/index.bin";
constexpr char INDEX_TMP[] = "/.crosspoint/bookorbit-cache/index.tmp";
constexpr uint32_t MIN_PLAUSIBLE_EPOCH = 1700000000u;  // as BookOrbitHomeStore
constexpr size_t MAX_INDEX_BYTES = 128 * 1024;
constexpr size_t MAX_REPLY_BYTES = 512 * 1024;  // a reply larger than this is not parsed again here

// Whole replies are parsed here (to hash or patch them), never only the view's
// fields: their nodes go to PSRAM, so the TLS session and the UI keep the
// internal heap (X4s only).
class PsramAllocator final : public ArduinoJson::Allocator {
 public:
  void* allocate(size_t size) override { return heap_caps_malloc(size, (CROSSINK_TAILNET_TLS_PSRAM ? MALLOC_CAP_SPIRAM : MALLOC_CAP_INTERNAL) | MALLOC_CAP_8BIT); }
  void deallocate(void* ptr) override { heap_caps_free(ptr); }
  void* reallocate(void* ptr, size_t size) override {
    return heap_caps_realloc(ptr, size, (CROSSINK_TAILNET_TLS_PSRAM ? MALLOC_CAP_SPIRAM : MALLOC_CAP_INTERNAL) | MALLOC_CAP_8BIT);
  }
};
PsramAllocator psram;

// The sleep sync, the background sync (0022) and the catalog's revalidation run
// on their own tasks.
std::recursive_mutex s_lock;
std::map<TaskHandle_t, Mode> modes;
Mode modeForTask() {
  const auto it = modes.find(xTaskGetCurrentTaskHandle());
  return it == modes.end() ? Mode::Open : it->second;
}
uint64_t sdBytes = 0, planBytes = 0;
bool usageKnown = false;
#ifdef SIMULATOR
unsigned repliesSinceClear = 0;
#endif
orbify::mirror::Stop stopReason = orbify::mirror::Stop::None;
bool s_loaded = false;
Index s_index;
#if !CROSSINK_TAILNET_TLS_PSRAM
orbify::cache::UsageLedger usageLedger;
orbify::cache::RevisionSnapshot externalUsage;
std::atomic<uint32_t> externalRevision{0};
constexpr const char* USAGE_PENDING="/.crosspoint/bookorbit-cache/usage.pending";
constexpr const char* REFERENCE_LOG="/.crosspoint/bookorbit-cache/refs-v2.log";
std::atomic<uint64_t> referenceRevision{0};std::atomic<unsigned> referenceReaders{0};
#endif
// Only the three loaded browser windows need virtual-source stamps in RAM.
struct WindowStamp {uint32_t hash=0;Freshness value;};
WindowStamp windowStamps[3];size_t nextWindowStamp=0;

uint32_t nowSeconds() {
  const time_t t = time(nullptr);
  return t >= static_cast<time_t>(MIN_PLAUSIBLE_EPOCH) ? static_cast<uint32_t>(t) : 0;
}

uint32_t currentOwner() {
  return orbify::ownerKey(BOOKORBIT_STORE.getBaseUrl().c_str(), BOOKORBIT_STORE.getUsername().c_str());
}

std::string entryPath(const uint32_t hash) {
  char path[64];
  snprintf(path, sizeof(path), "%s/%02lx/%08lx.json", DIR, static_cast<unsigned long>(hash >> 24),
           static_cast<unsigned long>(hash));
  return path;
}

#if !CROSSINK_TAILNET_TLS_PSRAM
orbify::cache::DirectorySet entryDirectories;
bool legacyPossible=true;
bool ensureEntryDirectory(uint32_t hash){return entryDirectories.ensure(uint8_t(hash>>24),[&]{
  const auto path=entryPath(hash);const auto directory=path.substr(0,path.find_last_of('/'));
  return Storage.mkdir(directory.c_str())||Storage.exists(directory.c_str());
});}
#endif
std::string pathOf(const std::string& url) {
  const size_t scheme = url.find("://");
  const size_t start = url.find('/', scheme == std::string::npos ? 0 : scheme + 3);
  if (start == std::string::npos) return "/";
  const size_t end = url.find('?', start);
  return url.substr(start, end == std::string::npos ? std::string::npos : end - start);
}

bool readFile(const std::string& path, std::string& out, const size_t cap) {
  HalFile file;
  if (!Storage.exists(path.c_str()) && Storage.exists((path + ".bak").c_str()))
    Storage.rename((path + ".bak").c_str(), path.c_str());
  if (!Storage.exists(path.c_str()) || !Storage.openFileForRead(TAG, path, file)) return false;
  const size_t size = file.fileSize();
  if (size > cap) {
    file.close();
    return false;
  }
  out.resize(size);
  const int n = size ? file.read(&out[0], size) : 0;
  file.close();
  return n == static_cast<int>(size);
}

bool writeFile(const char* path, const std::string& data) {
  HalFile file;
  if (!Storage.openFileForWrite(TAG, path, file)) return false;
  const bool ok = file.write(data.data(), data.size()) == data.size();
  const bool synced = file.sync();
  file.close();
  return ok && synced;
}

bool replaceFile(const std::string& tmp,const std::string& path){
  return orbify::cache::replaceFile(Storage,tmp,path);
}

bool readDocument(const std::string& path, JsonDocument& doc) {
  HalFile file = Storage.open(path.c_str());
  if (!file) return false;
  char buffer[256];orbify::BufferedReader<HalFile> reader(file,buffer,sizeof(buffer));
  return !orbify::readJsonStream(doc, reader);
}
bool writeDocument(const std::string& path, JsonDocument& doc) {
  const auto tmp = path + ".tmp";
  HalFile file = Storage.open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC);
  if (!file) return false;
  const size_t expected = measureJson(doc);
  const bool ok = serializeJson(doc, file) == expected && file.sync();
  file.close();
  if (!ok) {
    Storage.remove(tmp.c_str());
    return false;
  }
  return replaceFile(tmp, path);
}

void save() {
  const std::string bytes = serializeIndex(s_index);
  if (writeFile(INDEX_TMP, bytes)) {
    Storage.remove(INDEX_PATH);
    Storage.rename(INDEX_TMP, INDEX_PATH);
  }
}

void wipe() {
#if !CROSSINK_TAILNET_TLS_PSRAM
  ++referenceRevision;usageLedger={};entryDirectories.reset();legacyPossible=false;
#endif
  Storage.removeDir(DIR);
  Storage.mkdir(DIR);
#if !CROSSINK_TAILNET_TLS_PSRAM
  writeFile("/.crosspoint/bookorbit-cache/record-format","1");
#endif
  for(auto& stamp:windowStamps)stamp={};
  s_index = Index{};
  s_index.owner = currentOwner();
}

// Each reply has one small CRC-protected sidecar on SD. A library-sized index
// never sits in internal RAM. The legacy index is migrated once; its covers
// remain bounded.
std::string metaPath(uint32_t hash) { return entryPath(hash) + ".idx"; }
bool loadLegacyEntry(uint32_t hash, IndexEntry& out) {
  std::string bytes;
  Index one;
  if (!readFile(metaPath(hash), bytes, 2048) ||
      !deserializeIndex(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), one) ||
      one.entries.size() != 1)
    return false;
  out = std::move(one.entries[0]);
  const auto path = entryPath(hash);
  if (!Storage.exists(path.c_str()) && Storage.exists((path + ".bak").c_str()))
    Storage.rename((path + ".bak").c_str(), path.c_str());
  return out.hash == hash && Storage.exists(entryPath(hash).c_str());
}
#if !CROSSINK_TAILNET_TLS_PSRAM
struct ReplyLocation {std::string path;uint32_t offset=0,length=0;bool record=false;};
struct ReplyFile {
  HalFile handle;uint32_t base=0,length=0,at=0;
  size_t fileSize()const{return length;}size_t position()const{return at;}
  bool seekSet(size_t n){if(n>length||!handle.seekSet(uint64_t(base)+n))return false;at=uint32_t(n);return true;}
  int read(void* out,size_t n){if(OrbifyMirror::cancelCatalogRequest())return -1;n=std::min<size_t>(n,length-at);if(!n)return 0;
    if(handle.position()!=uint64_t(base)+at&&!handle.seekSet(uint64_t(base)+at))return -1;
    const int got=handle.read(out,n);if(got>0)at+=uint32_t(got);return got;}
  int read(){uint8_t byte;return read(&byte,1)==1?byte:-1;}
  void close(){handle.close();}
};
std::string recordPath(uint32_t hash){return entryPath(hash)+".rec";}
std::string entryMetadata(const IndexEntry& entry){Index one;one.owner=currentOwner();one.clock=s_index.clock;one.entries.push_back(entry);return serializeIndex(one);}
bool decodeMetadata(const orbify::cache::record::Header& header,IndexEntry& out){
  Index one;
  if(!deserializeIndex(header.metadata(),header.metadataSize(),one)||one.owner!=currentOwner()||one.entries.size()!=1)return false;
  out=std::move(one.entries[0]);
  if(out.hash!=orbify::cache::record::get32(header.bytes.data()+12)||out.bytes!=header.length())return false;
  s_index.clock=std::max(s_index.clock,one.clock);return true;
}
bool loadEntry(uint32_t hash,IndexEntry& out,ReplyLocation* where=nullptr,ReplyFile* source=nullptr){
  const auto path=recordPath(hash);HalFile file;
  if(Storage.openFileForRead(TAG,path,file)){
    orbify::cache::record::Header header;
    if(orbify::cache::record::load(file,currentOwner(),hash,header,true)&&decodeMetadata(header,out)){
      if(where)*where={path,header.offset(),header.length(),true};
      if(source){source->handle=std::move(file);source->base=header.offset();source->length=header.length();source->at=0;}
      return true;
    }
    file.close();
  }
  if(!loadLegacyEntry(hash,out))return false;legacyPossible=true;
  if(where)*where={entryPath(hash),0,0,false};
  if(source){
    if(!Storage.openFileForRead(TAG,entryPath(hash),source->handle))return false;
    source->base=0;source->length=source->handle.fileSize();source->at=0;
  }
  return true;
}
// -1: legacy metadata; 0: failed update; 1: durable modern metadata.
int saveRecordMetadata(const IndexEntry& entry){
  HalFile file=Storage.open(recordPath(entry.hash).c_str(),O_RDWR);
  if(!file)return -1;orbify::cache::record::Header header;
  if(!orbify::cache::record::load(file,currentOwner(),entry.hash,header,true))return -1;
  if(entry.bytes!=header.length())return 0;
  const bool ok=orbify::cache::record::metadata(file,header,currentOwner(),entry.hash,[&](uint32_t hash,uint8_t* out,size_t capacity,size_t& size){
    auto value=entry;value.replyHash=hash;const auto bytes=entryMetadata(value);size=bytes.size();
    if(size>capacity)return false;std::memcpy(out,bytes.data(),size);return true;
  });
  const bool closed=file.close();return ok&&closed?1:0;
}
bool readReply(uint32_t hash,JsonDocument& out){
  IndexEntry entry;ReplyFile file;if(!loadEntry(hash,entry,nullptr,&file))return false;
  char buffer[256];orbify::BufferedReader<ReplyFile> reader(file,buffer,sizeof(buffer));return !orbify::readJsonStream(out,reader);
}
#else
bool loadEntry(uint32_t hash,IndexEntry& out){return loadLegacyEntry(hash,out);}
#endif
uint64_t fileBytes(const std::string& path) {
  HalFile file = Storage.open(path.c_str());
  return file ? file.fileSize64() : 0;
}
bool saveEntry(const IndexEntry& entry) {
#if !CROSSINK_TAILNET_TLS_PSRAM
  const auto modern=saveRecordMetadata(entry);if(modern>=0)return modern!=0;
#endif
  Index one;
  one.entries.push_back(entry);
  const auto bytes = serializeIndex(one);
  const auto path = metaPath(entry.hash), tmp = path + ".tmp";
#if !CROSSINK_TAILNET_TLS_PSRAM
  if(!ensureEntryDirectory(entry.hash))return false;
#else
  Storage.mkdir(path.substr(0, path.find_last_of('/')).c_str());
#endif
  if (!writeFile(tmp.c_str(), bytes)) return false;
  const uint64_t before = fileBytes(path);
  const bool ok = replaceFile(tmp, path);
  if (ok) sdBytes = sdBytes - std::min(sdBytes, before) + bytes.size();
  return ok;
}
template <class Visit>
void entriesIn(const char* directory, Visit& visit, bool root = false) {
  HalFile dir = Storage.open(directory);
  while (HalFile file = dir.openNextFile()) {
    char name[80]{};
    file.getName(name, sizeof(name));
    const bool directoryEntry = file.isDirectory();
    file.close();
    if (root && directoryEntry && strlen(name) == 2) {
      const auto path = std::string(directory) + "/" + name;
      entriesIn(path.c_str(), visit);
      continue;
    }
    unsigned long hash;
    if(strlen(name)!=17||sscanf(name,"%8lx",&hash)!=1)continue;
#if !CROSSINK_TAILNET_TLS_PSRAM
    const bool modern=std::string(name+8)==".json.rec";
    if(!modern&&std::string(name+8)!=".json.idx")continue;
    IndexEntry entry;ReplyLocation where;
    if(loadEntry(uint32_t(hash),entry,&where)&&where.record==modern)visit(entry);
#else
    if(std::string(name+8)!=".json.idx")continue;
    IndexEntry entry;if(loadEntry(uint32_t(hash),entry))visit(entry);
#endif
  }
}
template <class Visit>
void eachEntry(Visit visit) {
  entriesIn(DIR, visit, true);
}
uint64_t directoryBytes(const char* directory) {
  if(!Storage.exists(directory))return 0;
  uint64_t bytes = 0;
  HalFile dir = Storage.open(directory);
  while (HalFile file = dir.openNextFile())
    if (!file.isDirectory()) bytes += file.fileSize64();
  return bytes;
}
#if CROSSINK_TAILNET_TLS_PSRAM
void saveUsage() {
  constexpr const char* path = "/.crosspoint/bookorbit-cache/usage";
  constexpr const char* tmp = "/.crosspoint/bookorbit-cache/usage.tmp";
  usageKnown = writeFile(tmp, std::to_string(sdBytes) + "\n" + std::to_string(~sdBytes) + "\n") &&
               replaceFile(tmp, path);
  if (!usageKnown) stopReason = orbify::mirror::Stop::Io;
}
#else
void saveUsage(bool force=false) {
  constexpr const char* path = "/.crosspoint/bookorbit-cache/usage";
  constexpr const char* tmp = "/.crosspoint/bookorbit-cache/usage.tmp";
  auto snapshot=[&]{return writeFile(tmp,std::to_string(sdBytes)+"\n"+std::to_string(~sdBytes)+"\n")&&replaceFile(tmp,path);};
#if !CROSSINK_TAILNET_TLS_PSRAM
  usageKnown=usageLedger.save(modeForTask()==Mode::Full,force,snapshot,[]{return !Storage.exists(USAGE_PENDING)||Storage.remove(USAGE_PENDING);});
#else
  (void)force;usageKnown=snapshot();
#endif
  if (!usageKnown) stopReason = orbify::mirror::Stop::Io;
}
#endif

uint64_t treeBytes(const char* directory) {
  uint64_t bytes = 0;
  HalFile dir = Storage.open(directory);
  while (HalFile file = dir.openNextFile()) {
    if (!file.isDirectory())
      bytes += file.fileSize64();
    else {
      char name[80]{};
      file.getName(name, sizeof(name));
      file.close();
      const auto path = std::string(directory) + "/" + name;
      bytes += treeBytes(path.c_str());
    }
  }
  return bytes;
}
void measureUsage() {
  if (usageKnown) return;
  sdBytes = treeBytes(DIR);
  saveUsage();
}
uint64_t extraBytes() {
  auto scan=[] {return directoryBytes("/.crosspoint/bookorbit_home")+directoryBytes("/.crosspoint/orbify_sleep");};
#if !CROSSINK_TAILNET_TLS_PSRAM
  const auto fixed=modeForTask()==Mode::Full?externalUsage.get(externalRevision.load(),scan):scan();
#else
  const auto fixed=scan();
#endif
  return planBytes+OrbifyBulk::bytes()+fixed;
}
uint64_t freeBytes() {
#ifdef BOOKSYNC_REFRESH_PROFILE
  RefreshProfile::FreeSpace profileFreeSpace;
#endif
#ifdef SIMULATOR
  if (const char* count = std::getenv("ORBIFY_SIM_SD_FULL_AFTER"))
    if (repliesSinceClear >= strtoul(count, nullptr, 10)) return orbify::mirror::SD_MARGIN - 1;
  if (const char* value = std::getenv("ORBIFY_SIM_SD_FREE_BYTES")) return strtoull(value, nullptr, 10);
#endif
  const auto total = Storage.totalBytes(), used = Storage.usedBytes();
  return total > used ? total - used : 0;
}
uint32_t hashReply(const std::string& path, uint32_t hash);
Index& index() {
  if (!s_loaded) {
    s_loaded = true;
#if !CROSSINK_TAILNET_TLS_PSRAM
    const bool newDirectory=!Storage.exists(DIR);
#endif
    Storage.mkdir(DIR);
    std::string bytes;
    if (!readFile(INDEX_PATH, bytes, MAX_INDEX_BYTES) ||
        !deserializeIndex(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), s_index)) {
      s_index = Index{};
      s_index.owner = currentOwner();
    }
    for (const auto& entry : s_index.entries) {
      const auto path = entryPath(entry.hash);
      Storage.mkdir(path.substr(0, path.find_last_of('/')).c_str());
      char legacy[96];
      snprintf(legacy, sizeof(legacy), "%s/%08lx.json", DIR, static_cast<unsigned long>(entry.hash));
      if (Storage.exists(legacy) && !Storage.exists(path.c_str())) Storage.rename(legacy, path.c_str());
      saveEntry(entry);
      hashReply(path, entry.hash);  // one-time reverse references for the legacy cache
    }
    s_index.entries.clear();
    save();
    std::string usage;
    unsigned long long value = 0, inverse = 0;
    usageKnown = readFile("/.crosspoint/bookorbit-cache/usage", usage, 64) &&
                 sscanf(usage.c_str(), "%llu\n%llu", &value, &inverse) == 2 &&
                 (value ^ inverse) == UINT64_MAX;
#if !CROSSINK_TAILNET_TLS_PSRAM
    usageKnown=usageKnown&&!Storage.exists(USAGE_PENDING);
#endif
    sdBytes = usageKnown ? value : 0;
#if !CROSSINK_TAILNET_TLS_PSRAM
    if(newDirectory)writeFile("/.crosspoint/bookorbit-cache/record-format","1");
    legacyPossible=!Storage.exists("/.crosspoint/bookorbit-cache/record-format");
#endif
  }
  if (s_index.owner != currentOwner()) {
    wipe();
    sdBytes = 0;
    saveUsage();
    save();
  }
  return s_index;
}
bool isHome(const std::string& url) { return pathOf(url).find("/catalog/dashboard") != std::string::npos; }

std::string refsPath(int64_t id) {
  char path[112];
  snprintf(path, sizeof(path), "%s/refs/%02x/%lld", DIR, static_cast<unsigned>(id & 255),
           static_cast<long long>(id));
  return path;
}
void rememberBooks(JsonVariantConst value, uint32_t hash) {
  if (value.is<JsonObjectConst>()) {
    const auto object = value.as<JsonObjectConst>();
    const auto id = object["id"].as<int64_t>();
    if (id > 0 && (!object["authors"].isUnbound() || !object["title"].isUnbound())) {
      const auto path = refsPath(id);
      Storage.mkdir(path.substr(0, path.find_last_of('/')).c_str());
      char row[16];
      snprintf(row, sizeof(row), "%08lx\n", static_cast<unsigned long>(hash));
      bool present = false;
      HalFile existing = Storage.open(path.c_str());
      char line[10]{},buffer[256];orbify::BufferedReader<HalFile> refsReader(existing,buffer,sizeof(buffer));
      while(existing&&refsReader.readBytes(line,9)==9)
        if (strncmp(line, row, 9) == 0) {
          present = true;
          break;
        }
      existing.close();
      if (!present) {
        HalFile refs = Storage.open(path.c_str(), O_WRONLY | O_CREAT | O_APPEND);
        if (!refs || refs.write(row, 9) != 9 || !refs.sync())
          stopReason = orbify::mirror::Stop::Io;
        else
          sdBytes += 9;
      }
    }
    for (JsonPairConst field : object) rememberBooks(field.value(), hash);
  } else if (value.is<JsonArrayConst>()) {
    for (JsonVariantConst item : value.as<JsonArrayConst>()) rememberBooks(item, hash);
  }
}

// canonicalHash of the reply in `path` (0 when it does not parse).
#if !CROSSINK_TAILNET_TLS_PSRAM
bool repairReferenceTail(){
  using Page=orbify::cache::ReferencePage;HalFile source=Storage.open(REFERENCE_LOG);if(!source)return false;
  const auto length=source.fileSize(),keep=length-length%sizeof(Page);if(length==keep)return true;
  const auto budget=orbify::mirror::budget(sdBytes+extraBytes(),0,keep+4096ULL,OrbifySettings::storageBytes(),freeBytes());
  if(budget!=orbify::mirror::Stop::None){stopReason=budget;return false;}
  const auto temporary=std::string(REFERENCE_LOG)+".repair";HalFile output;if(!Storage.openFileForWrite(TAG,temporary,output))return false;
  char buffer[2048];orbify::BufferedReader<HalFile> input(source,buffer,sizeof(buffer));
  for(size_t n=0;n<keep/sizeof(Page);++n){Page page;if(input.readBytes(reinterpret_cast<char*>(&page),sizeof(page))!=sizeof(page)||!page.valid()||output.write(&page,sizeof(page))!=sizeof(page))return false;}
  const bool ok=output.sync();source.close();output.close();if(!ok||!replaceFile(temporary,REFERENCE_LOG))return false;
  usageKnown=false;measureUsage();++referenceRevision;return true;
}
bool appendReferencePage(orbify::cache::ReferencePage& page){
  if(page.empty())return true;page.seal();
  HalFile file=Storage.open(REFERENCE_LOG,O_WRONLY|O_CREAT|O_APPEND);
  if(!file){stopReason=orbify::mirror::Stop::Io;return false;}
  if(file.fileSize()%sizeof(page)){file.close();if(!repairReferenceTail()){stopReason=orbify::mirror::Stop::Io;return false;}file=Storage.open(REFERENCE_LOG,O_WRONLY|O_APPEND);if(!file)return false;}
  const bool ok=file.write(&page,sizeof(page))==sizeof(page)&&file.sync();file.close();++referenceRevision;
  if(ok)sdBytes+=sizeof(page);else {usageKnown=false;stopReason=orbify::mirror::Stop::Io;}return ok;
}
template<class Visit> void eachReferencePage(int64_t id,const Visit& visit){
  HalFile file;size_t count=0;
  {std::lock_guard<std::recursive_mutex> guard(s_lock);file=Storage.open(REFERENCE_LOG);if(!file)return;count=file.fileSize()/sizeof(orbify::cache::ReferencePage);++referenceReaders;}
  struct Done{~Done(){--referenceReaders;}} done;
  char buffer[2048];orbify::BufferedReader<HalFile> input(file,buffer,sizeof(buffer));
  if(!orbify::cache::visitReferencePages(count,[&](auto& page){return input.readBytes(reinterpret_cast<char*>(&page),sizeof(page))==sizeof(page);},id,[&](uint32_t hash){visit(hash);return true;}))
    stopReason=orbify::mirror::Stop::Io;
}
bool compactReferences(bool (*cancelled)(),const std::function<void(unsigned)>& progress){
  HalFile source;size_t bytes=0;uint64_t revision;
  {std::lock_guard<std::recursive_mutex> guard(s_lock);if(!Storage.exists(REFERENCE_LOG))return true;source=Storage.open(REFERENCE_LOG);if(!source){stopReason=orbify::mirror::Stop::Io;return false;}bytes=source.fileSize();revision=referenceRevision.load();}
  using Page=orbify::cache::ReferencePage;if(!bytes)return true;if(bytes%sizeof(Page)){stopReason=orbify::mirror::Stop::Io;return false;}
  constexpr unsigned caps=MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT;
  const size_t free=heap_caps_get_free_size(caps),block=heap_caps_get_largest_free_block(caps);
  // Small independent blocks also fit the approved fragmented C3 reserve.
  // Keep 32 KiB free plus 8 KiB for allocation headers and file wrappers.
#ifdef SIMULATOR
  constexpr size_t reserve=8192+4096; // existing native C3 prepaid-reserve floor
#else
  constexpr size_t reserve=32768+8192; // unchanged device gate plus wrappers
#endif
  size_t capacity=free>reserve?std::min<size_t>(256,(free-reserve)/sizeof(Page))/4*4:0;
#ifndef SIMULATOR
  // The device gate also preserves a 16 KiB contiguous block. Native C3
  // stress tests intentionally admit many independent 2 KiB fragments.
  capacity=std::min(capacity,block>18432?(block-18432)/sizeof(Page)/4*4:0);
#endif
  if(capacity<8||block<sizeof(Page)*4+1024){OrbifyHeap::noteBulkMemoryFailure();return false;}
  struct Scratch {
    Page* chunks[64]{};
    Page& operator[](size_t n)const{return chunks[n/4][n%4];}
    ~Scratch(){for(auto* p:chunks)if(p)heap_caps_free(p);}
  } scratch;
  for(size_t n=0;n<capacity/4;++n){
    scratch.chunks[n]=static_cast<Page*>(heap_caps_malloc(sizeof(Page)*4,caps));
    if(!scratch.chunks[n]){OrbifyHeap::noteBulkMemoryFailure();return false;}
    for(unsigned i=0;i<4;++i)new(scratch.chunks[n]+i) Page;
  }
  unsigned partitions=1;
  while(partitions<1024&&partitions<(bytes/sizeof(Page)+capacity-1)/capacity*2)partitions*=2;
  const auto budget=orbify::mirror::budget(sdBytes+extraBytes(),0,bytes+4096ULL,OrbifySettings::storageBytes(),freeBytes());
  if(budget!=orbify::mirror::Stop::None){stopReason=budget;return false;}
  const auto temporary=std::string(REFERENCE_LOG)+".compact";HalFile output;if(!Storage.openFileForWrite(TAG,temporary,output))return false;
  char readBuffer[2048];uint8_t writeBuffer[2048];orbify::BufferedReader<HalFile> input(source,readBuffer,sizeof(readBuffer));
  orbify::bulk::BufferedSink<HalFile> sink(output,writeBuffer,sizeof(writeBuffer));size_t next=0;
  const bool ok=orbify::cache::compactReferencePages(bytes/sizeof(Page),scratch,capacity,[&](size_t n,Page& page){
    if(!n){if(!source.seekSet(0))return false;input.invalidate();next=0;}
    if(n!=next++)return false;return input.readBytes(reinterpret_cast<char*>(&page),sizeof(page))==sizeof(page);
  },[&](const Page& page){return sink.write(reinterpret_cast<const uint8_t*>(&page),sizeof(page))==sizeof(page);},[&]{return (cancelled&&cancelled())||referenceRevision.load()!=revision;},[&](size_t done,size_t total){if(!sink.flush())return false;OrbifyMirror::catalogStep(3,done,total);progress(90+done*9/total);return true;},partitions);
  source.close();const bool synced=ok&&sink.flush()&&output.sync();const auto kept=output.fileSize();output.close();
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  if(referenceRevision.load()!=revision||referenceReaders.load()){Storage.remove(temporary.c_str());return true;}
  if(!synced){Storage.remove(temporary.c_str());stopReason=orbify::mirror::Stop::Io;return false;}
  if(!replaceFile(temporary,REFERENCE_LOG))return false;
  sdBytes=sdBytes-std::min<uint64_t>(sdBytes,bytes)+kept;saveUsage();return true;
}
#endif

uint32_t hashReply(const std::string& path, uint32_t hash) {
#if !CROSSINK_TAILNET_TLS_PSRAM
  HalFile raw;if(!Storage.openFileForRead(TAG,path,raw))return 0;
  uint32_t value=2166136261u;uint8_t chunk[256];int got;
  while((got=raw.read(chunk,sizeof(chunk)))>0)for(int i=0;i<got;++i)value=(value^chunk[i])*16777619u;
  raw.close();
  // Keep write-through book references without retaining the entire reply.
  HalFile input;orbify::cache::ReferencePage references;references.hash=hash;bool array=false;
  if(Storage.openFileForRead(TAG,path,input)&&orbify::cache::visitReferenceIds(input,&psram,reinterpret_cast<char*>(chunk),sizeof(chunk),[&](JsonVariantConst row){const auto id=row["id"].as<int64_t>();if(id>0&&!row["title"].isUnbound())references.add(id);},&array)&&array)
    appendReferencePage(references);
  return value;
#else
  HalFile file;
  if (!Storage.openFileForRead(TAG, path, file)) return 0;
  JsonDocument doc(&psram);
  char buffer[256];orbify::BufferedReader<HalFile> reader(file,buffer,sizeof(buffer));
  const DeserializationError error = orbify::readJsonStream(doc, reader);
  file.close();
  if (!error) rememberBooks(doc.as<JsonVariantConst>(), hash);
  return error ? 0 : canonicalHash(doc.as<JsonVariantConst>());
#endif
}


#if !CROSSINK_TAILNET_TLS_PSRAM
// A payload and its metadata share one open file and one commit sync.
// Readers hold s_lock and verify the body before choosing the newest header.
struct Payload {
  void* context;size_t length;bool good;
  bool (*copy)(void*,orbify::cache::record::Sink<HalFile>&);
  void (*close)(void*);
};
template<class Body> Payload payload(Body& body){return {&body,body.length,body.valid(),
  [](void* source,orbify::cache::record::Sink<HalFile>& sink){return static_cast<Body*>(source)->copy(sink);},
  [](void* source){static_cast<Body*>(source)->close();}};}
bool storeRecord(IndexEntry& entry,const Payload& body,ReferencePage* references,uint8_t* buffer,size_t capacity){
  if(!body.good||!buffer||!capacity)return false;
  index();measureUsage();
  if(!usageLedger.before(true,[]{return writeFile(USAGE_PENDING,"1");})){
    stopReason=orbify::mirror::Stop::Io;return false;
  }
  struct Failure {bool complete=false;~Failure(){if(!complete)usageKnown=false;}} failure;
  if(!ensureEntryDirectory(entry.hash)){stopReason=orbify::mirror::Stop::Io;return false;}
  const auto path=recordPath(entry.hash);
  HalFile output=Storage.open(path.c_str(),O_RDWR|O_CREAT);
  if(!output){stopReason=orbify::mirror::Stop::Io;return false;}
  orbify::cache::record::Header header;
  orbify::cache::record::load(output,currentOwner(),entry.hash,header,true,buffer,capacity);
  if(header.ioError){stopReason=orbify::mirror::Stop::Io;return false;}
  // Old-format replies remain readable until the modern header is durable.
  // Their physical bytes are retired only after publication, never beforehand.
  uint64_t legacyBody=0,legacyMeta=0;
  const auto oldPath=entryPath(entry.hash),oldMeta=metaPath(entry.hash);
  if(!header.valid&&legacyPossible&&Storage.exists(oldMeta.c_str())){
    legacyBody=fileBytes(oldPath);legacyMeta=fileBytes(oldMeta);
  }
  const uint64_t physicalBefore=output.fileSize();
  const bool ok=orbify::cache::record::write(output,header,currentOwner(),entry.hash,uint32_t(body.length),
    [&](auto& sink){const bool copied=body.copy(body.context,sink);body.close(body.context);return copied&&!OrbifyMirror::cancelCatalogRequest();},
    [&](uint32_t hash,uint8_t* out,size_t cap,size_t& length){
      entry.bytes=uint32_t(body.length);entry.replyHash=hash;const auto bytes=entryMetadata(entry);length=bytes.size();
      if(length>cap)return false;std::memcpy(out,bytes.data(),length);return true;
    },[&](uint64_t before,uint64_t after){
      // The old payload is still on disk throughout this transaction. Both
      // configured usage and physical free-space admission include that peak.
      stopReason=orbify::mirror::budget(sdBytes+extraBytes(),before,after+4096ULL,OrbifySettings::storageBytes(),freeBytes());
      return stopReason==orbify::mirror::Stop::None;
    },[&]{return !OrbifyMirror::cancelCatalogRequest()&&(!references||appendReferencePage(*references));});
  const auto physicalAfter=output.fileSize();const bool closed=output.close();body.close(body.context);
  if(!ok||!closed){if(!OrbifyMirror::cancelCatalogRequest()&&stopReason==orbify::mirror::Stop::None)stopReason=orbify::mirror::Stop::Io;return false;}
  sdBytes+=physicalAfter-physicalBefore;
  if(legacyBody&&Storage.remove(oldPath.c_str()))sdBytes-=std::min<uint64_t>(sdBytes,legacyBody);
  if(legacyMeta&&Storage.remove(oldMeta.c_str()))sdBytes-=std::min<uint64_t>(sdBytes,legacyMeta);
  saveUsage();failure.complete=stopReason==orbify::mirror::Stop::None;
#ifdef SIMULATOR
  ++repliesSinceClear;
#endif
  return failure.complete;
}
template<class Body>
bool storeFetched(const Lookup& lookup,const std::string& url,const JsonDocument& parsed,Body& body,uint8_t* buffer,size_t capacity){
  IndexEntry entry;entry.hash=lookup.hash;entry.fetchedAt=entry.validatedAt=nowSeconds();entry.usedAt=++index().clock;
  entry.url=url.size()<=255?url:std::string();
  ReferencePage page;page.hash=entry.hash;
  if(pathOf(url).find("/catalog/books")!=std::string::npos)
    for(JsonObjectConst row:parsed["items"].as<JsonArrayConst>()){const auto id=row["id"].as<int64_t>();if(id>0)page.add(id);}
  const bool ok=storeRecord(entry,payload(body),page.empty()?nullptr:&page,buffer,capacity);
  if(ok&&modeForTask()!=Mode::Full)OrbifyBulk::noteObserved(url,lookup.bulkGeneration);
  return ok;
}
template<class Mutate> struct MutationBody {
  ReplyFile& input;const Mutate& mutate;size_t length;
  bool valid()const{return length>0;}void close(){input.close();}
  template<class Out> bool copy(Out& out){const auto result=orbify::rewriteItems(input,out,&psram,mutate);return result.ok&&result.changed&&result.bytes==length;}
};
template<class Mutate>
bool streamReply(IndexEntry& entry,const Mutate& mutate,bool& handled){
  ReplyFile source;IndexEntry loaded;if(!loadEntry(entry.hash,loaded,nullptr,&source)){handled=true;return false;}
  struct CountOnly {size_t write(const uint8_t*,size_t n){return n;}} count;
  const auto plan=orbify::rewriteItems(source,count,&psram,mutate);handled=plan.located;
  if(!handled||!plan.ok||!plan.changed)return false;
  uint8_t buffer[512];MutationBody<Mutate> body{source,mutate,plan.bytes};
  return storeRecord(entry,payload(body),nullptr,buffer,sizeof(buffer));
}
bool storeDocument(IndexEntry& entry,JsonDocument& doc){
  uint8_t buffer[512];orbify::cache::body::Json body(doc.as<JsonVariantConst>(),buffer,sizeof(buffer));
  return storeRecord(entry,payload(body),nullptr,buffer,sizeof(buffer));
}
#endif

}  // namespace

ScopedMode::ScopedMode(const Mode mode) {
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  if(mode!=Mode::Open)for(auto& stamp:windowStamps)stamp={};
  previous = modeForTask();
  modes[xTaskGetCurrentTaskHandle()] = mode;
#if !CROSSINK_TAILNET_TLS_PSRAM
  if(mode==Mode::Full)externalUsage.reset();
#endif
}
ScopedMode::~ScopedMode() {
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  if (previous == Mode::Open)
    modes.erase(xTaskGetCurrentTaskHandle());
  else
    modes[xTaskGetCurrentTaskHandle()] = previous;
}
#if !CROSSINK_TAILNET_TLS_PSRAM
std::unique_lock<std::recursive_mutex> lockForRead(){return std::unique_lock<std::recursive_mutex>(s_lock);}
uint32_t savedKey(const std::string& path){
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  return keyHash(keyForUrl(BOOKORBIT_STORE.getUsername(),"GET",BOOKORBIT_STORE.getBaseUrl()+path));
}
uint32_t ownerKey(){return currentOwner();}
uint32_t clock(){std::lock_guard<std::recursive_mutex> guard(s_lock);return index().clock;}
bool newerThan(const std::string& url,uint32_t stamp){
  std::lock_guard<std::recursive_mutex> guard(s_lock);index();IndexEntry entry;
  return loadEntry(keyHash(keyForUrl(BOOKORBIT_STORE.getUsername(),"GET",url)),entry)&&entry.usedAt>stamp;
}
bool admitWrite(uint64_t replacing,uint64_t incoming){
  std::lock_guard<std::recursive_mutex> guard(s_lock);index();measureUsage();
  stopReason=orbify::mirror::budget(sdBytes+extraBytes(),replacing,incoming+4096ULL,OrbifySettings::storageBytes(),freeBytes());
  return stopReason==orbify::mirror::Stop::None;
}
bool readSavedPage(uint32_t hash,JsonVariantConst filter,JsonDocument& out){
  std::lock_guard<std::recursive_mutex> guard(s_lock);index();IndexEntry entry;ReplyFile file;
  if(!loadEntry(hash,entry,nullptr,&file))return false;
  char buffer[256];orbify::BufferedReader<ReplyFile> reader(file,buffer,sizeof(buffer));
  const auto error=orbify::readJsonStream(out,reader,filter);
  if(error==DeserializationError::NoMemory)OrbifyHeap::noteBulkMemoryFailure();
  return !error&&out.is<JsonObject>()&&!out.overflowed();
}
bool visitSavedRows(uint32_t hash,const std::function<bool(JsonObjectConst)>& visit){
  std::lock_guard<std::recursive_mutex> guard(s_lock);index();IndexEntry entry;ReplyFile file;
  if(!loadEntry(hash,entry,nullptr,&file))return false;
  char buffer[256];orbify::BufferedReader<ReplyFile> input(file,buffer,sizeof(buffer));
  orbify::JsonArrayStream<decltype(input)> rows(input);if(!rows.items())return false;
  JsonDocument row(&psram);
  return rows.each([&](auto& source,size_t){
    row.clear();const auto error=orbify::readJsonStream(row,source);
    if(error==DeserializationError::NoMemory)OrbifyHeap::noteBulkMemoryFailure();
    return !error&&row.is<JsonObject>()&&!row.overflowed()&&!OrbifyMirror::cancelCatalogRequest()&&visit(row.as<JsonObjectConst>());
  });
}

#endif
Mode currentMode() {
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  return modeForTask();
}

Lookup lookup(const std::string& url) {
  const std::lock_guard<std::recursive_mutex> guard(s_lock);
  Lookup l;
  if (OrbifyBulk::networkFetch()) { l.fetch = true; return l; }
  if (!BOOKORBIT_STORE.hasCredentials() || !isCacheable("GET", pathOf(url))) {
    l.fetch = true;
    return l;
  }
  l.cacheable = true;
  l.bulkGeneration = OrbifyBulk::generation();
  const std::string key = keyForUrl(BOOKORBIT_STORE.getUsername(), "GET", url);
  l.hash = keyHash(key);
  l.path = entryPath(l.hash);
  index();
#if !CROSSINK_TAILNET_TLS_PSRAM
  if(modeForTask()==Mode::Full){
    l.fetch=true;return l;
  }
#endif
  IndexEntry entry;
#if !CROSSINK_TAILNET_TLS_PSRAM
  ReplyLocation where;const IndexEntry* e=loadEntry(l.hash,entry,&where)?&entry:nullptr;
  l.hasEntry=e!=nullptr;if(e){l.path=where.path;l.offset=where.offset;l.length=where.length;}
#else
  const IndexEntry* e=loadEntry(l.hash,entry)?&entry:nullptr;
  l.hasEntry=e!=nullptr&&Storage.exists(l.path.c_str());
#endif
  if (l.hasEntry && !OrbifyBulk::detailCurrent(url,l.path)) l.hasEntry = false;
  if (modeForTask() == Mode::Open && !(l.hasEntry&&OrbifyBulk::wasObserved(url,l.bulkGeneration)) && OrbifyBulk::available(url,l.hasEntry)) {
    l.bulk = true; l.hasEntry = true; l.serve = true; l.fetch = false; l.cacheable = false;
    return l;
  }
  const bool offline = WiFi.status() != WL_CONNECTED;
  const uint32_t now = nowSeconds();
  const ReadPlan plan = planRead(l.hasEntry, l.hasEntry ? e->validatedAt : 0, now, modeForTask(), offline);
  l.serve = plan.serve;
  l.fetch = plan.fetch;
  if (l.hasEntry && modeForTask() == Mode::Open) l.fetch = false;
  // Without a clock the 60 s window can't be measured: online, ask the server.
  if (!l.hasEntry && !offline && now == 0) l.fetch = true;
  return l;
}

bool readWindow(const std::string& url, JsonVariantConst filter, JsonDocument& out) {
#if !CROSSINK_TAILNET_TLS_PSRAM
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  if(modeForTask()!=Mode::Open||!BOOKORBIT_STORE.hasCredentials()||!filter.is<JsonObjectConst>())return false;
  index();const auto account=BOOKORBIT_STORE.getUsername();IndexEntry exact;
  const bool hadExact=loadEntry(keyHash(keyForUrl(account,"GET",url)),exact);
  IndexEntry selected;
  const bool ok=orbify::catalog::readCachedSlice(url,[&](const std::string& source,size_t offset,size_t size,JsonDocument& doc){
    IndexEntry entry;ReplyFile file;if(!loadEntry(keyHash(keyForUrl(account,"GET",source)),entry,nullptr,&file))return false;
    if(hadExact&&std::make_pair(exact.fetchedAt,exact.usedAt)>=std::make_pair(entry.fetchedAt,entry.usedAt))return false;
    char buffer[256];if(!orbify::readJsonWindow(file,filter,offset,size,doc,buffer,sizeof(buffer)))return false;
    selected=entry;return true;
  },out);
  if(ok)windowStamps[nextWindowStamp++%3]={keyHash(keyForUrl(account,"GET",url)),{true,selected.validatedAt?selected.validatedAt:selected.fetchedAt,(selected.flags&FLAG_NOT_UPDATED)!=0}};
  return ok;
#else
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  if (modeForTask()!=Mode::Open || !BOOKORBIT_STORE.hasCredentials()) return false;
  index();
  IndexEntry exact;
  const auto account=BOOKORBIT_STORE.getUsername();
  const bool hadExact=loadEntry(keyHash(keyForUrl(account,"GET",url)),exact);
  std::pair<uint32_t,uint32_t> oldest{UINT32_MAX,UINT32_MAX};
  uint32_t validated=UINT32_MAX;bool notUpdated=false;
  JsonDocument window(&psram);
  const bool ok=orbify::catalog::readCachedWindow(url,[&](const std::string& source,JsonDocument& doc) {
    IndexEntry entry;
    if(!loadEntry(keyHash(keyForUrl(account,"GET",source)),entry) ||
       !readDocument(entryPath(entry.hash),doc) || !doc["items"].is<JsonArray>() ||
       (doc["size"]|size_t(100))!=orbify::catalog::FETCH_SIZE) return false;
    oldest=std::min(oldest,std::make_pair(entry.fetchedAt,entry.usedAt));
    validated=std::min(validated,entry.validatedAt?entry.validatedAt:entry.fetchedAt);
    notUpdated|=(entry.flags&FLAG_NOT_UPDATED)!=0;
    return true;
  },window,&psram);
  // A later explicit 20-row refresh wins over an older 100-row source.
  if(!ok || (hadExact && std::make_pair(exact.fetchedAt,exact.usedAt)>=oldest)) return false;
  out.clear();orbify::bulk::project(window.as<JsonVariantConst>(),filter,out.to<JsonVariant>());
  if(!out.overflowed())windowStamps[nextWindowStamp++%3]={keyHash(keyForUrl(account,"GET",url)),{true,validated,notUpdated}};
  OrbifyHeap::logHeap("after saved catalog window");
  return !out.overflowed();
#endif
}

bool finishReferences(bool (*cancelled)(),const std::function<void(unsigned)>& progress){
#if !CROSSINK_TAILNET_TLS_PSRAM
  if(!compactReferences(cancelled,progress))return false;
  const std::lock_guard<std::recursive_mutex> guard(s_lock);saveUsage(true);
  return usageKnown&&stopReason==orbify::mirror::Stop::None;
#else
  return true;
#endif
}

#if !CROSSINK_TAILNET_TLS_PSRAM
bool storeMemory(const Lookup& lookup,const std::string& url,const uint8_t* bytes,size_t length,const JsonDocument& parsed,uint8_t* buffer,size_t capacity){
  std::lock_guard<std::recursive_mutex> guard(s_lock);if(!lookup.cacheable)return false;
  orbify::cache::body::Memory input{bytes,length};
  if(pathOf(url).find("/catalog/books/")!=std::string::npos){
    orbify::cache::body::Detail<decltype(input)> body(input,parsed.as<JsonVariantConst>(),buffer,capacity);
    return storeFetched(lookup,url,parsed,body,buffer,capacity);
  }
  orbify::cache::body::Raw<decltype(input)> body{input,buffer,capacity,length};
  return storeFetched(lookup,url,parsed,body,buffer,capacity);
}
bool storeStream(const Lookup& lookup,const std::string& url,HalFile& input,size_t length,const JsonDocument& parsed,uint8_t* buffer,size_t capacity){
  std::lock_guard<std::recursive_mutex> guard(s_lock);if(!lookup.cacheable)return false;
  if(pathOf(url).find("/catalog/books/")!=std::string::npos){
    orbify::cache::body::Detail<HalFile> body(input,parsed.as<JsonVariantConst>(),buffer,capacity);
    return storeFetched(lookup,url,parsed,body,buffer,capacity);
  }
  if(pathOf(url).find("/catalog/books")!=std::string::npos){
    orbify::cache::body::List<HalFile> body(input,buffer,capacity,orbify::compactRankReply(url));
    return storeFetched(lookup,url,parsed,body,buffer,capacity);
  }
  orbify::cache::body::Raw<HalFile> body{input,buffer,capacity,length};
  return storeFetched(lookup,url,parsed,body,buffer,capacity);
}
#endif

bool storeReply(const Lookup& l, const std::string& url, const char* tmpPath,const JsonDocument* parsed,uint32_t rawHash) {
  const std::lock_guard<std::recursive_mutex> guard(s_lock);
  if (!l.cacheable) return false;
  Index& idx = index();
  HalFile probe;
  uint32_t bytes = 0;
  if (Storage.openFileForRead(TAG, tmpPath, probe)) {
    bytes = static_cast<uint32_t>(probe.fileSize());
    probe.close();
  }
  IndexEntry entry;
#if !CROSSINK_TAILNET_TLS_PSRAM
  const bool full=modeForTask()==Mode::Full;
  bool hadEntry;
  if(full){
    HalFile old=Storage.open(l.path.c_str());if(!old)old=Storage.open((l.path+".bak").c_str());
    hadEntry=bool(old);if(hadEntry){entry.hash=l.hash;entry.bytes=old.fileSize();}
  }
  else hadEntry=loadEntry(l.hash,entry);
#else
  const bool hadEntry=loadEntry(l.hash,entry);
#endif
  IndexEntry* e = hadEntry ? &entry : nullptr;
  measureUsage();
  stopReason = orbify::mirror::budget(sdBytes + extraBytes(), e ? e->bytes : 0, bytes + 4096ULL,
                                      OrbifySettings::storageBytes(), freeBytes());
  if (stopReason != orbify::mirror::Stop::None) {
    Storage.remove(tmpPath);
    return false;
  }
#if !CROSSINK_TAILNET_TLS_PSRAM
  if(!usageLedger.before(modeForTask()==Mode::Full,[]{return writeFile(USAGE_PENDING,"1");})){stopReason=orbify::mirror::Stop::Io;return false;}
  struct UsageFailure {bool complete=false;~UsageFailure(){if(!complete)usageKnown=false;}} usageFailure;
  uint32_t replyHash=rawHash;
  if(parsed){
    if(pathOf(url).find("/catalog/books")!=std::string::npos){
      orbify::cache::ReferencePage page;page.hash=l.hash;
      for(JsonObjectConst row:(*parsed)["items"].as<JsonArrayConst>()){const auto id=row["id"].as<int64_t>();if(id>0)page.add(id);}
      if(!appendReferencePage(page))return false;
    }
  }else replyHash=bytes<=MAX_REPLY_BYTES?hashReply(tmpPath,l.hash):0;
#else
  const uint32_t replyHash = bytes <= MAX_REPLY_BYTES ? hashReply(tmpPath, l.hash) : 0;
#endif
  if (stopReason != orbify::mirror::Stop::None) {
    Storage.remove(tmpPath);
    return false;
  }
  const uint32_t oldBytes = e ? e->bytes : 0;
  const Revalidated r = revalidate(200, e != nullptr, e ? e->replyHash : 0, replyHash);
#if !CROSSINK_TAILNET_TLS_PSRAM
  if(!ensureEntryDirectory(l.hash)){stopReason=orbify::mirror::Stop::Io;return false;}
#else
  Storage.mkdir(l.path.substr(0, l.path.find_last_of('/')).c_str());
#endif
  if (!replaceFile(tmpPath, l.path)) {
    LOG_ERR(TAG, "Couldn't keep the reply for %s", orbify::logging::endpoint(url));
    stopReason = orbify::mirror::Stop::Io;
    return false;
  }
  if (!e) {
    e = &entry;
    e->hash = l.hash;
  }
  const uint32_t now = nowSeconds();
  e->bytes = bytes;
  e->fetchedAt = now;
  e->validatedAt = now;
  e->usedAt = ++idx.clock;
  e->replyHash = replyHash;
  e->flags = 0;
  e->url = url.size() <= 255 ? url : std::string();
  if (!saveEntry(*e)) {
    stopReason = orbify::mirror::Stop::Io;
    return false;
  }
  sdBytes = sdBytes - std::min<uint64_t>(sdBytes, oldBytes) + bytes;
  saveUsage();
  if(modeForTask()!=Mode::Full)OrbifyBulk::noteObserved(url,l.bulkGeneration);
#ifdef SIMULATOR
  ++repliesSinceClear;
#endif
  if (r.changed&&modeForTask()!=Mode::Full) LOG_INF(TAG, "Changed on the server: %s", orbify::logging::endpoint(url));
#if !CROSSINK_TAILNET_TLS_PSRAM
  usageFailure.complete=stopReason==orbify::mirror::Stop::None;
#endif
  return r.changed;
}

void markNotUpdated(const Lookup& l) {
  const std::lock_guard<std::recursive_mutex> guard(s_lock);
  IndexEntry e;
  if (l.cacheable && loadEntry(l.hash, e)) {
    e.flags |= FLAG_NOT_UPDATED;
    saveEntry(e);
  }
}
void markUsed(const Lookup&) {}  // Opening a saved page makes no SD write and never revalidates it.

void afterWrite(const char* method, const std::string& url, const char* body, const size_t bodyLength,
                const int status) {
  if (!BOOKORBIT_STORE.hasCredentials()) return;
  JsonDocument payload;
  if (body && bodyLength) deserializeJson(payload, body, bodyLength);
  const WriteEffect effect = writeEffect(method, pathOf(url), status, payload.as<JsonVariantConst>());
  if (!effect.homeStale && effect.bookId <= 0) return;
  {
    std::lock_guard<std::recursive_mutex> guard(s_lock);
    index();
    if (effect.homeStale) {
      const auto homeUrl = BOOKORBIT_STORE.getBaseUrl() + "/plugin/catalog/dashboard";
      const auto homeHash = keyHash(keyForUrl(BOOKORBIT_STORE.getUsername(), "GET", homeUrl));
      IndexEntry home;
      if (loadEntry(homeHash, home)) {
        home.validatedAt = 0;
        saveEntry(home);
      }
    }
  }
  if (effect.bookId > 0) OrbifyBulk::patch(effect.bookId,effect.fields.as<JsonObjectConst>());
  unsigned patched = 0;
  const auto patch = [&](IndexEntry& e) {
    // A write visits only replies which list this book. Hold the cache mutex for
    // one reply, never for a library scan beside foreground cached navigation.
    std::lock_guard<std::recursive_mutex> guard(s_lock);
    const auto path = entryPath(e.hash);
#if !CROSSINK_TAILNET_TLS_PSRAM
    bool handled=false;
    const bool changed=streamReply(e,[&](JsonVariant row){return patchBook(row,effect.bookId,effect.fields.as<JsonObjectConst>());},handled);
    if(handled){if(changed)++patched;return;}
#endif
    JsonDocument doc(&psram);
    if (
#if !CROSSINK_TAILNET_TLS_PSRAM
        !readReply(e.hash,doc) ||
#else
        !readDocument(path, doc) ||
#endif
        !patchBook(doc.as<JsonVariant>(), effect.bookId, effect.fields.as<JsonObjectConst>()))
      return;
#if !CROSSINK_TAILNET_TLS_PSRAM
    if(storeDocument(e,doc))++patched;
#else
    if (writeDocument(path, doc)) {
      const auto bytes = measureJson(doc);
      sdBytes = sdBytes - std::min<uint64_t>(sdBytes, e.bytes) + bytes;
      e.bytes = static_cast<uint32_t>(bytes);
      e.replyHash = canonicalHash(doc.as<JsonVariantConst>());
      saveEntry(e);
      ++patched;
    }
#endif
  };
  if (effect.bookId > 0) {
#if !CROSSINK_TAILNET_TLS_PSRAM
    auto applyHash=[&](uint32_t hash){IndexEntry entry;{std::lock_guard<std::recursive_mutex> guard(s_lock);if(!loadEntry(hash,entry))return;}patch(entry);};
    applyHash(keyHash(keyForUrl(BOOKORBIT_STORE.getUsername(),"GET",BOOKORBIT_STORE.getBaseUrl()+BookOrbitCatalogClient::bookDetailPath(effect.bookId))));
    eachReferencePage(effect.bookId,applyHash);
#endif
    HalFile refs = Storage.open(refsPath(effect.bookId).c_str());
    char row[10]{};
    while (refs && refs.read(row, 9) == 9) {
      IndexEntry entry;
      {
        std::lock_guard<std::recursive_mutex> guard(s_lock);
        if (!loadEntry(static_cast<uint32_t>(strtoul(row, nullptr, 16)), entry)) continue;
      }
      patch(entry);
      delay(1);
    }
  }
  {
    std::lock_guard<std::recursive_mutex> guard(s_lock);
    saveUsage();
  }
  LOG_INF(TAG, "%s %s -> %d: %u saved replies patched%s", method, orbify::logging::endpoint(url), status, patched,
          effect.homeStale ? ", Home due" : "");
}

Freshness freshness(const std::string& url) {
  const std::lock_guard<std::recursive_mutex> guard(s_lock);
  Freshness f;
  if (!BOOKORBIT_STORE.hasCredentials()) return f;
  index();
  IndexEntry entry;
  const IndexEntry* e =
      loadEntry(keyHash(keyForUrl(BOOKORBIT_STORE.getUsername(), "GET", url)), entry) ? &entry : nullptr;
  if(OrbifyBulk::available(url,false)&&!(e&&OrbifyBulk::wasObserved(url,OrbifyBulk::generation()))) {
    f.saved=true;f.validatedAt=OrbifyBulk::savedAt();return f;
  }
  const auto hash=keyHash(keyForUrl(BOOKORBIT_STORE.getUsername(),"GET",url));
  for(const auto& stamp:windowStamps)if(stamp.hash==hash&&stamp.value.saved)return stamp.value;
  if (!e) return f;
  f.saved = true;
  f.validatedAt = e->validatedAt ? e->validatedAt : e->fetchedAt;
  f.notUpdated = (e->flags & FLAG_NOT_UPDATED) != 0;
  return f;
}

bool coverRecord(const int32_t bookId, CoverRecord& out) {
  const std::lock_guard<std::recursive_mutex> guard(s_lock);
  const CoverRecord* c = index().cover(bookId);
  if (!c) return false;
  out = *c;
  return true;
}

void coverStored(const int32_t bookId, const uint32_t version, const std::string& etag) {
  const std::lock_guard<std::recursive_mutex> guard(s_lock);
  Index& idx = index();
  CoverRecord* c = idx.cover(bookId);
  if (!c) {
    if (idx.covers.size() >= MAX_COVER_RECORDS) idx.covers.erase(idx.covers.begin());
    idx.covers.push_back({bookId, version, etag});
  } else {
    c->version = version;
    c->etag = etag;
  }
  save();
}

std::vector<int64_t> mergeRecent() {
  const std::lock_guard<std::recursive_mutex> guard(s_lock);
  index();
  JsonDocument recent(&psram);
  orbify::mirror::FacetQuery q;
  q.sort = "recently_updated";
  const auto url = BOOKORBIT_STORE.getBaseUrl() + orbify::mirror::booksPath(q, 1, 20, false);
  const uint32_t hash = keyHash(keyForUrl(BOOKORBIT_STORE.getUsername(), "GET", url));
#if !CROSSINK_TAILNET_TLS_PSRAM
  readReply(hash,recent);
#else
  readDocument(entryPath(hash), recent);
#endif
  const auto items = recent["items"].as<JsonArrayConst>();
  std::vector<int64_t> details;
  unsigned changed = 0;
  // Reverse references are built as each reply lands. Only pages which contain
  // a changed book are opened; the incremental pass never scans/parses the
  // library.
  for (JsonObjectConst book : items) {
    const int64_t id = book["id"] | 0LL;
    if (id <= 0) continue;
#if !CROSSINK_TAILNET_TLS_PSRAM
    OrbifyBulk::patch(id,book);
#endif
    const auto applyHash=[&](uint32_t entryHash){
      IndexEntry e;if(!loadEntry(entryHash,e)||e.hash==hash)return;
      const auto path = entryPath(e.hash);
#if !CROSSINK_TAILNET_TLS_PSRAM
      bool handled=false;
      const bool updated=streamReply(e,[&](JsonVariant row){return mergeRecentBooks(row,items);},handled);
      if(handled){if(updated)++changed;return;}
#endif
      JsonDocument doc(&psram);
#if !CROSSINK_TAILNET_TLS_PSRAM
      if(!readReply(e.hash,doc))return;
#else
      if (!readDocument(path, doc)) return;
#endif
      if (doc["id"].as<int64_t>() == id && doc["files"].is<JsonArray>()) {
        if (doc["updatedAt"] != book["updatedAt"] &&
            std::find(details.begin(), details.end(), id) == details.end())
          details.push_back(id);
        return;  // details are fetched only when their version changed
      }
      if (!mergeRecentBooks(doc.as<JsonVariant>(), items)) return;
      const auto bytes = measureJson(doc);
      if (orbify::mirror::budget(sdBytes + extraBytes(), e.bytes, bytes + 4096ULL,
                                 OrbifySettings::storageBytes(), freeBytes()) != orbify::mirror::Stop::None)
        return;
#if !CROSSINK_TAILNET_TLS_PSRAM
      if(storeDocument(e,doc))++changed;return;
#else
      if (!writeDocument(path, doc)) return;
      sdBytes = sdBytes - std::min<uint64_t>(sdBytes, e.bytes) + bytes;
      e.bytes = static_cast<uint32_t>(bytes);
      e.replyHash = canonicalHash(doc.as<JsonVariantConst>());
      saveEntry(e);
      ++changed;
#endif
    };
#if !CROSSINK_TAILNET_TLS_PSRAM
    applyHash(keyHash(keyForUrl(BOOKORBIT_STORE.getUsername(),"GET",BOOKORBIT_STORE.getBaseUrl()+BookOrbitCatalogClient::bookDetailPath(id))));
    eachReferencePage(id,applyHash);
#endif
    HalFile refs=Storage.open(refsPath(id).c_str());char row[10]{};
    while(refs&&refs.read(row,9)==9)applyHash(static_cast<uint32_t>(strtoul(row,nullptr,16)));
  }
  if (changed) saveUsage();
  LOG_INF(TAG,
          "Catalog incremental: %u saved replies changed (one recent-items "
          "page), %u changed details",
          changed, static_cast<unsigned>(details.size()));
  return details;
}

void setPlanBytes(uint64_t bytes) {
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  planBytes = bytes;
}
uint64_t bytesOnSd() {
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  index();
  measureUsage();
  return sdBytes + extraBytes();
}
orbify::mirror::Stop storageStop() {
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  return stopReason;
}
void setStorageStop(orbify::mirror::Stop reason) {std::lock_guard<std::recursive_mutex> guard(s_lock);stopReason=reason;}
void clearStorageStop() {
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  stopReason = orbify::mirror::Stop::None;
#ifdef SIMULATOR
  repliesSinceClear = 0;
#endif
}
bool roomForReply() {
  std::lock_guard<std::recursive_mutex> guard(s_lock);
  index();
  measureUsage();
  stopReason =
      orbify::mirror::budget(sdBytes + extraBytes(), 0, 0, OrbifySettings::storageBytes(), freeBytes());
  return stopReason == orbify::mirror::Stop::None;
}

void dropAll() {
  const std::lock_guard<std::recursive_mutex> guard(s_lock);
  s_loaded = true;
  wipe();
  OrbifyBulk::dropAll();
  sdBytes = 0;
  saveUsage();
  save();
}

#if !CROSSINK_TAILNET_TLS_PSRAM
void externalUsageChanged(){externalRevision.fetch_add(1);}
#endif
}  // namespace OrbifyCache
#if !CROSSINK_TAILNET_TLS_PSRAM
void orbifyCacheExternalUsageChanged(){OrbifyCache::externalUsageChanged();}
#endif

// The hook sendBookOrbitRequest calls (lib/BookOrbitSync, declared weak there).
void orbifyCacheAfterWrite(const char* method, const std::string& url, const char* body,
                           const size_t bodyLength, const int status) {
  OrbifyCache::afterWrite(method, url, body, bodyLength, status);
}

#endif  // CROSSINK_TAILNET_ORBIFY_CACHE
