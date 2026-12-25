// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
namespace orbify {
// Caller-owned external storage; overflow streams the prefix exactly once,
// then remaining bytes to the existing SD path. Never grows internal RAM.
class SpillReply {
  uint8_t* bytes=nullptr;
  size_t capacity=0,used=0;
  bool spilled=false;
 public:
  void reset(uint8_t* data,size_t length){bytes=data;capacity=length;used=0;spilled=false;}
  bool inMemory()const{return bytes&&!spilled;}
  size_t size()const{return used;}
  template<class Write> bool append(const uint8_t* data,size_t length,const Write& write) {
    if(!length)return true;
    if(!spilled&&length<=capacity-used){std::memcpy(bytes+used,data,length);used+=length;return true;}
    if(!spilled){if(used&&!write(bytes,used))return false;spilled=true;}
    return write(data,length);
  }
};
}
