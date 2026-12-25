// SPDX-License-Identifier: GPL-3.0-or-later
#include <I18n.h>
#include <CrossInkTailnetCuts.h>
#include "HomeRefresh.h"
#include "RefreshNetwork.h"
#include "CacheStore.h"
#include "CopyRefresh.h"
#include "Mirror.h"
#include "SleepScreen.h"
#include <Arduino.h>
#include <WiFi.h>
#include <Logging.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/idf_additions.h>
#include <esp_heap_caps.h>
#include <mutex>
#include "network/BookOrbitCatalogClient.h"
#include "network/SavedWifiConnect.h"
#include "CrossPointState.h"
#include <HalClock.h>
#include <WallClock.h>
namespace OrbifyHomeRefresh {
namespace {
std::mutex mutex;
Snapshot state;
BookOrbitHomeStore::CoverSizes coverSizes;
OrbifyRefreshNetwork::Context context;
#ifndef SIMULATOR
TaskHandle_t handle=nullptr;
#endif
bool stop(){return context.cancel.load()||OrbifyRefreshNetwork::stopped();}
void progress(void*,size_t lists,size_t total,size_t books,size_t covers){
  std::lock_guard<std::mutex> lock(mutex);
  state.lists=lists;state.total=total;state.books=books;state.covers=covers;
}
void scan(void*,BookOrbitDeviceScan::Step step,size_t done,size_t total){
  std::lock_guard<std::mutex> lock(mutex);state.scanStep=step;state.scanDone=done;state.scanTotal=total;
}
void run(){
  bool offline;{std::lock_guard<std::mutex> lock(mutex);offline=state.offline;}
  bool ok=false;BookOrbitDeviceScan::Summary summary;
  const BookOrbitDeviceScan::Progress scanning{nullptr,scan};
  if(offline){BookOrbitDeviceScan::prepare(stop,&scanning);ok=!stop();}
  else if(!stop() && (WiFi.status()==WL_CONNECTED || SavedWifiConnect::connect(stop))){
    if(halClock.isAvailable())halClock.syncSystemTimeFromNTP();
    WallClock::checkpoint();
    OrbifyRefreshNetwork::Scope scope(context);
    OrbifyCache::ScopedMode refresh(orbify::cache::Mode::Refresh);
    BookOrbitCatalogClient::Session session;
    std::vector<BookOrbitCatalogSection> root;
    progress(nullptr,0,BookOrbitHomeSnapshot::SHELVES+3,0,0);
    ok=BookOrbitCatalogClient::fetchRootSections(root)&&!stop();
    if(ok)ok=BookOrbitHomeStore::refresh(stop,coverSizes,[](void*,size_t done,size_t total,size_t books,size_t covers){progress(nullptr,done+1,total+1,books,covers);},nullptr)&&!stop();
#if CROSSINK_TAILNET_ORBIFY_MIRROR
    if(ok){OrbifyMirror::refreshChanged(stop);ok=!stop();}
#endif
    if(ok){summary=BookOrbitDeviceScan::run(stop,&scanning);ok=!stop();}
#if CROSSINK_TAILNET_ORBIFY_COPY_REFRESH
    if(ok){OrbifyCopyRefresh::detect(stop);if(!stop())OrbifyCopyRefresh::run(stop,120000UL,"Home");ok=!stop();}
#endif
#if CROSSINK_TAILNET_ORBIFY_SLEEP
    if(ok){OrbifySleep::topUp(APP_STATE.openEpubPath,stop,40000,nullptr,OrbifySleep::Connection::Own);ok=!stop();}
#endif
  }
  if(!offline)SavedWifiConnect::disconnect();
  const auto reason=context.failure.load();
  {
    std::lock_guard<std::mutex> lock(mutex);
    state.ok=ok;state.summary=summary;state.cancelled=context.cancel.load();
    state.result=state.cancelled?"Cancelled":ok?(offline?"Books checked":"Refresh done"):OrbifyRefreshNetwork::message(reason==OrbifyRefreshNetwork::Failure::None?OrbifyRefreshNetwork::Failure::Response:reason);
    state.done=true;
  }
  LOG_INF("ORB","Home refresh worker finished: ok=%d cancelled=%d reason=%u attempts=1",ok,context.cancel.load(),unsigned(reason));
}
void task(void*){
  run(); // Scope and all request buffers unwind before the stack can be reaped.
  {std::lock_guard<std::mutex> lock(mutex);state.busy=false;}
#ifdef SIMULATOR
  vTaskDelete(nullptr);
#else
  vTaskSuspend(nullptr);
#endif
}
}
void service(){
#ifndef SIMULATOR
  if(handle && eTaskGetState(handle)==eSuspended){vTaskDeleteWithCaps(handle);handle=nullptr;}
#endif
}
bool busy(){std::lock_guard<std::mutex> lock(mutex);return state.busy;}
uint32_t start(const BookOrbitHomeStore::CoverSizes& sizes,bool offline){
  service();std::lock_guard<std::mutex> lock(mutex);
#ifndef SIMULATOR
  if(handle)return 0;
#endif
  if(state.busy)return 0;
  const auto id=state.id+1;state=Snapshot{};state.id=id;state.busy=true;state.offline=offline;
  state.result=offline?"Checking books on this reader":"Refreshing";coverSizes=sizes;
  context.cancel.store(false);context.failure.store(OrbifyRefreshNetwork::Failure::None);context.requestAt.store(0);
  const auto created=xTaskCreateWithCaps(task,"orb_home",16384,nullptr,1,
#ifdef SIMULATOR
      nullptr,
#else
      &handle,
#endif
      MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT);
  if(created!=pdPASS){state.busy=false;state.done=true;state.result="Refresh needs more free memory";}
  LOG_INF("ORB","Home refresh explicitly started: id=%lu offline=%d",static_cast<unsigned long>(id),offline);
  return id;
}
Snapshot snapshot(uint32_t id){
  std::lock_guard<std::mutex> lock(mutex);
  if(id!=state.id)return {};
  auto out=state;
  const auto at=context.requestAt.load();
  if(out.busy&&at&&!context.tunnelWaiting.load()&&int32_t(millis()-at)>=10000){auto none=OrbifyRefreshNetwork::Failure::None;context.failure.compare_exchange_strong(none,OrbifyRefreshNetwork::Failure::Timeout);}
  if(out.busy&&context.tunnelWaiting.load())out.result=tr(STR_ORBIFY_CONNECTING_TAILSCALE);
  const auto reason=context.failure.load();
  if(!out.cancelled && reason!=OrbifyRefreshNetwork::Failure::None){out.ok=false;out.result=OrbifyRefreshNetwork::message(reason);}
  if(context.cancel.load()){out.cancelled=true;out.result="Cancelled";}
  return out;
}
void cancel(uint32_t id){std::lock_guard<std::mutex> lock(mutex);if(!id||state.id==id)context.cancel.store(true);}
bool quiesce(uint32_t timeoutMs){
  cancel();const auto at=millis();
  while(true){service();{std::lock_guard<std::mutex> lock(mutex);if(!state.busy)return true;}
    if(millis()-at>=timeoutMs){LOG_ERR("ORB","Home refresh still stopping; transition deferred");return false;}delay(10);}
}
}
