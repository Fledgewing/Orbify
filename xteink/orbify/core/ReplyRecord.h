// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <limits>
namespace orbify::cache::record {
constexpr uint32_t BLOCK=512,DATA_BEGIN=2*BLOCK,MAX_BODY=64*1024*1024;
constexpr size_t META_BEGIN=48,META_CAPACITY=BLOCK-META_BEGIN-4;
inline uint32_t get32(const uint8_t* p){return uint32_t(p[0])|(uint32_t(p[1])<<8)|(uint32_t(p[2])<<16)|(uint32_t(p[3])<<24);}
inline void put32(uint8_t* p,uint32_t v){for(unsigned i=0;i<4;++i)p[i]=uint8_t(v>>(8*i));}
inline uint32_t crc(const uint8_t* p,size_t n){uint32_t value=~0u;while(n--){value^=*p++;for(unsigned bit=0;bit<8;++bit)value=(value>>1)^(0xedb88320u&uint32_t(-int32_t(value&1)));}return ~value;}
struct Region {uint32_t offset=0,capacity=0;};
struct Header {
  std::array<uint8_t,BLOCK> bytes{};
  unsigned index=0;bool valid=false,ioError=false;
  uint32_t sequence()const{return get32(bytes.data()+4);}
  uint32_t active()const{return get32(bytes.data()+16);}
  uint32_t length()const{return get32(bytes.data()+20);}
  Region region(unsigned n)const{return {get32(bytes.data()+24+8*n),get32(bytes.data()+28+8*n)};}
  uint32_t offset()const{return region(active()).offset;}
  uint32_t bodyHash()const{return get32(bytes.data()+44);}
  uint32_t metadataSize()const{return get32(bytes.data()+40);}
  const uint8_t* metadata()const{return bytes.data()+META_BEGIN;}
};
inline bool newer(uint32_t a,uint32_t b){return a!=b&&uint32_t(a-b)<0x80000000u;}
inline bool validate(const Header& h,uint64_t physical,uint32_t owner,uint32_t key){
  const auto* p=h.bytes.data();
  if(std::memcmp(p,"BSR1",4)||get32(p+8)!=owner||get32(p+12)!=key||
      h.active()>1||!h.length()||h.length()>MAX_BODY||!h.metadataSize()||h.metadataSize()>META_CAPACITY||
      get32(p+BLOCK-4)!=crc(p,BLOCK-4))return false;
  const auto a=h.region(0),b=h.region(1);
  for(const auto r:{a,b}){
    if(!r.capacity){if(r.offset)return false;continue;}
    if(r.offset<DATA_BEGIN||r.offset%BLOCK||r.capacity%BLOCK||r.capacity>MAX_BODY||uint64_t(r.offset)+r.capacity>physical)return false;
  }
  if(a.capacity&&b.capacity&&uint64_t(a.offset)<uint64_t(b.offset)+b.capacity&&uint64_t(b.offset)<uint64_t(a.offset)+a.capacity)return false;
  return h.region(h.active()).capacity>=h.length();
}
template<class File> bool verify(File& file,const Header& h,uint8_t* buffer,size_t capacity,bool& ioError){
  if(!buffer||!capacity||!file.seekSet(h.offset())){ioError=true;return false;}uint32_t left=h.length(),hash=2166136261u;
  while(left){const auto size=std::min<size_t>(left,capacity);if(file.read(buffer,size)!=int(size)){ioError=true;return false;}
    for(size_t n=0;n<size;++n)hash=(hash^buffer[n])*16777619u;left-=uint32_t(size);}
  return hash==h.bodyHash();
}
template<class File> bool load(File& file,uint32_t owner,uint32_t key,Header& out,bool checkPayload=true,uint8_t* buffer=nullptr,size_t capacity=0){
  out={};const uint64_t physical=file.fileSize();if(physical>UINT32_MAX)return false;
  Header candidates[2];bool ioError=false;
  for(unsigned index=0;index<2;++index){
    auto& candidate=candidates[index];candidate.index=index;
    if(physical<uint64_t(index+1)*BLOCK)continue;
    if(!file.seekSet(index*BLOCK)||file.read(candidate.bytes.data(),BLOCK)!=int(BLOCK)){ioError=true;continue;}
    candidate.valid=validate(candidate,physical,owner,key);
  }
  auto& a=candidates[0];auto& b=candidates[1];
  if(a.valid&&b.valid&&a.sequence()==b.sequence()&&a.bytes!=b.bytes)return false;
  unsigned first=b.valid&&(!a.valid||newer(b.sequence(),a.sequence()))?1:0;
  uint8_t fallback[512];if(!buffer){buffer=fallback;capacity=sizeof(fallback);}
  for(unsigned n=0;n<2;++n){const auto& candidate=candidates[n?1-first:first];
    if(candidate.valid&&(!checkPayload||verify(file,candidate,buffer,capacity,ioError))){out=candidate;out.ioError=ioError;return true;}
  }
  out.ioError=ioError;return false;
}
struct Plan {Region regions[2];uint32_t active=0,length=0;uint64_t physical=0;};
inline bool plan(const Header& old,uint64_t physical,uint32_t length,Plan& next){
  if(!length||length>MAX_BODY||physical>UINT32_MAX)return false;
  next={};next.length=length;next.active=old.valid?1-old.active():0;
  if(old.valid)for(unsigned n=0;n<2;++n)next.regions[n]=old.region(n);
  auto& region=next.regions[next.active];
  if(region.capacity<length){
    const uint64_t capacity=std::min<uint64_t>(MAX_BODY,(std::max<uint64_t>(length,uint64_t(region.capacity)+region.capacity/2)+BLOCK-1)/BLOCK*BLOCK);
    uint64_t end=DATA_BEGIN;
    for(const auto r:next.regions)end=std::max(end,uint64_t(r.offset)+r.capacity);
    const uint64_t offset=(end+BLOCK-1)/BLOCK*BLOCK;
    if(offset+capacity>UINT32_MAX)return false;
    region={uint32_t(offset),uint32_t(capacity)};
  }
  next.physical=std::max<uint64_t>(physical,uint64_t(region.offset)+region.capacity);return true;
}
template<class File> struct Sink {
  File& file;uint32_t remaining,hash=2166136261u;bool good=true;
  size_t write(const uint8_t* bytes,size_t size){
    if(!good||size>remaining){good=false;return 0;}
    if(file.write(bytes,size)!=size){good=false;return 0;}
    for(size_t n=0;n<size;++n)hash=(hash^bytes[n])*16777619u;
    remaining-=uint32_t(size);return size;
  }
  size_t write(uint8_t byte){return write(&byte,1);}
};
// Metadata is opaque to this codec. The adapter keeps using its existing
// CRC-protected IndexEntry encoding; no page- or library-sized index lives here.
template<class MakeMetadata>
bool encode(Header& next,const Header& old,const Plan& body,uint32_t owner,uint32_t key,uint32_t hash,const MakeMetadata& make){
  next={};next.valid=true;next.index=old.valid?1-old.index:0;
  auto* p=next.bytes.data();std::memcpy(p,"BSR1",4);
  put32(p+4,old.valid?old.sequence()+1:1);put32(p+8,owner);put32(p+12,key);put32(p+16,body.active);put32(p+20,body.length);
  for(unsigned n=0;n<2;++n){put32(p+24+8*n,body.regions[n].offset);put32(p+28+8*n,body.regions[n].capacity);}
  put32(p+44,hash);
  size_t size=0;if(!make(hash,p+META_BEGIN,META_CAPACITY,size)||!size||size>META_CAPACITY)return false;
  put32(p+40,uint32_t(size));put32(p+BLOCK-4,crc(p,BLOCK-4));return true;
}
template<class File,class Copy,class MakeMetadata,class Admit,class BeforePublish>
bool write(File& file,Header& old,uint32_t owner,uint32_t key,uint32_t length,const Copy& copy,const MakeMetadata& make,const Admit& admit,const BeforePublish& beforePublish){
  Plan nextBody;const uint64_t before=file.fileSize();
  if(old.ioError||!plan(old,before,length,nextBody)||!admit(before,nextBody.physical))return false;
  if(!old.valid){
    std::array<uint8_t,BLOCK> zero{};
    if(!file.seekSet(0)||file.write(zero.data(),BLOCK)!=BLOCK||file.write(zero.data(),BLOCK)!=BLOCK)return false;
  }
  if(!file.seekSet(nextBody.regions[nextBody.active].offset))return false;
  Sink<File> sink{file,length};
  if(!copy(sink)||!sink.good||sink.remaining)return false;
  if(file.fileSize()<nextBody.physical){
    // SdFat refuses a seek beyond EOF. Extend sequentially, and never expose
    // unwritten bytes from a recycled cluster as a future payload region.
    if(!file.seekSet(file.fileSize()))return false;std::array<uint8_t,BLOCK> zero{};
    while(file.fileSize()<nextBody.physical){const auto n=size_t(std::min<uint64_t>(BLOCK,nextBody.physical-file.fileSize()));
      if(file.write(zero.data(),n)!=n)return false;}
  }
  // One commit sync is sufficient: the active body and its newest header
  // are untouched. A header persisted ahead of its new body is rejected by
  // payload verification and falls back to that active pair. This also keeps
  // a legacy file usable until the adapter sees a successful commit sync.
  Header next;
  if(!encode(next,old,nextBody,owner,key,sink.hash,make)||!beforePublish())return false;
  if(!file.seekSet(next.index*BLOCK)||file.write(next.bytes.data(),BLOCK)!=BLOCK||!file.sync())return false;
  old=next;return true;
}
template<class File,class MakeMetadata>
bool metadata(File& file,Header& old,uint32_t owner,uint32_t key,const MakeMetadata& make){
  if(!old.valid||old.ioError||get32(old.bytes.data()+8)!=owner||get32(old.bytes.data()+12)!=key)return false;
  Plan body;body.active=old.active();body.length=old.length();for(unsigned n=0;n<2;++n)body.regions[n]=old.region(n);
  Header next;if(!encode(next,old,body,owner,key,old.bodyHash(),make))return false;
  if(!file.seekSet(next.index*BLOCK)||file.write(next.bytes.data(),BLOCK)!=BLOCK||!file.sync())return false;
  old=next;return true;
}
// Every consumer gets the logical reply only, never headers or unused capacity.
template<class File> struct Slice {
  File& file;uint32_t base,length,at=0;
  bool seekSet(size_t offset){if(offset>length||!file.seekSet(uint64_t(base)+offset))return false;at=uint32_t(offset);return true;}
  size_t position()const{return at;}
  size_t fileSize()const{return length;}
  int read(void* out,size_t size){size=std::min<size_t>(size,length-at);if(!size)return 0;
    if(file.position()!=uint64_t(base)+at&&!file.seekSet(uint64_t(base)+at))return -1;
    const int got=file.read(out,size);if(got>0)at+=uint32_t(got);return got;}
  int read(){uint8_t byte;return read(&byte,1)==1?byte:-1;}
};
}
