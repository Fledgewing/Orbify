// SPDX-License-Identifier: GPL-3.0-or-later
#include "RefreshNetwork.h"
#include "core/TunnelWindow.h"
#include <Arduino.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <mutex>
#include <cstdlib>
#include <cstring>
#include <Logging.h>
#include <I18n.h>
namespace OrbifyRefreshNetwork {
namespace {
struct Slot { TaskHandle_t task=nullptr;Context* context=nullptr; } slots[2];
std::mutex mutex;
Context* current() {
  const auto task=xTaskGetCurrentTaskHandle();
  std::lock_guard<std::mutex> lock(mutex);
  for(const auto& slot:slots)if(slot.context && slot.task==task)return slot.context;
  return nullptr;
}
}
Scope::Scope(Context& value):context(&value) {
  context->tunnelWaiting.store(false);context->tunnelStarted.store(false);context->tunnelAt.store(0);
  std::lock_guard<std::mutex> lock(mutex);
  for(auto& slot:slots)if(!slot.context){slot={xTaskGetCurrentTaskHandle(),context};return;}
  context->cancel.store(true);context=nullptr;
}
Scope::~Scope(){std::lock_guard<std::mutex> lock(mutex);for(auto& slot:slots)if(slot.context==context)slot={};}
orbify::bulk::IndexContext* indexes(){static orbify::bulk::IndexContext foreground;if(auto* ctx=current())return &ctx->indexes;return &foreground;}
bool active(){return current()!=nullptr;}
void bufferWait(bool waiting,uint32_t elapsed){if(auto* ctx=current()){ctx->bufferWaiting.store(waiting);if(elapsed&&ctx->requestAt.load())ctx->requestAt.fetch_add(elapsed);}}
void beginRequest(){if(auto* ctx=current())ctx->requestAt.store(millis()|1u);}
void endRequest(){if(auto* ctx=current())ctx->requestAt.store(0);}
void fail(Failure value){if(auto* ctx=current()){auto none=Failure::None;ctx->failure.compare_exchange_strong(none,value);}}
Failure failure(){if(auto* ctx=current())return ctx->failure.load();return Failure::None;}
bool stopped(){
  auto* ctx=current();if(!ctx)return false;
  const auto at=ctx->requestAt.load();
  if(at && !ctx->tunnelWaiting.load() && !ctx->bufferWaiting.load() && int32_t(millis()-at)>=10000){auto none=Failure::None;ctx->failure.compare_exchange_strong(none,Failure::Timeout);}
  return ctx->cancel.load()||ctx->failure.load()!=Failure::None;
}
const char* message(Failure value){
  switch(value){
    case Failure::Dns:return "Can't reach your server: its name couldn't be found (DNS)";
    case Failure::Tls:return "Can't reach your server: a secure connection couldn't be established (TLS)";
    case Failure::Tunnel:return "Can't reach your server: your server isn't answering on Tailscale";
    case Failure::Timeout:return "Can't reach your server: the connection timed out";
    case Failure::Auth:return "Sign in to BookOrbit to refresh";
    case Failure::Memory:return tr(STR_ORBIFY_REFRESH_MEMORY);
    case Failure::Busy:return tr(STR_ORBIFY_SERVER_BUSY);
    case Failure::Response:return "Your server couldn't complete the refresh";
    default:return "Can't reach your server: the connection failed";
  }
}
uint32_t tunnelStart(uint32_t startup,uint32_t now){
  const auto began=orbify::tunnel::startupAnchor(startup,now);
  if(auto* ctx=current()){
    if(!ctx->tunnelStarted.load()){ctx->tunnelAt.store(began);ctx->tunnelStarted.store(true);}
    return ctx->tunnelAt.load();
  }
  return began;
}
void tunnelWait(bool waiting){if(auto* ctx=current()){
  ctx->tunnelWaiting.store(waiting);
  if(!waiting && ctx->requestAt.load())ctx->requestAt.store(millis()|1u);
}}
bool simulateFailure(){
#ifdef SIMULATOR
  if(!active())return false;
  const char* mode=std::getenv("ORBIFY_SIM_REFRESH_FAILURE");if(!mode)return false;
  // Fake transport completes one bounded connect attempt, without contacting a peer.
  const char* wait=std::getenv("ORBIFY_SIM_REFRESH_CONNECT_MS");
  const unsigned duration=wait?std::strtoul(wait,nullptr,10):1000;
  const bool session=!std::strcmp(mode,"late_session");
  if(session)tunnelWait(true);
  const auto now=millis();const auto began=session?tunnelStart(now,now):now;while(millis()-began<duration&&!stopped())delay(10);
  if(session){tunnelWait(false);return stopped();}
  if(!std::strcmp(mode,"no_session"))fail(Failure::Tunnel);
  else if(!std::strcmp(mode,"dns"))fail(Failure::Dns);
  else if(!std::strcmp(mode,"tls"))fail(Failure::Tls);
  else fail(Failure::Connect); // errno 113 / connection refusal
  LOG_INF("ORB","SIMREFRESH transport failed: reason=%u attempts=1",unsigned(failure()));
  return true;
#else
  return false;
#endif
}
}
extern "C" bool booksync_http_cancelled(){return OrbifyRefreshNetwork::stopped();}
extern "C" unsigned booksync_http_budget_ms(){return OrbifyRefreshNetwork::active()?OrbifyRefreshNetwork::CONNECT_MS:0;}
extern "C" void booksync_http_failure(unsigned value){OrbifyRefreshNetwork::fail(static_cast<OrbifyRefreshNetwork::Failure>(value));}

extern "C" void booksync_http_connected(){OrbifyRefreshNetwork::endRequest();}

extern "C" orbify::bulk::IndexContext* booksync_index_context(){return OrbifyRefreshNetwork::indexes();}
