// SPDX-License-Identifier: GPL-3.0-or-later
#include "KnownDirectories.h"
#include <cassert>
#include <cstdio>
template<size_t Count> unsigned replay(){
 orbify::bulk::KnownDirectories<Count> dirs;unsigned probes=0;
 for(unsigned n=0;n<10020;++n){
  assert(dirs.ensure("journal",[&](const auto&){++probes;return true;}));
  assert(dirs.ensure("journal/segments/"+std::to_string(n/64),[&](const auto&){++probes;return true;}));
 }
 return probes;
}
int main(){
 auto before=replay<0>(),after=replay<2>();
 assert(before==20040&&after<=400);
 orbify::bulk::KnownDirectories<2> dirs;unsigned probes=0;
 auto no=[&](const auto&){++probes;return false;};
 assert(!dirs.ensure("missing",no)&&!dirs.ensure("missing",no)&&probes==2);
 auto yes=[&](const auto&){++probes;return true;};
 assert(dirs.ensure("present",yes)&&dirs.ensure("present",no)&&probes==3);
 dirs.clear();assert(!dirs.ensure("present",no)&&probes==4);
 std::printf("parent directory replay: probes %u -> %u; failure/invalidation pass\n",before,after);
}
