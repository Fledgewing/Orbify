// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
// Opt-in numeric telemetry. Never accepts paths, URLs, account data or titles.
#ifdef BOOKSYNC_REFRESH_PROFILE
#include <esp_timer.h>
#include <Logging.h>
#include <atomic>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
namespace RefreshProfile {
struct Counts {
  uint64_t elapsed=0, network=0, storage=0, requests=0, received=0;
  uint64_t cpu=0,networkCpu=0,freeUs=0,freeCalls=0;
  uint64_t reads=0, readBytes=0, writes=0, writeBytes=0, opens=0;
  uint64_t closeUs=0,inflateUs=0,filterUs=0,parseUs=0,storeUs=0,detailUs=0,projectUs=0,fastIds=0,gzipReplies=0,identityReplies=0;
};
inline Counts counts[7];
struct HalCounts {std::atomic<uint64_t> us{0},reads{0},readBytes{0},writes{0},writeBytes{0},opens{0},metadata{0},syncs{0};};
inline HalCounts hal[7];
struct HalIO {int64_t began=esp_timer_get_time();unsigned p;explicit HalIO(unsigned phase):p(phase){}~HalIO(){hal[p].us+=esp_timer_get_time()-began;}};
inline std::atomic<unsigned> phase{0};
inline int64_t at=0;
inline uint32_t cpuAt=0;
inline uint32_t cpuNow(){taskYIELD();TaskStatus_t status{};vTaskGetInfo(nullptr,&status,pdFALSE,eInvalid);return uint32_t(status.ulRunTimeCounter);}
void calibrate();
struct Stage {
  uint64_t& value;int64_t began=esp_timer_get_time();explicit Stage(uint64_t& counter):value(counter){}
  ~Stage(){value+=esp_timer_get_time()-began;}
};
struct FreeSpace {
  unsigned p=phase;int64_t began=esp_timer_get_time();
  ~FreeSpace(){counts[p].freeUs+=esp_timer_get_time()-began;++counts[p].freeCalls;}
};
inline unsigned ioDepth=0;
inline void reset(){for(auto& c:counts)c={};for(auto& h:hal){h.us=0;h.reads=0;h.readBytes=0;h.writes=0;h.writeBytes=0;h.opens=0;h.metadata=0;h.syncs=0;}phase=0;at=esp_timer_get_time();cpuAt=cpuNow();}
inline void select(unsigned next){const auto now=esp_timer_get_time();const auto cpu=cpuNow();counts[phase].elapsed+=now-at;counts[phase].cpu+=uint32_t(cpu-cpuAt);cpuAt=cpu;at=now;phase=next;}
struct IO {
  int64_t began=esp_timer_get_time();unsigned p=phase;bool outer=(ioDepth++==0);
  ~IO(){--ioDepth;if(outer)counts[p].storage+=esp_timer_get_time()-began;}
};
inline void report(){
  select(phase);
  for(unsigned i=0;i<7;++i){const auto& c=counts[i];
    LOG_INF("ORB","RPROF phase=%u us=%llu netUs=%llu sdUs=%llu requests=%llu received=%llu reads=%llu readBytes=%llu writes=%llu writeBytes=%llu opens=%llu",i,
      c.elapsed,c.network,c.storage,c.requests,c.received,c.reads,c.readBytes,c.writes,c.writeBytes,c.opens);
    LOG_INF("ORB","RCPU phase=%u us=%llu netCpuUs=%llu",i,c.cpu,c.networkCpu);
    LOG_INF("ORB","RFREE phase=%u us=%llu calls=%llu",i,c.freeUs,c.freeCalls);
    LOG_INF("ORB","RSPLIT phase=%u closeUs=%llu inflateUs=%llu filterUs=%llu parseUs=%llu storeUs=%llu detailUs=%llu projectUs=%llu fastIds=%llu gzip=%llu identity=%llu",i,c.closeUs,c.inflateUs,c.filterUs,c.parseUs,c.storeUs,c.detailUs,c.projectUs,c.fastIds,c.gzipReplies,c.identityReplies);
    const auto& h=hal[i];
    LOG_INF("ORB","RHAL phase=%u us=%llu reads=%llu readBytes=%llu writes=%llu writeBytes=%llu opens=%llu metadata=%llu syncs=%llu",i,
      h.us.load(),h.reads.load(),h.readBytes.load(),h.writes.load(),h.writeBytes.load(),h.opens.load(),h.metadata.load(),h.syncs.load());
  }
}
}
#define REFRESH_HAL_IO() RefreshProfile::HalIO profileHalIO(RefreshProfile::phase)
#define REFRESH_HAL_COUNT(field,n) (RefreshProfile::hal[profileHalIO.p].field+=(n))
#define REFRESH_STAGE(field) RefreshProfile::Stage profileStage(RefreshProfile::counts[RefreshProfile::phase].field)
#define REFRESH_IO() RefreshProfile::IO profileIO
#define REFRESH_COUNT(field,n) (RefreshProfile::counts[RefreshProfile::phase].field+=(n))
#else
#define REFRESH_HAL_IO() ((void)0)
#define REFRESH_HAL_COUNT(field,n) ((void)0)
#define REFRESH_STAGE(field) ((void)0)
#define REFRESH_IO() ((void)0)
#define REFRESH_COUNT(field,n) ((void)0)
#endif
