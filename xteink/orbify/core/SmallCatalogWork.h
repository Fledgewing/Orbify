// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstdint>
namespace orbify::small {
// Count mapped rows plus fixed per-query publication work, never queue bytes.
// A conservative 100 ms query publication budget is sixty 1.7 ms row
// mappings from the stalled phase. The optional cache reduces actual IO.
// The source pages and their totals are durable before local derivation starts.
inline uint64_t rankUnits(uint64_t rows){return rows+60;}
inline unsigned rankPercent(uint64_t done,uint64_t total){return 80+unsigned(std::min<uint64_t>(9,done*10/std::max<uint64_t>(1,total)));}
}
