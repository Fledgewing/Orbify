// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstdint>
namespace orbify::refresh {
// A step owns its own clock and EWMA. Idle time cannot inflate the estimate;
// no estimate is published until real work has completed in this step.
struct StepRate {
  unsigned phase = ~0u;
  uint64_t last = 0, totalBefore = 0;
  uint32_t at = 0;
  float perMs = 0;
  unsigned estimate = 0;
  void sample(unsigned step, uint64_t done, uint64_t total, uint32_t now) {
    if (step != phase || done < last || total != totalBefore) {
      phase = step;
      totalBefore = total;
      last = done;
      at = now;
      perMs = 0;
      estimate = 0;
      return;
    }
    if (done == last || now - at < 1000)
      return;
    const float rate = float(done - last) / (now - at);
    perMs = perMs ? perMs * 0.75f + rate * 0.25f : rate;
    last = done;
    at = now;
    unsigned next = total > done && perMs > 0
                        ? unsigned((total - done) / perMs / 60000.f + 1.f)
                        : 0;
    if (estimate && next > estimate)
      next = std::min(next, estimate + std::max(1u, estimate / 10));
    estimate = next;
  }
};
} // namespace orbify::refresh
