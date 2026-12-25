// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <ArduinoJson.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <functional>
#include <string>
#include <vector>
#include <map>
#include "IndexMemory.h"

namespace orbify::bulk {
// New readers accept the old layout; older firmware must ignore packed catalogs.
inline bool compatibleOwner(const std::string& saved,const std::string& current){
  if(saved==current)return true;
  const std::string suffix="|bulk-v2";
  if(current.size()<suffix.size()||current.compare(current.size()-suffix.size(),suffix.size(),suffix)!=0)return false;
  auto legacy=current;legacy.back()='1';return saved==legacy;
}

void project(JsonVariantConst value, JsonVariantConst filter, JsonVariant out);
// The same engine runs on the reader and in the host/simulator tests. Only the
// storage/transport adapter knows about FreeRTOS, credentials or HalStorage.
struct Files {
  virtual ~Files() = default;
  virtual bool read(const std::string& path, std::string& out) = 0;
  virtual bool write(const std::string& path, const std::string& body) = 0;
  virtual bool writeRecovery(const std::string& p,const std::string& s){return write(p,s);}
  virtual bool erase(const std::string& path) = 0;
  virtual bool exists(const std::string& path) = 0;
  virtual bool quarantined(){return false;}
  virtual bool repairQuarantine(){return true;}
  virtual bool deferStageRetirement()const{return false;}
  virtual bool room(size_t) { return true; }
  // Advisory physical position; callers may visit independent records in this order.
  virtual uint64_t readOrder(const std::string&) { return UINT64_MAX; }
  virtual uint32_t now() const { return 0; }
  virtual uintptr_t thread() const {return 0;}
  virtual bool parentExists(const std::string&) {return true;}
  // Drop in-memory lookup state for a read-only prefix. Paths under it read as
  // absent until unshelve(); the stored files are untouched.
  virtual bool shelve(const std::string&) {return true;}
  virtual bool unshelve() {return true;}
  virtual bool beginBatch(){return true;}
  virtual bool endBatch(){return true;}
  virtual void abortBatch(){}
  virtual bool readRange(const std::string& p,void* out,size_t offset,size_t n){std::string body;if(!read(p,body)||offset>body.size()||n>body.size()-offset)return false;if(n)memcpy(out,body.data()+offset,n);return true;}
  virtual bool readJson(const std::string& path, JsonDocument& out) {
    std::string body; return read(path,body) && !deserializeJson(out,body);
  }
  virtual bool writeJson(const std::string& path, JsonVariantConst value) {
    std::string body; serializeJson(value,body); return write(path,body);
  }
  // One durable page publication, not one filesystem transaction per book.
  virtual bool writeRows(const std::string& path, JsonArrayConst rows) {
    std::string body;
    for(JsonVariantConst row:rows){std::string encoded;serializeJson(row,encoded);body+=encoded;body+='\n';}
    return write(path,body);
  }
  virtual bool readRow(const std::string& path, uint32_t offset, uint32_t length, JsonDocument& out) {
    std::string body;if(!read(path,body)||offset>body.size()||length>body.size()-offset)return false;
    return !deserializeJson(out,body.data()+offset,length);
  }
  virtual bool readIds(const std::string& path, void* out, size_t length) {
    std::string body; if(!read(path,body)||body.size()!=length)return false;
    if(length)std::memcpy(out,body.data(),length);return true;
  }
  virtual size_t size(const std::string& path) { std::string body;return read(path,body)?body.size():0; }
  virtual bool writeBytes(const std::string& path,const void* data,size_t length) {
    return write(path,std::string(static_cast<const char*>(data),length));
  }
  // No committed reference may name this destination. The caller publishes
  // its checked head only after this returns true; a failed write may leave
  // an orphan that must be removed before retrying the same destination.
  virtual bool writeUnpublished(const std::string& path,const void* data,size_t length) {
    return writeBytes(path,data,length);
  }
};
__attribute__((noinline)) inline bool readJsonBytes(const void* bytes,size_t length,JsonDocument& out) {
 const auto error=deserializeJson(out,static_cast<const char*>(bytes),length);
 if(error==DeserializationError::NoMemory||out.overflowed())return memoryFailure();return !error;
}
__attribute__((noinline)) bool readJsonRange(Files&,const std::string&,uint32_t,uint32_t,JsonDocument&);
// Numeric catalog indexes may outgrow internal SRAM; the firmware adapter supplies
// a PSRAM allocator. Rich JSON is always one page or one requested window.
using Ids = IndexVector<int64_t>;
struct ManifestEntry { int64_t id;uint64_t page;uint32_t offset,length; };
using ManifestIndex=IndexVector<ManifestEntry>;
struct Stats {
  enum Phase {Manifest,ManifestIndex,Lists,Index,Publish};
  Phase phase=Manifest;uint64_t stepDone=0,stepTotal=0;
  uint64_t requests = 0, bytes = 0, seriesRequests = 0, rows = 0;
  size_t peakPageBytes = 0, peakJsonBytes = 0;
  size_t listsDone = 0, listsTotal = 29, booksSaved = 0;
};
class Catalog {
 public:
  using Fetch = std::function<bool(const std::string&, JsonDocument&)>;
  Catalog(Files& files, ArduinoJson::Allocator* arena = nullptr);
  // identity includes server/account/device/variant. An interrupted generation is
  // resumed only with this exact identity. The published pointer moves last.
  bool refresh(const std::string& identity, const Fetch& fetch,
               const std::function<bool()>& cancelled,
               const std::function<void(unsigned)>& progress, bool fresh = false, bool manual = true);
  // False means outside the finite offline inventory or no complete generation.
  bool reply(const std::string& path, JsonDocument& out);
  static bool recognizes(const std::string& path);
  bool patch(int64_t id, JsonObjectConst fields);
  bool active() const;
  // Called between row/page work units, including when the percentage has not changed.
  std::function<void(const Stats&)> observe;
  Stats stats;
  // Valid only during Fetch: complete hydration permits ID-only global ranks.
  bool ranksOnlyRequest=false;
  // Full refresh only: the published generation's records and list pages read
  // as absent while the next one is built (book() falls back to its manifest
  // row), so two generations' journal indexes are never resident together.
  bool shelvePrevious=false;
  std::string error;
 private:
  Files& fs;
  ArduinoJson::Allocator* arena;
  std::string generation, previous, identity;
  Fetch fetch;
  std::function<bool()> cancelled;
  std::function<void(unsigned)> progress;
  unsigned shown = 0;
  bool manualRun = true,sourcePhase=false;
  uint64_t metadataWorkDone=0,metadataWorkTotal=0,sourceMemberships=0,seriesCount=0,sectionRowTotal=0,seriesIndexWork=0;
  uint64_t sourceWorkDone=0,sourceWorkTotal=0;
  Ids ids,hydratedIds;
  size_t hydratedChunks=0;
  bool loadHydrated();
  bool saveHydrated(size_t before);
  IndexVector<uint8_t> hydrated,manifestReadCache;
  std::string manifestCachePath;size_t manifestCacheOffset=0;
  using MemberKey=IndexKey;
  using Memberships=std::map<MemberKey,Ids,IndexLess,IndexAllocator<std::pair<const MemberKey,Ids>>>;
  Memberships collected;bool collecting=false;size_t collectedBytes=0;
  bool flushMembers();
  int64_t memberPass=0;
  ManifestIndex manifestIndex,previousIndex;
  std::string indexedGeneration,previousIndexedGeneration;
  bool manifestBook(int64_t id,JsonDocument& out,const std::string& gen="");
  bool sameManifest(int64_t id);
  bool ask(const std::string& path, JsonDocument& out, bool ranksOnly=false);
  bool save(const std::string& path, JsonVariantConst value);
  bool load(const std::string& path, JsonDocument& out);
  bool readIds(const std::string& path, Ids& out);
  bool writeIds(const std::string& path, const Ids& values);
  bool book(int64_t id, JsonDocument& out, const std::string& gen = "");
  bool pages(const std::string& endpoint, const std::string& query, const std::string& key,
             const std::function<bool(JsonObjectConst, size_t)>& row);
  bool manifest();
  bool rich(JsonObjectConst row, bool freshState = false);
  bool metadata();
  bool sources();
  bool derive();
  bool secondary();
  bool copyContexts(const std::string& key,const Ids& values);
  bool seriesNames();
  bool indexes(unsigned base,unsigned span,bool seriesOnly);
  bool members(const std::string& key, int64_t id);
  std::string root(const std::string& gen = "") const;
  std::string keyPath(const char* directory,const std::string& key,const std::string& gen = "") const;
  std::string record(int64_t id, const std::string& gen = "") const;
  __attribute__((noinline)) std::string sectionRowPath(const char*,size_t) const;
  void tick(unsigned value);
};
std::string encode(const std::string& value);
}  // namespace orbify::bulk
