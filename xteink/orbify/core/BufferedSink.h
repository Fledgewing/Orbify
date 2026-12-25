// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
namespace orbify::bulk {
// Caller owns the scratch space and destination through the final flush.
// Firmware supplies PSRAM; no internal allocation or per-byte SPI transaction.
template<class Destination> class BufferedSink {
  Destination& output;
  uint8_t* data;size_t capacity,used=0;bool failed;
 public:
  BufferedSink(Destination& out,uint8_t* buffer,size_t size):output(out),data(buffer),capacity(size),failed(!buffer||!size){}
  size_t write(uint8_t value){return write(&value,1);}
  size_t write(const uint8_t* input,size_t length){
    if(failed)return 0;const auto total=length;
    while(length){
      const auto count=std::min(length,capacity-used);std::memcpy(data+used,input,count);
      used+=count;input+=count;length-=count;
      if(used==capacity&&!flush())return 0;
    }
    return total;
  }
  bool flush(){
    if(failed)return false;
    if(used&&output.write(data,used)!=used){failed=true;return false;}
    used=0;return true;
  }
};
}
