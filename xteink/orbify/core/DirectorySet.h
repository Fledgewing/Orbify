// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <cstring>
namespace orbify::cache {
// The cache owns its 256 hash directories until clear/account change/reboot.
// Failed creation is never remembered, and clearing the cache clears the set.
struct DirectorySet {
  uint8_t known[32]{};
  void reset(){std::memset(known,0,sizeof(known));}
  template<class Create> bool ensure(uint8_t bucket,const Create& create){
    const auto mask=uint8_t(1u<<(bucket&7));auto& bits=known[bucket>>3];
    if(bits&mask)return true;if(!create())return false;bits|=mask;return true;
  }
};
}
