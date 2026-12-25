// SPDX-License-Identifier: GPL-3.0-or-later
#include "RefreshAdmission.h"
#include "SilentRestart.h"
#include "TailnetNetPhase.h"
#include "core/FixedArena.h"
#include "core/HeapBudget.h"
#include "network/SavedWifiConnect.h"
#include <Arduino.h>
#include <CrossInkTailnetCuts.h>
#include <HalStorage.h>
#include <Logging.h>
#include <atomic>
#include <cstring>
#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <mutex>
extern bool tlsArenaAttachRefresh(void *, size_t);
extern void tlsArenaUseRefreshTask();
extern void tlsArenaInitRefresh();
extern void tlsArenaRelease();
extern bool tlsArenaActive();
extern "C" bool tailnet_refresh_display_park();
namespace OrbifyRefreshAdmission {
namespace {
constexpr const char *PENDING = "/.crosspoint/orbify/refresh.pending";
constexpr const char *SPENT = "/.crosspoint/orbify/refresh.restarted";
constexpr const char *START = "/.crosspoint/orbify/mirror.start";
constexpr unsigned CHUNKS = 6;
constexpr size_t CHUNK = 2048;
std::atomic<bool> held{false}, want{false}, shown{false}, borrowed{false},
    bad{false}, restart{false};
bool retried = false;
std::atomic<bool> finishing{false};
uint32_t prepareAt = 0;
void *tls = nullptr;
void *taskStack = nullptr;
uint8_t *transfer = nullptr;
void *pages[CHUNKS]{};
orbify::memory::FixedArena json[CHUNKS];
std::atomic<TaskHandle_t> owner{nullptr};
std::atomic<bool> workerLive{false};
std::mutex mutex;
bool marker(const char *path) {
  HalFile file;
  if (!Storage.openFileForWrite("ORB", path, file))
    return false;
  return file.write(uint8_t('1')) == 1 && file.sync();
}
void drop() {
  for (unsigned i = 0; i < CHUNKS; ++i) {
    heap_caps_free(pages[i]);
    pages[i] = nullptr;
    json[i].reset(nullptr, 0);
  }
  heap_caps_free(transfer);
  transfer = nullptr;
  heap_caps_free(tls);
  tls = nullptr;
}
bool reserve() {
  if (held.load())
    return true;
#ifdef SIMULATOR
  if (const char *fail = std::getenv("ORBIFY_SIM_RESERVE_FAIL"))
    if (!strcmp(fail, "always") || (!retried && !strcmp(fail, "once")))
      return false;
#endif
  constexpr unsigned internal = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
  constexpr unsigned memory =
      (CROSSINK_TAILNET_TLS_PSRAM ? MALLOC_CAP_SPIRAM : MALLOC_CAP_INTERNAL) |
      MALLOC_CAP_8BIT;
  tls = heap_caps_malloc(CROSSINK_TAILNET_TLS_PSRAM ? 65536 : 32768, memory);
  taskStack = heap_caps_malloc(stackBytes(), internal);
  transfer = static_cast<uint8_t *>(heap_caps_malloc(2048, memory));
  bool good = tls && taskStack && transfer;
  if (!CROSSINK_TAILNET_TLS_PSRAM)
    for (unsigned i = 0; i < CHUNKS; ++i) {
      pages[i] = heap_caps_malloc(CHUNK, internal);
      good = good && pages[i];
      json[i].reset(pages[i], CHUNK);
    }
  if (!good) {
    LOG_ERR("MEM", "Refresh reserve failed: TLS=%d stack=%d body=%d internal=%u largest=%u psram=%u",
            tls != nullptr, taskStack != nullptr, transfer != nullptr,
            unsigned(heap_caps_get_free_size(internal)),
            unsigned(heap_caps_get_largest_free_block(internal)),
            unsigned(heap_caps_get_free_size(MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT)));
    drop();
    heap_caps_free(taskStack);
    taskStack = nullptr;
    return false;
  }
  if (!tlsArenaAttachRefresh(tls, CROSSINK_TAILNET_TLS_PSRAM ? 65536 : 32768)) {
    drop();
    heap_caps_free(taskStack);
    taskStack = nullptr;
    return false;
  }
  held.store(true);
  LOG_INF("ORB",
          "Refresh reserve ready before networking: TLS=%u body=2048 JSON=%u "
          "stack=%u",
          CROSSINK_TAILNET_TLS_PSRAM ? 65536u : 32768u,
          CROSSINK_TAILNET_TLS_PSRAM ? 0u : unsigned(CHUNKS * CHUNK),
          unsigned(stackBytes()));
  return true;
}
void shortage() {
  if (retried) {
    bad.store(true);
    restart.store(false);
    LOG_ERR("ORB",
            "Refresh reserve unavailable after one clean boot; memory pause");
    return;
  }
  if (!marker(SPENT) || !marker(START) || !marker(PENDING)) {
    bad.store(true);
    return;
  }
  restart.store(true);
  prepareAt = millis();
  LOG_INF("ORB", "Refresh admission: one clean-heap restart pending; no "
                 "network request started");
}
} // namespace
void initBootHooks() { tlsArenaInitRefresh(); }
bool pendingBoot() {
  char text[2]{};
  return Storage.exists("/.crosspoint/orbify/mirror.request") &&
         Storage.readFileToBuffer(PENDING, text, sizeof(text)) &&
         text[0] == '1';
}
void earlyBoot(bool refreshBoot) {
  const bool pending = pendingBoot();
  if (pending) {
    if (!Storage.remove(PENDING)) {
      bad.store(true);
      want.store(true);
      return;
    }
    retried = true;
    marker(START);
    LOG_INF("ORB",
            "Refresh admission: pending flag consumed before reserve/run");
  }
  if (!pending && !refreshBoot)
    return;
  if (!pending) {
    // Only a new explicit request clears the spent latch. A later Retry or
    // interrupted boot cannot buy another automatic restart.
    retried = Storage.exists(SPENT);
  }
  want.store(true);
  reserve();
}
void newRequest() {
  Storage.remove(PENDING);
  Storage.remove(SPENT);
  retried = false;
  bad.store(false);
  restart.store(false);
  shown.store(false);
  want.store(true);
  if (!workerLive.load())
    reserve();
}
void begin() {
  if (!want.exchange(true)) {
    retried = Storage.exists(SPENT);
    shown.store(false);
    bad.store(false);
  }
  // Start over may arrive while the previous worker is still unwinding.
  // Reserve only after its task has been reaped, with a fresh paint/admission
  // barrier. An earlier failed reserve must not strand Preparing forever.
  if (!held.load() && !workerLive.load() && !bad.load() && !restart.load()) {
    shown.store(false);
    reserve();
  }
}
bool ready() { return held.load() && !bad.load(); }
bool active() { return want.load(); }
bool failed() { return bad.load(); }
bool preparing() { return active() && !ready() && !failed(); }
bool presented() { return shown.load(); }
bool parked() { return borrowed.load(); }
void present() {
  if (shown.exchange(true) || bad.load())
    return;
  // Never park a Preparing screen: its Cancel/Back controls must remain live.
  // The normal busy frame was painted with ready()==true before this barrier.
  if (!ready()) {
    shortage();
    return;
  }
  if (!CROSSINK_TAILNET_TLS_PSRAM) {
    borrowed.store(tailnet_refresh_display_park());
    if (!borrowed.load()) {
      tlsArenaRelease();
      held.store(false);
      reaped();
      shortage();
    }
  }
}
void poll() {
#ifdef SIMULATOR
  if (finishing) {
    reaped();
    return;
  }
#endif
  if (bad.load() && !workerLive.load()) {
    reaped();
    return;
  }
  if (restart.load() && shown.load() && millis() - prepareAt >= 750) {
    restart.store(false);
    silentRestartToNetwork(NetworkBootTarget::BOOKORBIT_HOME_REFRESH);
  }
}
void cancel() {
  restart.store(false);
  Storage.remove(PENDING);
  want.store(false);
  if (!workerLive.load()) {
    tlsArenaRelease();
    held.store(false);
    finishing = true;
    reaped();
  }
}
void workerStarting() { workerLive.store(true); }
void bindTask() {
  owner.store(xTaskGetCurrentTaskHandle());
  tlsArenaUseRefreshTask();
}
void finish() {
  tlsArenaRelease();
  held.store(false);
  want.store(false);
  finishing = true;
}
void reaped() {
  if (tlsArenaActive())
    return;
  std::lock_guard<std::mutex> guard(mutex);
  for (auto &arena : json)
    if (arena.inUse())
      return;
  drop();
  heap_caps_free(taskStack);
  taskStack = nullptr;
  owner.store(nullptr);
  workerLive.store(false);
  finishing = false;
  if (borrowed.exchange(false)) {
    SavedWifiConnect::disconnect();
    tailnet_display_unpark();
  }
}
void *stack() { return taskStack; }
size_t stackBytes() {
  return orbify::heap::bulkStackBytes(CROSSINK_TAILNET_TLS_PSRAM);
}
uint8_t *body() { return transfer; }
size_t bodyBytes() { return transfer ? 2048 : 0; }
bool jsonOwner() {
  return !CROSSINK_TAILNET_TLS_PSRAM && held.load() &&
         owner.load() == xTaskGetCurrentTaskHandle();
}
bool jsonOwns(const void *p) {
  std::lock_guard<std::mutex> guard(mutex);
  for (auto &arena : json)
    if (arena.owns(p))
      return true;
  return false;
}
void *jsonAllocate(size_t n) {
  std::lock_guard<std::mutex> guard(mutex);
  for (auto &arena : json)
    if (auto *p = arena.allocate(n))
      return p;
  return nullptr;
}
void jsonFree(void *p) {
  std::lock_guard<std::mutex> guard(mutex);
  for (auto &arena : json)
    if (arena.owns(p)) {
      arena.release(p);
      return;
    }
}
void *jsonReallocate(void *p, size_t n) {
  if (!p)
    return jsonAllocate(n);
  if (!n) {
    jsonFree(p);
    return nullptr;
  }
  size_t old = 0;
  {
    std::lock_guard<std::mutex> guard(mutex);
    for (auto &arena : json)
      if (arena.owns(p)) {
        old = arena.size(p);
        break;
      }
  }
  void *moved = jsonAllocate(n);
  if (moved) {
    memcpy(moved, p, old < n ? old : n);
    jsonFree(p);
  }
  return moved;
}
} // namespace OrbifyRefreshAdmission
extern "C" bool booksync_refresh_reserved() {
  return OrbifyRefreshAdmission::ready();
}
