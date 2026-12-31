#include <CrossInkTailnetCuts.h>
#include "HeapFloor.h"
#include "RefreshAdmission.h"
#include "RefreshNetwork.h"
#include "RefreshRunner.h"
#include "core/HeapBudget.h"

#include <Arduino.h>
#include <atomic>
#ifndef SIMULATOR
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#endif
#include <Logging.h>
#include <esp_heap_caps.h>

#if CROSSINK_TAILNET_TLS_PSRAM && defined(BOARD_HAS_PSRAM) && defined(FREEINK_NET_WOLFSSL) && !defined(SIMULATOR)
#include <wolfssl/wolfcrypt/settings.h>
#include <wolfssl/wolfcrypt/memory.h>
#define ORBIFY_TLS_PSRAM 1
#else
#define ORBIFY_TLS_PSRAM 0
#endif

namespace OrbifyHeap {

namespace {
constexpr uint32_t PSRAM_CAPS = MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT;
constexpr uint32_t INTERNAL_CAPS = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;

class CatalogAllocator final : public ArduinoJson::Allocator {
 public:
  void* allocate(size_t size) override { if(OrbifyRefreshAdmission::jsonOwner()){auto* p=OrbifyRefreshAdmission::jsonAllocate(size);if(!p)noteBulkMemoryFailure();return p;}auto* p=heap_caps_malloc(size,(CROSSINK_TAILNET_TLS_PSRAM?PSRAM_CAPS:INTERNAL_CAPS));if(!p)noteBulkMemoryFailure();return p; }
  void deallocate(void* ptr) override { if(OrbifyRefreshAdmission::jsonOwns(ptr))OrbifyRefreshAdmission::jsonFree(ptr);else heap_caps_free(ptr); }
  void* reallocate(void* ptr, size_t size) override {
    if(OrbifyRefreshAdmission::jsonOwns(ptr)){auto* p=OrbifyRefreshAdmission::jsonReallocate(ptr,size);if(!p&&size)noteBulkMemoryFailure();return p;}
    auto* result=heap_caps_realloc(ptr,size,(CROSSINK_TAILNET_TLS_PSRAM?PSRAM_CAPS:INTERNAL_CAPS));
    if(!result && size)noteBulkMemoryFailure();
    return result;
  }
};
CatalogAllocator s_catalogAllocator;

#if ORBIFY_TLS_PSRAM
std::atomic<size_t> tlsLive{0},tlsPeak{0};
void trackTls(size_t bytes) {
  const auto live=tlsLive.fetch_add(bytes)+bytes;
  auto peak=tlsPeak.load();while(live>peak && !tlsPeak.compare_exchange_weak(peak,live)){}
}
void* tlsMalloc(size_t size) {
  auto* p=heap_caps_malloc(size,PSRAM_CAPS);
  if(p)trackTls(heap_caps_get_allocated_size(p));else noteBulkMemoryFailure();
  return p;
}
void tlsFree(void* ptr) {
  if(ptr)tlsLive.fetch_sub(heap_caps_get_allocated_size(ptr));
  heap_caps_free(ptr);
}
void* tlsRealloc(void* ptr,size_t size) {
  const size_t old=ptr?heap_caps_get_allocated_size(ptr):0;
  auto* p=heap_caps_realloc(ptr,size,PSRAM_CAPS);
  if(p || !size){tlsLive.fetch_sub(old);if(p)trackTls(heap_caps_get_allocated_size(p));}
  else noteBulkMemoryFailure();
  return p;
}
#endif
}  // namespace

namespace { std::atomic<bool> bulkBlocked{false}; }
bool bulkMemoryBlocked() { return bulkBlocked.load(); }
void resetBulkMemory() { bulkBlocked.store(false); }
void noteBulkMemoryFailure(const char* reason) {
  if (!bulkBlocked.exchange(true)) {
    LOG_ERR("MEM", "Refresh memory stop: %s internal=%u largest=%u psram=%u psramLargest=%u",
            reason, unsigned(heap_caps_get_free_size(INTERNAL_CAPS)),
            unsigned(heap_caps_get_largest_free_block(INTERNAL_CAPS)),
            unsigned(heap_caps_get_free_size(PSRAM_CAPS)),
            unsigned(heap_caps_get_largest_free_block(PSRAM_CAPS)));
  }
}
#ifdef SIMULATOR
namespace { std::atomic<bool> simulatedArena{false}; }
void setBulkArenaReserved(bool reserved){simulatedArena.store(reserved);}
#endif
bool bulkArenaReserved() {
#if CROSSINK_TAILNET_TLS_ARENA
  return tlsArenaActive();
#elif defined(SIMULATOR)
  return simulatedArena.load();
#else
  return false;
#endif
}
bool roomForStorage(bool initial) {
  // Initial accounting admits fresh work. Later journal cleanup borrows the
  // already reserved task/body/TLS and PSRAM handles, like the transfer itself.
  if(!initial && OrbifyRefreshAdmission::ready())return bulkTransferReady();
  const auto free=heap_caps_get_free_size(INTERNAL_CAPS),block=heap_caps_get_largest_free_block(INTERNAL_CAPS);
  // New S3 work retains the measured radio/control reserve even though its
  // handles and page buffers are external. Never wait for a block held by this
  // same task; refuse the inventory before opening a directory instead.
  const bool ok=CROSSINK_TAILNET_TLS_PSRAM
      ? (free>=32*1024 && block>=16*1024)
      : (free>=12*1024 && block>=2048);
  if(!ok)noteBulkMemoryFailure("storage floor");
  return ok;
}
bool roomForBulk() {
  if(OrbifyRefreshAdmission::ready())return bulkTransferReady();
  const bool psram = CROSSINK_TAILNET_TLS_PSRAM;
  const auto free=heap_caps_get_free_size(INTERNAL_CAPS),block=heap_caps_get_largest_free_block(INTERNAL_CAPS);
  const auto external=heap_caps_get_free_size(PSRAM_CAPS),externalBlock=heap_caps_get_largest_free_block(PSRAM_CAPS);
  const bool reserved=bulkArenaReserved();
  const bool fits=reserved ? (free>=8*1024 && block>=2048) : orbify::heap::bulkFits(free,block,external,externalBlock,psram);
  if(!fits) noteBulkMemoryFailure("bulk admission floor");
  return fits;
}
bool bulkTransferReady() {
  const auto free=heap_caps_get_free_size(INTERNAL_CAPS),block=heap_caps_get_largest_free_block(INTERNAL_CAPS);
  const bool ok=orbify::heap::transferFits(free,block,CROSSINK_TAILNET_TLS_PSRAM||OrbifyRefreshAdmission::ready());
  if(!ok){LOG_INF("ORB","Bulk transfer reserve: free=%u largest=%u",unsigned(free),unsigned(block));noteBulkMemoryFailure("transfer floor");}return ok;
}
bool roomForRequest(const char* what) {
  const uint32_t free = ESP.getFreeHeap();
  if (free >= KEPT_CONNECTION_MIN_FREE) return true;
  LOG_INF("ORB", "%s: waiting for heap (free=%u, needs %u, maxAlloc=%u); next sync", what, static_cast<unsigned>(free),
          static_cast<unsigned>(KEPT_CONNECTION_MIN_FREE), static_cast<unsigned>(ESP.getMaxAllocHeap()));
  return false;
}

bool roomForWifi() {
  const auto free = heap_caps_get_free_size(INTERNAL_CAPS);
  const auto largest = heap_caps_get_largest_free_block(INTERNAL_CAPS);
  if (orbify::heap::wifiFits(free, largest)) return true;
  LOG_ERR("ORB", "Not enough memory to connect; close the catalog and try again (free=%u largest=%u)",
          static_cast<unsigned>(free), static_cast<unsigned>(largest));
  return false;
}
bool roomForCatalog() {
  const auto free = heap_caps_get_free_size(INTERNAL_CAPS);
  const auto largest = heap_caps_get_largest_free_block(INTERNAL_CAPS);
  if (CROSSINK_TAILNET_TLS_PSRAM ? (free>=orbify::heap::BULK_FREE && largest>=orbify::heap::BULK_BLOCK) : orbify::heap::catalogFits(free, largest)) return true;
  LOG_ERR("ORB", "Catalog: waiting for heap (free=%u largest=%u); using saved data",
          static_cast<unsigned>(free), static_cast<unsigned>(largest));
  return false;
}

bool starved() {
  static bool logged = false;
  const uint32_t free = ESP.getFreeHeap();
  if (free >= TRANSFER_MIN_FREE) return false;
  if (!logged) {
    logged = true;
    LOG_ERR("ORB", "Transfer stopped: heap starved (free=%u, floor %u, maxAlloc=%u)", static_cast<unsigned>(free),
            static_cast<unsigned>(TRANSFER_MIN_FREE), static_cast<unsigned>(ESP.getMaxAllocHeap()));
  }
  return true;
}

void installTlsPsram() {
#if ORBIFY_TLS_PSRAM
  static bool installed = false;
  if (installed || heap_caps_get_total_size(MALLOC_CAP_SPIRAM) == 0) return;
  // The TLS arena (X3 only) installs its own hooks; the two never share a build.
  if (wolfSSL_SetAllocators(tlsMalloc, tlsFree, tlsRealloc) == 0) {
    installed = true;
    LOG_INF("ORB", "wolfSSL allocates from PSRAM");
  }
#endif
}

ArduinoJson::Allocator* jsonAllocator() { return &s_catalogAllocator; }

void logHeap(const char* where) {
#ifndef SIMULATOR
  LOG_INF("ORB","Catalog task stack remaining=%u bytes",unsigned(uxTaskGetStackHighWaterMark(nullptr)));
#endif
#if ORBIFY_TLS_PSRAM
  LOG_INF("ORB","TLS PSRAM live=%u peak=%u; internal TLS bytes=0",unsigned(tlsLive.load()),unsigned(tlsPeak.load()));
#endif
  LOG_INF("ORB", "Heap %s: internal free=%u largest=%u, psram free=%u", where,
          static_cast<unsigned>(heap_caps_get_free_size(INTERNAL_CAPS)),
          static_cast<unsigned>(heap_caps_get_largest_free_block(INTERNAL_CAPS)),
          static_cast<unsigned>(heap_caps_get_free_size(PSRAM_CAPS)));
}

}  // namespace OrbifyHeap

extern "C" uint32_t booksync_http_read_wait(size_t downloaded){
 if(!OrbifyMirror::catalogTask())return 0;
#ifdef SIMULATOR
 static bool injected=false;static uint32_t restoreAt=0;static size_t previousFree=0,previousBlock=0;
 if(const char* value=std::getenv("ORBIFY_SIM_READ_DIP_BYTES")){
  if(!injected&&downloaded>=strtoul(value,nullptr,10)){injected=true;previousBlock=orbify_sim_heap::networkBlock.exchange(2292);previousFree=orbify_sim_heap::phaseFree.load();orbify_sim_heap::phaseUsed.store(simulator_heap::internal.total-simulator_heap::internal.free);orbify_sim_heap::phaseFree.store(4044);restoreAt=millis()+1500;}
 }
#endif
 const auto began=millis();bool waiting=false;
 for(;;){
#ifdef SIMULATOR
  if(restoreAt&&int32_t(millis()-restoreAt)>=0){orbify_sim_heap::phaseFree.store(previousFree);orbify_sim_heap::networkBlock.store(previousBlock);restoreAt=0;}
#endif
  const auto free=heap_caps_get_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT),block=heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT);
  if(orbify::heap::transferFits(free,block,true))break;
  if(!waiting){waiting=true;OrbifyRefreshNetwork::bufferWait(true);LOG_INF("ORB","Catalog reads paused for memory: free=%u largest=%u timeoutMs=30000",unsigned(free),unsigned(block));}
  if(OrbifyRefreshNetwork::stopped()||OrbifyMirror::cancelCatalogRequest()){OrbifyRefreshNetwork::bufferWait(false,millis()-began);return UINT32_MAX;}
  if(millis()-began>=30000){OrbifyHeap::noteBulkMemoryFailure("read floor timeout");OrbifyRefreshNetwork::fail(OrbifyRefreshNetwork::Failure::Memory);OrbifyRefreshNetwork::bufferWait(false,millis()-began);return UINT32_MAX;}
  delay(25);
 }
 const auto elapsed=waiting?millis()-began:0;
 if(waiting){OrbifyRefreshNetwork::bufferWait(false,elapsed);LOG_INF("ORB","Catalog reads resumed: elapsedMs=%lu",static_cast<unsigned long>(elapsed));}
 return elapsed;
}
