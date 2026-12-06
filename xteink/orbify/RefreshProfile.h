// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
// Opt-in numeric telemetry. Never accepts paths, URLs, account data or titles.
#ifdef BOOKSYNC_REFRESH_PROFILE
#include <esp_timer.h>
#include <Logging.h>
#include <atomic>
namespace RefreshProfile {
struct Counts {
  uint64_t elapsed=0, network=0, storage=0, requests=0, received=0;
  uint64_t reads=0, readBytes=0, writes=0, writeBytes=0, opens=0;
};
inline Counts counts[7];
struct HalCounts {std::atomic<uint64_t> us{0},reads{0},readBytes{0},writes{0},writeBytes{0},opens{0},metadata{0},syncs{0};};
inline HalCounts hal[7];
struct HalIO {int64_t began=esp_timer_get_time();unsigned p;explicit HalIO(unsigned phase):p(phase){}~HalIO(){hal[p].us+=esp_timer_get_time()-began;}};
inline std::atomic<unsigned> phase{0};
inline int64_t at=0;
inline unsigned ioDepth=0;
inline void reset(){for(auto& c:counts)c={};for(auto& h:hal){h.us=0;h.reads=0;h.readBytes=0;h.writes=0;h.writeBytes=0;h.opens=0;h.metadata=0;h.syncs=0;}phase=0;at=esp_timer_get_time();}
inline void select(unsigned next){const auto now=esp_timer_get_time();counts[phase].elapsed+=now-at;at=now;phase=next;}
struct IO {
  int64_t began=esp_timer_get_time();unsigned p=phase;bool outer=(ioDepth++==0);
  ~IO(){--ioDepth;if(outer)counts[p].storage+=esp_timer_get_time()-began;}
};
inline void report(){
  select(phase);
  for(unsigned i=0;i<7;++i){const auto& c=counts[i];
    LOG_INF("ORB","RPROF phase=%u us=%llu netUs=%llu sdUs=%llu requests=%llu received=%llu reads=%llu readBytes=%llu writes=%llu writeBytes=%llu opens=%llu",i,
      c.elapsed,c.network,c.storage,c.requests,c.received,c.reads,c.readBytes,c.writes,c.writeBytes,c.opens);
    const auto& h=hal[i];
    LOG_INF("ORB","RHAL phase=%u us=%llu reads=%llu readBytes=%llu writes=%llu writeBytes=%llu opens=%llu metadata=%llu syncs=%llu",i,
      h.us.load(),h.reads.load(),h.readBytes.load(),h.writes.load(),h.writeBytes.load(),h.opens.load(),h.metadata.load(),h.syncs.load());
  }
}
}
#define REFRESH_HAL_IO() RefreshProfile::HalIO profileHalIO(RefreshProfile::phase)
#define REFRESH_HAL_COUNT(field,n) (RefreshProfile::hal[profileHalIO.p].field+=(n))
#define REFRESH_IO() RefreshProfile::IO profileIO
#define REFRESH_COUNT(field,n) (RefreshProfile::counts[RefreshProfile::phase].field+=(n))
#else
#define REFRESH_HAL_IO() ((void)0)
#define REFRESH_HAL_COUNT(field,n) ((void)0)
#define REFRESH_IO() ((void)0)
#define REFRESH_COUNT(field,n) ((void)0)
#endif
