// SPDX-License-Identifier: GPL-3.0-or-later
#include "RefreshProfile.h"
#include <cassert>
#include <cstdio>
int main(){
  profileWall=100;profileCpu=20;RefreshProfile::reset();
  profileWall=300;profileCpu=50;RefreshProfile::select(1);
  assert(RefreshProfile::counts[0].elapsed==200&&RefreshProfile::counts[0].cpu==30);
  {
    RefreshProfile::IO outer;profileWall+=7;
    {RefreshProfile::IO inner;profileWall+=11;}
    profileWall+=13;
  }
  assert(RefreshProfile::counts[1].storage==31);
  profileWall=500;profileCpu=90;RefreshProfile::report();
  assert(RefreshProfile::counts[1].elapsed==200&&RefreshProfile::counts[1].cpu==40);
  profileCpu=0xfffffff0u;RefreshProfile::reset();profileCpu=16;profileWall+=100;RefreshProfile::select(2);
  assert(RefreshProfile::counts[0].cpu==32&&RefreshProfile::counts[0].elapsed==100);
  assert(!RefreshProfile::counts[1].elapsed&&!RefreshProfile::counts[1].storage);
  puts("PASS refresh telemetry: task CPU versus elapsed, nested SD timing, reset and runtime-counter rollover");
}
