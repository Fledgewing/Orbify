// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
// Opt-in numeric telemetry. Never accepts paths, URLs, account data or titles.
#ifdef BOOKSYNC_REFRESH_PROFILE
#include <esp_timer.h>
#include <Logging.h>
namespace RefreshProfile {
struct Counts {
  uint64_t elapsed=0, network=0, storage=0, requests=0, received=0;
  uint64_t reads=0, readBytes=0, writes=0, writeBytes=0, opens=0;
};
inline Counts counts[7];
inline unsigned phase=0;
inline int64_t at=0;
inline unsigned ioDepth=0;
inline void reset(){for(auto& c:counts)c={};phase=0;at=esp_timer_get_time();}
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
  }
}
}
#define REFRESH_IO() RefreshProfile::IO profileIO
#define REFRESH_COUNT(field,n) (RefreshProfile::counts[RefreshProfile::phase].field+=(n))
#else
#define REFRESH_IO() ((void)0)
#define REFRESH_COUNT(field,n) ((void)0)
#endif
