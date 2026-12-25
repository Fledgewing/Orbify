// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
namespace orbify {
// Preserve the old admission point, but leave another 384 KiB for the JSON
// document and growing catalog index beside the optional response window.
constexpr size_t BULK_REPLY_BYTES=128*1024;
constexpr size_t BULK_REPLY_MIN_FREE=512*1024+2*1024*1024;
inline size_t bulkReplyCapacity(bool bulk,size_t free){
  return bulk&&free>=BULK_REPLY_MIN_FREE?BULK_REPLY_BYTES:0;
}
// The borrowed response buffer must return to JSON before parsing. A tiny
// ordinary allocation can retain identity replies without an SD round trip.
inline bool identityCopyFits(size_t bytes,size_t free,size_t block){
  return bytes&&bytes<=1900&&free>=32768+4096+bytes&&block>=16384+4096+bytes;
}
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
