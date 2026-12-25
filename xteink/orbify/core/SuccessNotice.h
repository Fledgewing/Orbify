// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
namespace orbify::refresh {
// Volatile presentation only: old persisted successes are never reannounced.
// Errors and the status-detail screen do not pass through this gate.
struct SuccessNotice {
  bool pending=false, started=false;
  uint32_t shownAt=0;
  void completed(){pending=true;started=false;}
  bool visible(uint32_t now){
    if(!pending)return false;
    if(!started){started=true;shownAt=now;}
    if(uint32_t(now-shownAt)>=15000){pending=false;return false;}
    return true;
  }
  void leave(){if(started)pending=false;}
};
}
