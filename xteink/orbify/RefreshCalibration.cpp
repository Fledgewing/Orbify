// SPDX-License-Identifier: GPL-3.0-or-later
#include "RefreshProfile.h"
#ifdef BOOKSYNC_REFRESH_PROFILE
#include <HalStorage.h>
#include <esp_heap_caps.h>
#include <memory>
#include <cstring>
#include "RefreshAdmission.h"
namespace RefreshProfile {
void calibrate(){
  constexpr const char* request="/.crosspoint/profile-sd.request";
  constexpr const char* temporary="/.crosspoint/profile-sd.tmp";
  if(!Storage.exists(request))return;
  constexpr size_t bytes=4*1024*1024;
  std::unique_ptr<uint8_t,void(*)(void*)> memory(nullptr,heap_caps_free);
#if CROSSINK_TAILNET_TLS_PSRAM
  constexpr size_t chunk=64*1024;
  memory.reset(static_cast<uint8_t*>(heap_caps_malloc(chunk,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT)));
  auto* buffer=memory.get();
#else
  constexpr size_t chunk=2048;
  auto* buffer=OrbifyRefreshAdmission::body();
#endif
  if(!buffer)return;
  std::memset(buffer,0xa5,chunk);HalFile file;
  if(!Storage.openFileForWrite("ORB",temporary,file))return;
  auto began=esp_timer_get_time();bool ok=true;
  for(size_t at=0;at<bytes&&ok;at+=chunk)ok=file.write(buffer,chunk)==chunk;
  ok=ok&&file.sync();const auto writeUs=esp_timer_get_time()-began;file.close();
  if(!Storage.openFileForRead("ORB",temporary,file))return;
  began=esp_timer_get_time();
  for(size_t at=0;at<bytes&&ok;at+=chunk)ok=file.read(buffer,chunk)==int(chunk);
  const auto readUs=esp_timer_get_time()-began;file.close();
  Storage.remove(temporary);Storage.remove(request);
  LOG_INF("ORB","RCAL bytes=%u chunk=%u writeUs=%llu readUs=%llu ok=%u",unsigned(bytes),unsigned(chunk),writeUs,readUs,unsigned(ok));
}
}
#endif
