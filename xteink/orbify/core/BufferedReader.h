// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstddef>
#include <cstring>
namespace orbify {
// HalFile serializes each call through the SD mutex. ArduinoJson consumes a
// stream one byte at a time: amortize those locks and filesystem calls across
// a caller-owned buffer (the Full refresh's existing PSRAM transfer reserve).
template<class File> class BufferedReader {
  File& file;
  char* buffer;
  size_t capacity, position=0, available=0;
 public:
  BufferedReader(File& source,char* bytes,size_t length,bool inMemory=false):file(source),buffer(bytes),capacity(inMemory?0:length),available(inMemory?length:0) {}
  int read() {
    if(position==available) {
      if(!capacity)return -1;
      const int n=file.read(buffer,capacity);
      position=0;available=n>0?size_t(n):0;
      if(!available)return -1;
    }
    return static_cast<unsigned char>(buffer[position++]);
  }
  size_t readBytes(char* out,size_t length) {
    size_t done=0;
    while(done<length) {
      const int byte=read();if(byte<0)break;
      out[done++]=static_cast<char>(byte);
      const auto n=std::min(length-done,available-position);
      std::memcpy(out+done,buffer+position,n);position+=n;done+=n;
    }
    return done;
  }
};
}
