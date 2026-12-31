// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <MinizConfig.h>
#include <algorithm>
#include <cstddef>
#include <cstdint>
#ifdef ESP_PLATFORM
#include <esp_rom_crc.h>
#endif
namespace orbify::gzip {
inline uint32_t crc32Update(uint32_t crc,const uint8_t* bytes,size_t length){
#ifdef ESP_PLATFORM
  return esp_rom_crc32_le(crc,bytes,length);
#else
  return mz_crc32(crc,bytes,length);
#endif
}
// Caller owns the state, dictionary and input buffer. No stack-sized inflate
// state and no allocation during a transfer; works without PSRAM too.
struct State {tinfl_decompressor state;uint8_t input[2048];};
struct Scratch {tinfl_decompressor state;uint8_t window[32768],input[2048];};
inline uint32_t little32(const uint8_t* p){return uint32_t(p[0])|(uint32_t(p[1])<<8)|(uint32_t(p[2])<<16)|(uint32_t(p[3])<<24);}
// Source is an exact offset read; destination accepts sequential blocks.
// Reject incomplete members, trailing members/data, bad checksums and sizes.
template<class Read,class Write,class Cancel>
bool decode(size_t size,Scratch& scratch,const Read& read,const Write& write,const Cancel& cancel){
  if(size<18)return false;
  uint8_t header[10],footer[8];
  if(!read(0,header,sizeof(header))||!read(size-8,footer,sizeof(footer))||
      header[0]!=31||header[1]!=139||header[2]!=8||(header[3]&0xe0))return false;
  const auto end=size-8;size_t at=10;
  uint32_t headerCrc=crc32Update(0,header,sizeof(header));
  auto byte=[&](uint8_t& b){if(at>=end||cancel()||!read(at++,&b,1))return false;headerCrc=crc32Update(headerCrc,&b,1);return true;};
  if(header[3]&4){uint8_t a,b;if(!byte(a)||!byte(b))return false;size_t n=size_t(a)|(size_t(b)<<8);while(n--){if(!byte(a))return false;}}
  for(unsigned flag=8;flag<=16;flag<<=1)if(header[3]&flag){uint8_t b;do{if(!byte(b))return false;}while(b);}
  if(header[3]&2){uint8_t crc[2];if(at+2>end||!read(at,crc,2)||((headerCrc&65535)!=(unsigned(crc[0])|(unsigned(crc[1])<<8))))return false;at+=2;}
  tinfl_init(&scratch.state);
  size_t inputAt=0,inputSize=0,windowAt=0;uint64_t produced=0;
  uint32_t crc=0;
  for(;;){
    if(cancel())return false;
    if(inputAt==inputSize){inputAt=0;inputSize=std::min(sizeof(scratch.input),end-at);if(inputSize&&!read(at,scratch.input,inputSize))return false;}
    size_t used=inputSize-inputAt,output=sizeof(scratch.window)-windowAt;
    const auto flags=(at+used<end)?TINFL_FLAG_HAS_MORE_INPUT:0;
    const auto status=tinfl_decompress(&scratch.state,scratch.input+inputAt,&used,scratch.window,scratch.window+windowAt,&output,flags);
    inputAt+=used;at+=used;
    if(status<0||(!used&&!output&&status!=TINFL_STATUS_DONE))return false;
    produced+=output;if(produced>little32(footer+4))return false;
    windowAt+=output;
    if(windowAt==sizeof(scratch.window)||status==TINFL_STATUS_DONE){
      crc=crc32Update(crc,scratch.window,windowAt);
      if(windowAt&&!write(scratch.window,windowAt))return false;
      windowAt=0;
    }
    if(status==TINFL_STATUS_DONE)return at==end&&produced==little32(footer+4)&&crc==little32(footer);
  }
}
template<class Read,class Write,class Cancel>
bool decodeContiguous(size_t size,State& scratch,uint8_t* window,size_t capacity,const Read& read,const Write& write,const Cancel& cancel){
  if(size<18)return false;
  uint8_t header[10],footer[8];
  if(!read(0,header,sizeof(header))||!read(size-8,footer,sizeof(footer))||
      header[0]!=31||header[1]!=139||header[2]!=8||(header[3]&0xe0))return false;
  const auto end=size-8;size_t at=10;
  uint32_t headerCrc=crc32Update(0,header,sizeof(header));
  auto byte=[&](uint8_t& b){if(at>=end||cancel()||!read(at++,&b,1))return false;headerCrc=crc32Update(headerCrc,&b,1);return true;};
  if(header[3]&4){uint8_t a,b;if(!byte(a)||!byte(b))return false;size_t n=size_t(a)|(size_t(b)<<8);while(n--){if(!byte(a))return false;}}
  for(unsigned flag=8;flag<=16;flag<<=1)if(header[3]&flag){uint8_t b;do{if(!byte(b))return false;}while(b);}
  if(header[3]&2){uint8_t crc[2];if(at+2>end||!read(at,crc,2)||((headerCrc&65535)!=(unsigned(crc[0])|(unsigned(crc[1])<<8))))return false;at+=2;}
  tinfl_init(&scratch.state);
  size_t inputAt=0,inputSize=0,windowAt=0;uint64_t produced=0;
  uint32_t crc=0;
  for(;;){
    if(cancel())return false;
    if(inputAt==inputSize){inputAt=0;inputSize=std::min(sizeof(scratch.input),end-at);if(inputSize&&!read(at,scratch.input,inputSize))return false;}
    size_t used=inputSize-inputAt,output=capacity-windowAt;
    const auto flags=((at+used<end)?TINFL_FLAG_HAS_MORE_INPUT:0)|TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF;
    const auto status=tinfl_decompress(&scratch.state,scratch.input+inputAt,&used,window,window+windowAt,&output,flags);
    inputAt+=used;at+=used;
    if(status<0||(!used&&!output&&status!=TINFL_STATUS_DONE))return false;
    produced+=output;if(produced>little32(footer+4))return false;
    windowAt+=output;
    if(status==TINFL_STATUS_DONE){
      crc=crc32Update(crc,window,windowAt);
      if(windowAt&&!write(window,windowAt))return false;
      windowAt=0;
    }
    if(status==TINFL_STATUS_DONE)return at==end&&produced==little32(footer+4)&&crc==little32(footer);
  }
}
template<class Read,class Cancel>
bool decodeMemory(size_t size,State& scratch,uint8_t* output,size_t capacity,const Read& read,const Cancel& cancel){
  return decodeContiguous(size,scratch,output,std::max<size_t>(1,capacity),read,[](const uint8_t*,size_t){return true;},cancel);
}
} // namespace orbify::gzip
