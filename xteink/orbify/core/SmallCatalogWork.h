// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstddef>
namespace orbify::small {
// Count mapped rows plus fixed per-query publication work, never queue bytes.
// A conservative 100 ms query publication budget is sixty 1.7 ms row
// mappings from the stalled phase. The optional cache reduces actual IO.
// The source pages and their totals are durable before local derivation starts.
// First-page metadata is real completed work, including when an old saved
// percentage predates this work model. No clock-derived advancement.
inline unsigned rankPreflightPercent(uint64_t done,uint64_t total){return 80+unsigned(std::min<uint64_t>(3,done*3/std::max<uint64_t>(1,total)));}
class RankTotals {
  uint32_t* values=nullptr;size_t count=0;
 public:
  void reset(uint32_t* storage,size_t entries){values=storage;count=entries;if(values)std::fill(values,values+count,UINT32_MAX);}
  void remember(size_t n,uint32_t total,bool buckets){if(values&&n<count)values[n]=total|(buckets?0x80000000u:0);}
  bool get(size_t n,uint32_t& total)const{if(!values||n>=count||(values[n]&0x80000000u))return false;total=values[n];return true;}
};
inline uint64_t rankUnits(uint64_t rows){return rows+60;}
inline unsigned rankPercent(uint64_t done,uint64_t total){return 83+unsigned(std::min<uint64_t>(9,done*10/std::max<uint64_t>(1,total)));}
}
