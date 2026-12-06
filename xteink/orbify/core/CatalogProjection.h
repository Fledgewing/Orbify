// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "JsonArrayStream.h"
namespace orbify {
// Strip unused per-book fields without constructing a page DOM or changing
// retained JSON tokens. Writes always trail the parser's consumed position.
inline bool projectListInPlace(uint8_t* bytes,size_t& length){
  struct Input {const uint8_t* bytes;size_t size,at=0;int read(){return at<size?bytes[at++]:-1;}} input{bytes,length};
  JsonArrayStream<Input> stream(input);if(!stream.items())return false;
  size_t out=stream.position();
  const bool ok=stream.each([&](auto& row,size_t index){
    if(index)bytes[out++]=',';bytes[out++]='{';bool first=true;
    const bool valid=row.fields([&](const char* key,size_t begin,size_t end){
      if(std::strcmp(key,"id")&&std::strcmp(key,"title")&&std::strcmp(key,"authors")&&
          std::strcmp(key,"seriesName")&&std::strcmp(key,"addedAt"))return true;
      if(!first)bytes[out++]=',';first=false;
      if(out>begin)return false;
      std::memmove(bytes+out,bytes+begin,end-begin);out+=end-begin;return true;
    });
    if(!valid)return false;bytes[out++]='}';return out<=row.position();
  });
  if(!ok)return false;bytes[out++]=']';
  const size_t suffix=stream.position();if(out>suffix||suffix>length)return false;
  std::memmove(bytes+out,bytes+suffix,length-suffix);length=out+length-suffix;return true;
}
}
