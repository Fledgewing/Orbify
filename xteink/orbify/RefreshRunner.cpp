#include <CrossInkTailnetCuts.h>
// SPDX-License-Identifier: GPL-3.0-or-later
#include "RefreshRunner.h"
#include "core/SuccessNotice.h"
#include "RefreshAdmission.h"
#include "HomeRefresh.h"
#include "RefreshNetwork.h"
#include "RefreshTime.h"
#include "core/RefreshStatus.h"
#include "core/StepRate.h"
#include "core/HeapBudget.h"
#include "core/TunnelWindow.h"
#if CROSSINK_TAILNET_ORBIFY_MIRROR
#include <Arduino.h>
#include <I18n.h>
#include <HalStorage.h>
#include <Logging.h>
#include <WiFi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/idf_additions.h>
#include "ResumedWork.h"
#include <esp_heap_caps.h>
#include <memory>
#include <atomic>
#include <cstdlib>
#include <cstdio>
#include <ctime>
#include <mutex>

#include "CacheStore.h"
#include "BookOrbitCredentialStore.h"
#include "network/HttpRedirectPolicy.h"
#include "Tailnet.h"
#include "BookOrbitHomeStore.h"
#include "BulkCatalog.h"
#include "CopyRefresh.h"
#include "HeapFloor.h"
#include "Mirror.h"
#include "Quiet.h"
#include "RefreshJournal.h"
#include "Wifi.h"
#include "network/BookOrbitCatalogClient.h"
#include "network/SavedWifiConnect.h"
namespace OrbifyMirror {
namespace {
using namespace orbify::mirror;
constexpr const char* CHECKPOINT = "/.crosspoint/orbify/walk.state";
constexpr const char* RESULT = "/.crosspoint/orbify/walk.result";
constexpr const char* REQUEST = "/.crosspoint/orbify/mirror.request";
constexpr const char* FRESH = "/.crosspoint/orbify/refresh.fresh";
std::atomic<bool> staticWorker{false};
orbify::refresh::StepRate stepRate;
std::atomic<bool> connectionAborted{false};
std::atomic<bool> running{false}, stopping{false}, fresh{false}, sleeping{false}, terminalThisBoot{false};
std::atomic<bool> authRejected{false}, userAuthorized{false}, resumeIntent{false};
OrbifyRefreshNetwork::Context fullNetwork;
constexpr const char* AUTH_PAUSE = "Paused: sign in to BookOrbit to reach your server";
std::atomic<bool> incrementalRequested{false}, quiet{false}, cancelling{false};
std::atomic<bool> c3StatusOpen{false};
std::atomic<bool> tailnetPriority{false}, tailnetWait{false}, stackReleased{true};
std::atomic<unsigned long> retryAt{0}, requestCount{0}, admissionWaitAt{0};
std::atomic<TaskHandle_t> workerTask{nullptr};
std::mutex stateMutex;
Snapshot state;
orbify::refresh::SuccessNotice successNotice;
constexpr uint32_t STORAGE_STEP_TIMEOUT_MS = 30000;
std::mutex storageStepMutex;
const char* storageStep = nullptr;
uint32_t storageStepAt = 0;
bool storageWaitLogged = false;
std::atomic<bool> storageTimedOut{false};
constexpr const char* STORAGE_PAUSE = "Paused: catalog storage timed out";
constexpr const char* MEMORY_PAUSE = "Paused: not enough working memory. Start over to retry";
// Main-task monitoring must remain independent of every filesystem/cache lock.
void checkStorageDeadline() {
  const char* step;
  uint32_t elapsed;
  {
    std::unique_lock<std::mutex> lock(storageStepMutex, std::try_to_lock);
    if (!lock || !storageStep || storageTimedOut.load()) return;
    elapsed = millis() - storageStepAt;
    if (elapsed < 1000) return;
    step = storageStep;
    if (!storageWaitLogged) {
      storageWaitLogged = true;
      LOG_INF("ORB", "Catalog storage waiting: step=%s timeoutMs=%lu", step,
              static_cast<unsigned long>(STORAGE_STEP_TIMEOUT_MS));
    }
    if (elapsed < STORAGE_STEP_TIMEOUT_MS) return;
    storageTimedOut.store(true);
  }
  stopping.store(true); terminalThisBoot.store(true); retryAt.store(0);
  {
    std::lock_guard<std::mutex> lock(stateMutex);
    state.active = !quiet.load(); state.paused = true; state.failures = 1;
    state.retryAt = 0; state.result = STORAGE_PAUSE;
  }
  // No SD write here: the worker may be blocked inside the storage driver.
  LOG_ERR("ORB", "Catalog storage timed out: step=%s elapsedMs=%lu; checkpoint retained",
          step, static_cast<unsigned long>(elapsed));
  OrbifyHeap::logHeap("catalog storage timeout");
}
bool write(const char* path, const std::string& text);
ResumedWork attempt("/.crosspoint/orbify/refresh.inflight");
ResumedWork bootAttempt("/.crosspoint/orbify/refresh-boot.inflight");
constexpr const char* CRASHED = "/.crosspoint/orbify/mirror.request.crashed";
constexpr const char* CRASH_MESSAGE = "Refresh stopped after a crash. Run Full refresh to rebuild.";
void showCrash() {
  std::lock_guard<std::mutex> lock(stateMutex);
  state = Snapshot{};
  state.active = true; state.finished = true; state.failures = 1;
  state.result = CRASH_MESSAGE;
}
void quarantine() {
  // Disable every automatic entry point before touching the old checkpoint.
  // Keep the published generation, books, credentials and reading state.
  write(CRASHED, CRASH_MESSAGE);
  attempt.complete();
  Storage.remove(REQUEST);
  Storage.remove(CHECKPOINT);
  if(!OrbifyBulk::quarantine(false))LOG_ERR("ORB","Full refresh: could not persist catalog quarantine");
  terminalThisBoot.store(true);
  incrementalRequested.store(false);
  showCrash();
  LOG_ERR("ORB", "Full refresh: crash breaker stopped automatic resume; saved catalog and books kept");
}

#ifndef SIMULATOR
TaskHandle_t taskHandle = nullptr;  // owned/reaped only by the main task
void reap() {
  if (taskHandle && eTaskGetState(taskHandle) == eSuspended) {
    if(staticWorker.load()){vTaskDelete(taskHandle);OrbifyRefreshAdmission::reaped();}else vTaskDeleteWithCaps(taskHandle);
    taskHandle = nullptr;
    stackReleased.store(true);
  }
}
#endif
bool write(const char* path, const std::string& text) {
  const std::string tmp = std::string(path) + ".tmp";
  HalFile file;
  if (!Storage.openFileForWrite("ORB", tmp, file)) return false;
  bool ok = file.write(text.data(), text.size()) == text.size() && file.sync();
  file.close();
  if (ok) {
    Storage.remove(path);
    ok = Storage.rename(tmp.c_str(), path);
  }
  return ok;
}
std::string read(const char* path) {
  char text[512]{};Storage.readFileToBuffer(path,text,sizeof(text));return text;
}
bool interrupted() { return stopping.load() || fresh.load() || tailnetPriority.load() || tailnetWait.load(); }
bool stop() { return interrupted(); }
void publish(const std::string& result, bool paused = false, bool failed = false) {
  unsigned percent;
  {
    std::lock_guard<std::mutex> lock(stateMutex);
    if (stopping.load()) return;
    state.active = !quiet.load(); state.paused = paused; state.result = result; state.complete=false;state.completedAt=0;
    state.failures = failed ? 1 : 0; percent = state.percent;
  }
  // UI snapshots never wait for the SD card's sync while holding this mutex.
  write("/.crosspoint/orbify/refresh.status", result);
  LOG_INF("ORB", "Full refresh state: %s (%u%%)", result.c_str(), percent);
}
void retryLater(const char* reason) {
  terminalThisBoot.store(true);retryAt.store(0);userAuthorized.store(false);
  const auto failure=fullNetwork.failure.load();
  if (failure == OrbifyRefreshNetwork::Failure::Memory)
    OrbifyHeap::noteBulkMemoryFailure("transport allocation");
  const bool local=std::string(reason).find("marker")!=std::string::npos || std::string(reason).find("worker")!=std::string::npos;
  const auto words=local?"Refresh couldn't save its checkpoint. Press Retry":OrbifyRefreshNetwork::message(failure);
  publish(words,true,true);
  {std::lock_guard<std::mutex> lock(stateMutex);state.retryable=true;state.finished=true;state.retryAt=0;}
  LOG_INF("ORB","Refresh stopped: reason=%u automaticRetries=0",unsigned(failure));
}
// Resolving/bringing up the server route belongs to the worker, before the
// catalog's stricter heap guard. Wi-Fi association is not a tailnet route.
bool routeReady() {
#ifdef SIMULATOR
  if (const char* mode = std::getenv("ORBIFY_SIM_TAILSCALE")) {
    if (tailnet_status() != TAILNET_CONNECTED && OrbifyRefreshAdmission::ready()) {
      return false;
    }
    if (std::string(mode) == "required" && tailnet_status() != TAILNET_CONNECTED) {
      tailnetWait.store(true);
      return false;
    }
  }
  static const auto began = millis();
  if (const char* delay = std::getenv("ORBIFY_SIM_ROUTE_DELAY_MS"))
    return millis()-began >= strtoul(delay, nullptr, 10);
  return WiFi.status() == WL_CONNECTED;
#else
  if (WiFi.status() != WL_CONNECTED) return false;
  HttpRedirectPolicy::Url url;
  if (!HttpRedirectPolicy::parseUrl(BOOKORBIT_STORE.getBaseUrl(), url)) return false;
  IPAddress address;
  if (WiFi.hostByName(url.host.c_str(), address) != 1) {OrbifyRefreshNetwork::fail(OrbifyRefreshNetwork::Failure::Dns);return false;}
  const uint32_t ip = (uint32_t(address[0])<<24) | (uint32_t(address[1])<<16) |
                      (uint32_t(address[2])<<8) | address[3];
  if ((ip & 0xffc00000u) != 0x64400000u) return true;
  if (tailnet_status() != TAILNET_CONNECTED && !OrbifyRefreshAdmission::ready()) { tailnetWait.store(true); return false; }
  // ensure_peer repairs a missing priority peer; peer_ready also proves tunnel readiness.
  const bool ready=tailnet_ensure_peer(ip, BOOKSYNC_TAILNET_SESSION_MS);
  if(!ready)OrbifyRefreshNetwork::fail(OrbifyRefreshNetwork::Failure::Tunnel);
  return ready;
#endif
}
bool readyForRequest() {
  const auto began = millis();
  unsigned long networkSince=millis();
  const char* previous=nullptr;
  while (!interrupted()) {
    const bool route=routeReady();
    if (interrupted()) return false;
    if(fullNetwork.failure.load()!=OrbifyRefreshNetwork::Failure::None){retryLater("server unreachable");return false;}
    if(route) networkSince=millis();
    bool heap=false;
    if(route) {
#ifdef SIMULATOR
      const char* wait=std::getenv("ORBIFY_SIM_HEAP_DELAY_MS");
      heap=(!wait || millis()-began>=strtoul(wait,nullptr,10)) && OrbifyHeap::roomForBulk();
#else
      heap=OrbifyHeap::roomForBulk();
#endif
    }
    if(route && heap) {
      { std::lock_guard<std::mutex> lock(stateMutex);state.progressBegan=millis();state.progressStart=state.percent; }
      publish("Running");return true;
    }
    const char* message=route?"Waiting for memory":"Waiting for network";
    if(message!=previous) { publish(message,true);if(route)OrbifyHeap::logHeap("bulk admission waiting");previous=message; }
    // Memory pressure is not a failed server. Keep the radio/tunnel and the
    // checkpoint while admitting a bounded recovery window.
    if(!route && millis()-networkSince>=60000) {retryLater("network unavailable");return false;}
    if (route && millis()-began >= 120000) {
      terminalThisBoot.store(true);
      publish(MEMORY_PAUSE, true, true);
      OrbifyHeap::logHeap("bulk admission timed out after 120000 ms");
      return false;
    }
    delay(250);
  }
  return false;
}

void runTask() {
  const unsigned long began = millis();
  // Survives power loss and panics, unlike an in-memory running flag. An ordinary
  // return (including offline, low heap or cancellation) is never a crash.
  const auto start = attempt.begin();
  if (start == ResumedWork::Start::Exhausted) { quarantine(); return; }
  if (start == ResumedWork::Start::StorageError) {
    retryLater("cannot save worker marker");
    LOG_ERR("ORB", "Full refresh: cannot save worker marker; request retained; explicit Retry required");
    return;
  }
  struct Completed { ~Completed() { attempt.complete(); } } completed;
#ifdef SIMULATOR
  if (std::getenv("ORBIFY_SIM_CRASH_REFRESH")) { std::fflush(nullptr); std::_Exit(86); }
#endif
  workerTask.store(xTaskGetCurrentTaskHandle());
  if(staticWorker.load())OrbifyRefreshAdmission::bindTask();
  fullNetwork.cancel.store(false);fullNetwork.failure.store(OrbifyRefreshNetwork::Failure::None);fullNetwork.requestAt.store(0);
  OrbifyRefreshNetwork::Scope networkScope(fullNetwork);
  authRejected.store(false);
  storageTimedOut.store(false);
  requestCount.store(0);
  { std::lock_guard<std::mutex> lock(stateMutex);
    stepRate={};state.etaMinutes=0;
    state.active = requested(); state.finished = false;
    state.percent = std::max(state.percent, static_cast<unsigned>(strtoul(read(CHECKPOINT).c_str(),nullptr,10)));
  }
  const bool reset = fresh.exchange(false) || Storage.exists(FRESH);
  quiet.store(!requested());
  incrementalRequested.store(false);
  if (reset) {
    Storage.remove(CHECKPOINT);
    Storage.remove(RESULT);
    std::lock_guard<std::mutex> lock(stateMutex); state.percent = 0;
  }
  // Retire the previous exhaustive walk's queue, never its published catalog.
#if CROSSINK_TAILNET_TLS_PSRAM
  if(Storage.exists("/.crosspoint/orbify/walk")) {
    RefreshJournal retired(true,&stop);
    if(!retired.good()||stop())return;
  }
  #endif
  RefreshJournal::cleanup(&stop);
  if(stop())return;
  OrbifyCache::clearStorageStop();
  if(!OrbifyCache::roomForReply()) {
    const auto result=stopText(OrbifyCache::storageStop(),0,0);write(RESULT,result);Storage.remove(REQUEST);terminalThisBoot.store(true);
    std::lock_guard<std::mutex> lock(stateMutex);state.active=!quiet.load();state.finished=true;state.failures=1;state.result=result;
    LOG_INF("ORB","%s",result.c_str());return;
  }
#if CROSSINK_TAILNET_TLS_PSRAM
  // The catalog can contain thousands of old physical files. Account for them
  // before spending internal RAM on Wi-Fi/Tailscale or opening a catalog client.
  OrbifyHeap::resetBulkMemory();
  OrbifyBulk::invalidateInventory();
  if(!OrbifyBulk::inventory()) {
    if(!interrupted()) {
      terminalThisBoot.store(true);
      publish(OrbifyHeap::bulkMemoryBlocked()?MEMORY_PAUSE:"Paused: catalog inventory could not be read",true,true);
      std::lock_guard<std::mutex> lock(stateMutex);state.finished=true;
    }
    return;
  }
#endif
  {
    OrbifyWifi::Hold radio(OrbifyWifi::Owner::Refresh);
    publish("Waiting for network",true);
    if(!OrbifyWifi::connect("refresh",&interrupted)){if(!interrupted())retryLater("Wi-Fi unavailable");return;}
    if (!readyForRequest()) return;
    OrbifyCache::ScopedMode full(orbify::cache::Mode::Full);
    BookOrbitCatalogClient::Session session;
    bool restart=reset||Storage.exists(CRASHED);
    bool ok=false;
    do {
    OrbifyHeap::resetBulkMemory();
    ok = OrbifyBulk::refresh(restart,&stop,[reset](unsigned p) {
      if (interrupted()) return;
      unsigned percent;
      {
        std::lock_guard<std::mutex> lock(stateMutex);
        if (interrupted()) return;
        state.active = !quiet.load(); state.percent = std::max(state.percent,p);
        state.paused = false; state.failures = 0; state.result = "Running";
        percent = state.percent;
      }
      static unsigned saved = 101;
      if (saved != percent) {
        saved = percent;
        const bool checkpointSaved=write(CHECKPOINT, std::to_string(percent));
        if(reset && percent && checkpointSaved){
          // Generation initialization has completed. Serialize against a new
          // Start over so an older worker cannot consume its durable intent.
          std::lock_guard<std::mutex> lock(stateMutex);
          if(!fresh.load())Storage.remove(FRESH);
        }
        LOG_INF("ORB", "Full refresh progress: %u%%", percent);
      }
    }, !quiet.load());
    restart=false;
    if(!ok && !interrupted() && OrbifyHeap::bulkMemoryBlocked()) {
      BookOrbitCatalogClient::closeBootSession("bulk memory stopped");
      terminalThisBoot.store(true);publish(MEMORY_PAUSE,true,true);
      {std::lock_guard<std::mutex> lock(stateMutex);state.finished=true;}
      return;
    } else break;
    } while(!interrupted());
    if (interrupted()) return;
    if(ok) {
      // A normal refresh can repair a quarantined catalog too. Retire the
      // durable warning only after the replacement catalog is published.
      if (Storage.exists(CRASHED)) {
        Storage.remove(CRASHED);
        Storage.remove(RESULT);
        std::lock_guard<std::mutex> lock(stateMutex);
        state = Snapshot{};
      }
      BookOrbitHomeStore::markSynced();
      if (!quiet.load()) {
      const auto now=time(nullptr);
      write("/.crosspoint/orbify/mirror.state",std::to_string(now>1700000000?now:0)+"\t"+OrbifyCopyRefresh::libraryVersion()+"\n");
      write(RESULT,"Done");Storage.remove(REQUEST);terminalThisBoot.store(true);
      LOG_INF("ORB","Full refresh: Done");LOG_INF("ORB","Mirror: saved for offline");
      const auto doneText=OrbifyRefreshTime::done(now);
      std::lock_guard<std::mutex> lock(stateMutex);state.active=true;state.finished=true;state.percent=100;state.complete=true;successNotice.completed();state.completedAt=now>1700000000?uint32_t(now):0;state.result=doneText;
      } else {terminalThisBoot.store(true);}
    } else {
      const auto terminal=OrbifyCache::storageStop();
      if(terminal!=Stop::None) {
        const auto result=stopText(terminal,requestCount.load(),requestCount.load());write(RESULT,result);Storage.remove(REQUEST);terminalThisBoot.store(true);
        LOG_INF("ORB","%s",result.c_str());
        std::lock_guard<std::mutex> lock(stateMutex);state.finished=true;state.result=result;state.failures=1;
      } else if (authRejected.load()) {
        terminalThisBoot.store(true);
        retryAt.store(0);
        Storage.remove("/.crosspoint/orbify/refresh.retry");
        publish(AUTH_PAUSE, true, true);
      } else {
        if (!interrupted()) retryLater("network or server error");
      }
    }
    LOG_INF("ORB","Full refresh worker: ok=%d requests=%lu elapsedMs=%lu",ok,requestCount.load(),millis()-began);
#ifdef SIMULATOR
    if (std::getenv("ORBIFY_SIM_QUIT_BULK_DONE")) {attempt.complete();std::fflush(nullptr);std::_Exit(ok ? 0 : 1); }
#endif
  }
  workerTask.store(nullptr);
}
void task(void*) {
#ifdef SIMULATOR
  // The measured connected baseline included the old 16 KiB internal stack.
  // Host threads do not charge that stack; credit only the actual S3 reduction.
  orbify_sim_heap::catalogStackCredit.store(orbify::heap::BULK_MEASURED_STACK-
      orbify::heap::bulkStackBytes(CROSSINK_TAILNET_TLS_PSRAM));
#endif
  runTask();
  BookOrbitCatalogClient::closeBootSession("refresh finished");
  if(staticWorker.load())OrbifyRefreshAdmission::finish();
  if(connectionAborted.exchange(false)){
    publish(tr(STR_ORBIFY_CONNECTION_PAUSED),true);
    std::lock_guard<std::mutex> lock(stateMutex);state.finished=true;state.retryable=true;
  }
  if (storageTimedOut.load()) {
    // Persist the pause only after the blocking call and all its locks unwind.
    write("/.crosspoint/orbify/refresh.status", STORAGE_PAUSE);
    Storage.remove("/.crosspoint/orbify/refresh.retry");
  }
  // All request buffers, TLS and journal frames have unwound before reporting a pause.
  if ((tailnetPriority.load() || tailnetWait.load()) && !terminalThisBoot.load()) {
    if (quiet.load()) incrementalRequested.store(true);
    BookOrbitCatalogClient::closeBootSession("Tailscale handoff");
    publish(!tailnet_joined() ? "Paused: sign in to Tailscale to reach your server"
                             : "Paused: waiting for Tailscale to reach your server", true);
  }
  workerTask.store(nullptr);
  {
    std::lock_guard<std::mutex> lock(stateMutex);
    if (cancelling.exchange(false)) {
      // Serialize the last result write with Cancel observing running=false.
      // Transport/callbacks have drained; only one writer owns the SD temp file.
      Storage.remove(REQUEST); write(RESULT, "Cancelled");
      state.active = true; state.finished = true; state.paused = false; state.failures = 0; state.complete=false;state.completedAt=0;state.result = "Cancelled";
    } else if (fresh.load()) {
      // Start over can arrive just as the previous generation publishes.
      write(REQUEST, "1\n"); terminalThisBoot.store(false); retryAt.store(0);
      state = Snapshot{}; state.active = true;
    }
#ifdef SIMULATOR
    orbify_sim_heap::catalogStackCredit.store(0);
#endif
#ifdef SIMULATOR
    if(staticWorker.load())OrbifyRefreshAdmission::reaped();stackReleased.store(true);
#endif
    running.store(false);  // All RAII work from runTask has unwound.
  }
#ifdef SIMULATOR
  vTaskDelete(nullptr);
#else
  // The main task deletes this suspended task with the matching caps API. It
  // never frees a PSRAM stack still executing on the other core.
  vTaskSuspend(nullptr);
#endif
}
}  // namespace
void bootBegin() {
  // Before any saved catalog is decoded or the first activity is selected.
  // A refresh can also leave a published cache that fails during setup, before
  // service() has a chance to see the worker's in-flight marker.
  if (!requested() && !Storage.exists(CRASHED) && !attempt.exhausted() &&
      !Storage.exists("/.crosspoint/orbify/refresh.inflight")) return;
  const auto start = bootAttempt.begin();
  if (start == ResumedWork::Start::StorageError) {
    LOG_ERR("ORB", "Full refresh: cannot save boot marker; request and saved catalog kept");
    return;
  }
  if (start == ResumedWork::Start::Exhausted) {
    // An old warning is already quarantined; do not repeat that transition.
    // Still protect setup if the retained catalog itself later fails to load.
    if (!Storage.exists(CRASHED) || requested()) quarantine();
    // Bypass the suspect catalog without decoding it. Recovery metadata is
    // physical; logical journal pointers are retired by the storage owner.
#if CROSSINK_TAILNET_TLS_PSRAM
    if(!OrbifyBulk::quarantine(true))LOG_ERR("ORB","Full refresh: could not persist early-boot catalog bypass");
#else
    constexpr const char* active = "/.crosspoint/orbify-catalog/bulk/active";
    const bool hadPointer = Storage.exists(active) || Storage.exists("/.crosspoint/orbify-catalog/bulk/active.bak");
    if (Storage.exists(active)) {
      Storage.remove("/.crosspoint/orbify-catalog/bulk/active.crashed");
      Storage.rename(active, "/.crosspoint/orbify-catalog/bulk/active.crashed");
    }
    Storage.remove("/.crosspoint/orbify-catalog/bulk/active.bak");
    if (hadPointer) LOG_ERR("ORB", "Full refresh: early-boot breaker disabled saved catalog pointer");
#endif
    return;
  }
#ifdef SIMULATOR
  if (std::getenv("ORBIFY_SIM_CRASH_REFRESH_BOOT")) { std::fflush(nullptr); std::_Exit(88); }
#endif
}
void bootComplete() {
  // Also retires an exhausted marker on the boot that quarantined the job.
  bootAttempt.complete();
  if (Storage.exists(CRASHED) && !requested()) attempt.complete();
}
Snapshot snapshot() {
  std::lock_guard<std::mutex> lock(stateMutex);
  return state;
}
bool busy() { return running.load(); }
bool prepareTailnetStart() {
  std::lock_guard<std::mutex> lock(stateMutex);
  if(OrbifyRefreshAdmission::ready()){tailnetPriority.store(false);return true;}
  tailnetPriority.store(true);
  return !running.load() && stackReleased.load();
}
void releaseTailnetStart() { tailnetPriority.store(false); }
void catalogNetworkFailed() {
  if (catalogTask() && tailnet_enabled() && tailnet_status() != TAILNET_CONNECTED)
    tailnetWait.store(true);
}
bool beginCatalogStorage(const char* step) {
  if (!workerTask.load() || !catalogTask()) return false;
  std::lock_guard<std::mutex> lock(storageStepMutex);
  if (storageStep) return false;
  storageStep = step; storageStepAt = millis(); storageWaitLogged = false;
  return true;
}
void catalogStorageStep(const char* step) {
  std::lock_guard<std::mutex> lock(storageStepMutex);
  if (!storageStep) return;
  storageStep = step; storageStepAt = millis(); storageWaitLogged = false;
}
void endCatalogStorage() {
  std::lock_guard<std::mutex> lock(storageStepMutex);
  storageStep = nullptr;
}
void catalogAuthFailed() { authRejected.store(true); }
void countCatalogRequest() {
  if (xTaskGetCurrentTaskHandle() == workerTask.load()) ++requestCount;
}
void catalogStep(unsigned phase,uint64_t done,uint64_t total){
 std::lock_guard<std::mutex> lock(stateMutex);
 stepRate.sample(phase,done,total,millis());state.phase=phase;state.stepDone=done;state.stepTotal=total;state.etaMinutes=stepRate.estimate;
}
void catalogProgress(size_t done, size_t total, size_t books) {
  std::lock_guard<std::mutex> lock(stateMutex);
  state.done=done;state.total=total;state.books=books;
}
bool catalogTask() { return xTaskGetCurrentTaskHandle() == workerTask.load(); }
bool cancelCatalogRequest() { return xTaskGetCurrentTaskHandle() == workerTask.load() && stop(); }

bool recoveryPending() { return Storage.exists(CRASHED); }
bool requestIncremental() {
  // Own normal refresh after quarantine even when boot recovery disabled the
  // active pointer. The bulk catalog starts a new generation when none exists.
  const bool recovering = Storage.exists(CRASHED);
  if (!recovering && !OrbifyBulk::active()) return false;
  if (running.load() || requested() || (!recovering && WiFi.status()!=WL_CONNECTED)) return true;
  if (recovering) {
    // Home refresh restarts when its foreground work ends. Persist the repair
    // so it can finish after that restart, retaining the warning until success.
    if (!write(REQUEST, "1\n")) return true;
    OrbifyRefreshAdmission::newRequest();
    attempt.complete();
    std::lock_guard<std::mutex> lock(stateMutex);
    state = Snapshot{};
    state.active = true;
  }
  userAuthorized.store(true);incrementalRequested.store(true);terminalThisBoot.store(false);retryAt.store(0);sleeping.store(false);
  return true;
}
void homeViewClosed() {
  std::lock_guard<std::mutex> lock(stateMutex);
  successNotice.leave();
}
std::string homeStatusLine() {
  {
    std::lock_guard<std::mutex> lock(stateMutex);
    if(state.complete) {
      if(!successNotice.visible(millis()))return {};
      // Home shares this line with the clock. Keep the full stamp in details.
      return tr(STR_ORBIFY_DONE);
    }
  }
  return statusLine();
}
std::string statusLine() {
  const auto s = snapshot();
  if(OrbifyRefreshAdmission::preparing())return tr(STR_ORBIFY_REFRESH_PREPARING);
  if(!s.finished && fullNetwork.tunnelWaiting.load())return tr(STR_ORBIFY_CONNECTING_TAILSCALE);
  if(s.finished && s.complete)return OrbifyRefreshTime::done(s.completedAt);
  if(s.result=="Running"||(s.result.empty()&&s.active)){
    char text[192],running[64];snprintf(running,sizeof(running),tr(STR_ORBIFY_RUNNING_FORMAT),s.percent);
    const auto phase=s.phase==0?tr(STR_ORBIFY_PHASE_MANIFEST):s.phase==1?tr(STR_ORBIFY_PHASE_INDEX):s.phase==2?tr(STR_ORBIFY_PHASE_LISTS):s.phase==3?tr(STR_ORBIFY_PHASE_INDEX):tr(STR_ORBIFY_PHASE_PUBLISH);
    const auto at=std::min<size_t>(sizeof(text)-1,snprintf(text,sizeof(text),"%s · %s",phase,running));
    if(s.etaMinutes)snprintf(text+at,sizeof(text)-at,tr(STR_ORBIFY_ETA_FORMAT),s.etaMinutes);
    return text;
  }
  if (s.result == "Waiting for memory") return "Waiting to save your library";
  if (s.result.find("Waiting") == 0) return "Waiting for your server";
  if (s.result.find("Stopped at ") == 0) return "Paused: not enough space. Start over when space is available";
  return s.result;
}
void abortConnecting(){
  if(OrbifyRefreshAdmission::preparing()){
    userAuthorized.store(false);terminalThisBoot.store(true);fullNetwork.cancel.store(true);
    OrbifyRefreshAdmission::cancel();publish(tr(STR_ORBIFY_CONNECTION_PAUSED),true);
    {std::lock_guard<std::mutex> lock(stateMutex);state.finished=true;state.retryable=true;}
    LOG_INF("ORB","Refresh preparation aborted by Back; checkpoint retained");return;
  }
  if(!fullNetwork.tunnelWaiting.load())return;
  connectionAborted.store(true);userAuthorized.store(false);terminalThisBoot.store(true);
  fullNetwork.cancel.store(true);tailnetWait.store(true);
  LOG_INF("ORB","Tailscale connection wait aborted by Back; checkpoint retained");
}
void cancel() {
  resumeIntent.store(false);userAuthorized.store(false);fullNetwork.cancel.store(true);
  admissionWaitAt.store(0);
  OrbifyWifi::cancelTailnetWait();
  cancelling.store(true);
  fresh.store(false);
  stopping.store(true);
  OrbifyRefreshAdmission::cancel();
  incrementalRequested.store(false); terminalThisBoot.store(true);
  std::lock_guard<std::mutex> lock(stateMutex);
  Storage.remove("/.crosspoint/orbify/mirror.start");
  Storage.remove(REQUEST);
  Storage.remove(FRESH);
  state.active = true; state.finished = true; state.paused = false;
  state.failures = 0; state.complete=false;state.completedAt=0;state.result = "Cancelled";
  if (!running.load()) { cancelling.store(false); write(RESULT, "Cancelled"); }
}
void freshRequest() {
  bool saved;
  {std::lock_guard<std::mutex> lock(stateMutex);fresh.store(true);saved=write(FRESH,"1\n");}
  if(!saved){stopping.store(true);retryLater("cannot save refresh marker");return;}
  OrbifyRefreshAdmission::newRequest();
  Storage.remove("/.crosspoint/orbify/mirror.start");
  userAuthorized.store(true);
  admissionWaitAt.store(0);
  tailnetWait.store(false);
  cancelling.store(false);
  { std::lock_guard<std::mutex> lock(stateMutex); write(REQUEST, "1\n"); }
  if (running.load()) { fresh.store(true); return; }
  Storage.remove("/.crosspoint/orbify/refresh.status");
  attempt.complete();
  bootAttempt.complete();
  Storage.remove(CRASHED);
  fresh.store(true);
  terminalThisBoot.store(false);
  Storage.remove("/.crosspoint/orbify/refresh.retry");
  retryAt.store(0);
  sleeping.store(false);
  std::lock_guard<std::mutex> lock(stateMutex);
  state = Snapshot{};
  state.active = true;
}
void resumeRequested() {
  if(running.load()){resumeIntent.store(true);stopping.store(true);return;}
  // Re-admit an explicit retry after a terminal reserve failure. Preserve the
  // spent restart marker: Retry must never buy another automatic reboot.
  if (OrbifyRefreshAdmission::failed()) OrbifyRefreshAdmission::cancel();
  userAuthorized.store(true);terminalThisBoot.store(false);sleeping.store(false);
  stopping.store(false);retryAt.store(0);admissionWaitAt.store(0);
  fullNetwork.cancel.store(false);fullNetwork.failure.store(OrbifyRefreshNetwork::Failure::None);
  {std::lock_guard<std::mutex> lock(stateMutex);state.retryable=false;state.finished=false;state.failures=0;state.result="Waiting for network";}
  LOG_INF("ORB","Full refresh explicitly resumed by user");
}
void statusViewOpened() {
#if !CROSSINK_TAILNET_TLS_PSRAM
  c3StatusOpen.store(true);
  sleeping.store(false);
  stopping.store(false);
#endif
}
void statusViewClosed() {
  OrbifyWifi::cancelTailnetWait();
#if !CROSSINK_TAILNET_TLS_PSRAM
  if (!c3StatusOpen.exchange(false)) return;
  // Quiesce SD/TLS and free the internal worker stack before foreground use.
  stopForSleep();
  OrbifyWifi::turnOff("C3 refresh foreground handoff", SavedWifiConnect::disconnect);
  if (requested()) {
    const std::string message = "Paused: open Full refresh to continue";
    bool paused = false;
    {
      std::lock_guard<std::mutex> lock(stateMutex);
      // Preserve a real server failure and its retry time across Back/reopen.
      if (!state.finished && !state.failures) {
        state.paused = true;
        state.result = message;
        paused = true;
      }
    }
    if (paused) write("/.crosspoint/orbify/refresh.status", message);
  }
  LOG_INF("ORB", "C3 refresh: paused for foreground; checkpoint kept");
#endif
}
bool keepsParkedNetwork() {
  if (!c3StatusOpen.load()) return false;
  if (busy()) return true;
  std::lock_guard<std::mutex> lock(stateMutex);
  return state.active && !state.finished && !state.failures;
}
void service() {
  OrbifyRefreshAdmission::poll();
  OrbifyHomeRefresh::service();
  checkStorageDeadline();
#if !CROSSINK_TAILNET_TLS_PSRAM
  if(OrbifyQuiet::reading())return;
#endif
#ifndef SIMULATOR
  reap();
  if (taskHandle) return;
#endif
  if(!running.load()&&resumeIntent.exchange(false))resumeRequested();
  static bool restored = false;
  if (!restored && Storage.ready()) {
    restored = true;
    if (requested()) {
      const auto at = strtoul(read("/.crosspoint/orbify/refresh.retry").c_str(),nullptr,10);
      const auto now = time(nullptr);
      if (now > 1700000000 && at > now && at-now <= 60) retryAt.store(millis()+(at-now)*1000);
      std::lock_guard<std::mutex> lock(stateMutex);
      state.active = true; state.result = read("/.crosspoint/orbify/refresh.status");
      state.percent = Storage.exists(FRESH)?0:strtoul(read(CHECKPOINT).c_str(),nullptr,10);
      if(!userAuthorized.load() && state.result!=AUTH_PAUSE){
        state.result="Paused: refresh interrupted. Choose Start over to retry";state.paused=true;state.retryable=true;state.finished=true;
        LOG_INF("ORB","Retained refresh checkpoint: idle until explicit user Retry");
      }
      if (state.result == MEMORY_PAUSE) terminalThisBoot.store(true);
      if (state.result == STORAGE_PAUSE) { storageTimedOut.store(true); terminalThisBoot.store(true); }
      if (state.result == AUTH_PAUSE) { authRejected.store(true); terminalThisBoot.store(true); }
      state.paused = state.result.find("Waiting") == 0 || state.result.find("Paused") == 0;
      state.failures = state.result == MEMORY_PAUSE || state.result == STORAGE_PAUSE || state.result == AUTH_PAUSE || state.result.find("Paused: can't reach your server") == 0 ? 1 : 0;
    }
  }
  static bool recoveryChecked = false;
  if (!recoveryChecked && Storage.ready()) {
    recoveryChecked = true;
    if (Storage.exists(CRASHED)) {
      if (!requested() && !incrementalRequested.load() && !fresh.load()) {
        showCrash();
        terminalThisBoot.store(true);
        return;
      }
    } else if (attempt.exhausted()) {
      quarantine();
      return;
    }
  }
  if (tailnetWait.load()) {
    if (tailnet_status() != TAILNET_CONNECTED) return;
    tailnetWait.store(false);
    retryAt.store(0);
  }
  if (tailnetPriority.load()) return;
  const auto retry = retryAt.load();
  if (sleeping.load() || terminalThisBoot.load() || running.load() || !Storage.ready() ||
      (retry && static_cast<int32_t>(millis() - retry) < 0))
    return;
  static unsigned long checkedAt = 0;
  if (!fresh.load() && checkedAt && millis() - checkedAt < 1000) return;
  checkedAt = millis();
  if (!requested() && !incrementalRequested.load()) {
    static bool loadedResult = false;
    if (!loadedResult) {
      loadedResult = true;
      const auto result = read(RESULT);
      const auto at=result=="Done"?OrbifyMirror::savedAt():0;
      const auto words=result=="Done"?OrbifyRefreshTime::done(at):result;
      std::lock_guard<std::mutex> lock(stateMutex);
      if (!state.active && (result.find("Stopped at ") == 0 || result == "Done" || result == "Cancelled")) {
        state.result = words;state.complete=result=="Done";state.completedAt=at;
        if (result == "Done") state.percent = 100;
        state.finished = true;
        state.active = true;
      }
    }
    return;
  }
  if(!userAuthorized.load())return;
  if(requested())OrbifyRefreshAdmission::begin();
  if(requested()&&OrbifyRefreshAdmission::failed()){terminalThisBoot.store(true);publish(MEMORY_PAUSE,true,true);std::lock_guard<std::mutex> lock(stateMutex);state.finished=true;return;}
  if(requested()&&(!OrbifyRefreshAdmission::ready()||!OrbifyRefreshAdmission::presented()))return;
  // A foreground Home request can still be draining after Back. Never share
  // the catalog temp file or retained transport with a replacement worker.
  if(OrbifyHomeRefresh::busy()){OrbifyHomeRefresh::cancel();return;}
#if !CROSSINK_TAILNET_TLS_PSRAM
  if(!c3StatusOpen.load())return;
#endif
  if (fresh.load() && !requested()) write(REQUEST, "1\n");
  if (incrementalRequested.load() && !requested() && WiFi.status()!=WL_CONNECTED) return;
  if (!OrbifyRefreshAdmission::ready() && ESP.getFreeHeap() < OrbifyHeap::KEPT_CONNECTION_MIN_FREE) {
    const auto since = admissionWaitAt.load();
    if (!since) {
      admissionWaitAt.store(millis());
      OrbifyHeap::roomForRequest("Full refresh worker");  // one numeric reason per wait
      publish("Waiting for memory", true);
    } else if (millis()-since >= 120000) {
      terminalThisBoot.store(true); publish(MEMORY_PAUSE, true, true); return;
    }
    retryAt.store(millis()+1000); return;
  }
  admissionWaitAt.store(0);
  // The upstream lazy store marks its load attempted before populating fields;
  // it is not a cross-task initialization barrier. Load on the main task before
  // the worker and Home can ask for the account concurrently. Otherwise Home
  // can wire the sync tile as an account-less Library action until reopened.
  (void)BOOKORBIT_STORE.hasCredentials();
  {
    // Serialize worker admission against MicroLink requesting the same internal RAM.
    std::lock_guard<std::mutex> lock(stateMutex);
    if (tailnetPriority.load() || tailnetWait.load()) return;
    running.store(true);
    stackReleased.store(false);
  }
  stopping.store(false);
  // This task can reach flash writes (Wi-Fi PHY / Tailscale peer NVS).
  // Its stack must remain accessible with the flash/PSRAM cache disabled.
  // Library-sized JSON and indexes still use the separate PSRAM arena.
  BaseType_t created;
  staticWorker.store(OrbifyRefreshAdmission::ready());
  if(staticWorker.load()){
    OrbifyRefreshAdmission::workerStarting();static StaticTask_t taskStorage;
    const auto handle=xTaskCreateStatic(task,"orb_catalog",OrbifyRefreshAdmission::stackBytes(),nullptr,1,static_cast<StackType_t*>(OrbifyRefreshAdmission::stack()),&taskStorage);
#ifndef SIMULATOR
    taskHandle=handle;
#endif
    created=handle?pdPASS:0;
  }else{
    created=xTaskCreateWithCaps(task,"orb_catalog",orbify::heap::bulkStackBytes(CROSSINK_TAILNET_TLS_PSRAM),nullptr,1,
#ifdef SIMULATOR
      nullptr,
#else
      &taskHandle,
#endif
      MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT);
  }
  if (created != pdPASS) {
    OrbifyRefreshAdmission::finish();OrbifyRefreshAdmission::reaped();
    stackReleased.store(true);
    running.store(false);
    if(staticWorker.load()){
      terminalThisBoot.store(true);publish(MEMORY_PAUSE,true,true);
      std::lock_guard<std::mutex> lock(stateMutex);state.finished=true;
      LOG_ERR("ORB","Reserved refresh task could not start; memory pause");return;
    }
    publish("Waiting for memory", true);
    retryAt.store(millis()+1000);
    LOG_ERR("ORB", "Full refresh: couldn't allocate worker; waiting for memory, request retained");
  }
}
void credentialsChanging() {
  stopForSleep();
  authRejected.store(false);
  // Quiesce the task before the settings callback mutates shared credentials.
  // An old account's queued inventory is never resumed on a different account.
  attempt.complete();
  bootAttempt.complete();
  Storage.remove(CRASHED);
  Storage.remove(REQUEST);
  Storage.remove(CHECKPOINT);
  Storage.remove("/.crosspoint/orbify/small.state");
  Storage.remove("/.crosspoint/orbify/small.state.tmp");
  Storage.remove(RESULT);
  Storage.remove("/.crosspoint/orbify/mirror.state");
  Storage.remove("/.crosspoint/orbify/refresh.status");
  Storage.remove("/.crosspoint/orbify/refresh.retry");
  Storage.remove("/.crosspoint/orbify/mirror.view");
  terminalThisBoot.store(true);incrementalRequested.store(false);
  tailnetWait.store(false);
  std::lock_guard<std::mutex> lock(stateMutex);
  state = Snapshot{};
}
void beforeRestart() {
  // Orderly software transitions are not crashes. Drain before the restart's
  // render lock or filesystem flush; let the scheduler resume if it is cancelled.
  stopForSleep();
  stopping.store(false);
  sleeping.store(false);
}
void stopForSleep() {
  OrbifyWifi::cancelTailnetWait();
  sleeping.store(true);
  stopping.store(true);
  // Never shut down the SD filesystem underneath a TLS transfer or queue
  // checkpoint.
  while (running.load()) { checkStorageDeadline(); delay(20); }
#ifndef SIMULATOR
  while (taskHandle) {
    reap();
    if (taskHandle) delay(1);
  }
#endif
  bootComplete();
}
}  // namespace OrbifyMirror
#ifdef SIMULATOR
extern "C" void orbify_sim_c3_park_tick() {
  if(millis()>2000 && WiFi.status()==WL_CONNECTED && !OrbifyMirror::keepsParkedNetwork()) {
    LOG_INF("ORB","SIMRESOURCE parked display idle fallback");
    SavedWifiConnect::disconnect();
  }
}
#endif
#endif
