// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
namespace orbify::cache {
// Derived page hints, not book identity. False positives are verified against
// the actual cached JSON; union during compaction prevents false negatives.
struct ReferencePage {
  uint32_t hash=0,bits[32]{},checksum=0;
  static uint64_t mix(uint64_t n){n^=n>>30;n*=0xbf58476d1ce4e5b9ULL;n^=n>>27;n*=0x94d049bb133111ebULL;return n^(n>>31);}
  void add(int64_t id){const auto n=mix(uint64_t(id));for(unsigned i=0;i<4;++i){const unsigned bit=(n>>(i*16))&1023;bits[bit/32]|=uint32_t(1)<<(bit%32);}}
  bool maybe(int64_t id)const{const auto n=mix(uint64_t(id));for(unsigned i=0;i<4;++i){const unsigned bit=(n>>(i*16))&1023;if(!(bits[bit/32]&(uint32_t(1)<<(bit%32))))return false;}return true;}
  bool empty()const{for(auto n:bits)if(n)return false;return true;}
  uint32_t crc()const{uint32_t h=2166136261u;const auto* p=reinterpret_cast<const uint8_t*>(this);for(size_t i=0;i<offsetof(ReferencePage,checksum);++i)h=(h^p[i])*16777619u;return h;}
  void seal(){checksum=crc();}
  bool valid()const{return checksum==crc();}
};
static_assert(sizeof(ReferencePage)==136);
// Caller supplies bounded scratch and exact sequential IO. Fixed records make
// torn tail detection independent of JSON parsing or the number of books.
template<class Read,class Visit>
bool visitReferencePages(size_t records,const Read& read,int64_t id,const Visit& visit){
  ReferencePage page;
  for(size_t n=0;n<records;++n){if(!read(page)||!page.valid())return false;if(page.maybe(id)&&!visit(page.hash))return false;}
  return true;
}
template<class Scratch,class Read,class Write,class Cancel,class Progress>
bool compactReferencePages(size_t records,Scratch&& scratch,size_t capacity,const Read& read,const Write& write,const Cancel& cancel,const Progress& progress,unsigned partitions=64){
  if(!partitions||partitions>1024||(partitions&(partitions-1))||!capacity)return false;
  // Bounded hash partitions keep scratch admitted on C3. Overflow
  // fails safely; an un-compacted log remains complete and readable.
  for(unsigned bucket=0;bucket<partitions;++bucket){size_t used=0;
    for(size_t n=0;n<records;++n){
      if(cancel())return false;ReferencePage page;if(!read(n,page)||!page.valid())return false;
      if((page.hash&(partitions-1))!=bucket)continue;
      size_t at=0;while(at<used&&scratch[at].hash!=page.hash)++at;
      if(at==used){if(used==capacity)return false;scratch[used++]=page;}
      else for(unsigned i=0;i<32;++i)scratch[at].bits[i]|=page.bits[i];
    }
    for(size_t n=0;n<used;++n){scratch[n].seal();if(!write(scratch[n]))return false;}
    if(!progress(bucket+1,partitions))return false;
  }return true;
}
}
