// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "ReplyRecord.h"
#include "BufferedReader.h"
#include "BufferedSink.h"
#include <string>
namespace orbify::small {
inline uint64_t get64(const uint8_t* p){return uint64_t(cache::record::get32(p))|(uint64_t(cache::record::get32(p+4))<<32);}
inline void put64(uint8_t* p,uint64_t value){cache::record::put32(p,uint32_t(value));cache::record::put32(p+4,uint32_t(value>>32));}
inline uint64_t key(const char* kind,const std::string& value){
  uint64_t hash=14695981039346656037ULL;
  for(const char* p=kind;*p;++p)hash=(hash^uint8_t(*p))*1099511628211ULL;
  hash=(hash^uint8_t(':'))*1099511628211ULL;
  for(uint8_t byte:value)hash=(hash^byte)*1099511628211ULL;return hash;
}
inline uint64_t mixed(uint64_t id){id^=id>>30;id*=0xbf58476d1ce4e5b9ULL;id^=id>>27;id*=0x94d049bb133111ebULL;return id^(id>>31);}
inline uint32_t capacity(uint32_t rows){uint32_t result=8;while(result<uint64_t(rows)*2&&result<(1u<<24))result*=2;return result>=uint64_t(rows)*2?result:0;}
inline uint32_t fnv(const uint8_t* p,size_t n,uint32_t hash=2166136261u){while(n--)hash=(hash^*p++)*16777619u;return hash;}
constexpr uint32_t HEADER=512,SLOT=16,LOCATION=36;
struct RowRef {uint32_t source=0,offset=0,length=0,bodyHash=0,rowHash=0,row=0;};
struct Location {uint64_t id=0;RowRef reply;};
inline void encodeLocation(const Location& row,uint8_t* out){
  put64(out,row.id);const uint32_t fields[]={row.reply.source,row.reply.offset,row.reply.length,row.reply.bodyHash,row.reply.rowHash,row.reply.row};
  for(unsigned n=0;n<6;++n)cache::record::put32(out+8+4*n,fields[n]);cache::record::put32(out+32,cache::record::crc(out,32));
}
inline bool decodeLocation(const uint8_t* in,Location& row){
  if(cache::record::get32(in+32)!=cache::record::crc(in,32))return false;
  row.id=get64(in);uint32_t* fields[]={&row.reply.source,&row.reply.offset,&row.reply.length,&row.reply.bodyHash,&row.reply.rowHash,&row.reply.row};
  for(unsigned n=0;n<6;++n)*fields[n]=cache::record::get32(in+8+4*n);
  return row.id&&row.reply.length&&row.reply.length<=cache::record::MAX_BODY&&row.reply.row<100;
}
inline void header(uint8_t* out,const char* magic,uint32_t owner,uint32_t rows,uint32_t slots=0){
  std::memset(out,0,HEADER);std::memcpy(out,magic,4);cache::record::put32(out+4,owner);cache::record::put32(out+8,rows);cache::record::put32(out+12,slots);
  cache::record::put32(out+508,cache::record::crc(out,508));
}
inline bool headerValid(const uint8_t* in,const char* magic,uint32_t owner,uint32_t rows){
  return !std::memcmp(in,magic,4)&&cache::record::get32(in+4)==owner&&cache::record::get32(in+8)==rows&&cache::record::get32(in+508)==cache::record::crc(in,508);
}
template<class File> bool initialize(File& file,const char* magic,uint32_t owner,uint32_t rows,uint32_t width,uint32_t entries,uint8_t* buffer){
  if(!width||uint64_t(entries)*width+HEADER>UINT32_MAX||!file.seekSet(0))return false;
  header(buffer,magic,owner,rows,entries);if(file.write(buffer,HEADER)!=HEADER)return false;
  std::memset(buffer,0,HEADER);uint64_t left=uint64_t(entries)*width;
  while(left){const auto n=size_t(std::min<uint64_t>(left,HEADER));if(file.write(buffer,n)!=n)return false;left-=n;}return file.sync();
}
template<class File> bool writeLocation(File& file,uint32_t ordinal,const Location& row){
  uint8_t bytes[LOCATION];encodeLocation(row,bytes);return file.seekSet(HEADER+uint64_t(ordinal)*LOCATION)&&file.write(bytes,LOCATION)==LOCATION;
}
template<class File> bool readLocation(File& file,uint32_t ordinal,Location& row){
  uint8_t bytes[LOCATION];return file.seekSet(HEADER+uint64_t(ordinal)*LOCATION)&&file.read(bytes,LOCATION)==int(LOCATION)&&decodeLocation(bytes,row);
}
enum class Found { No, Yes, Failed };
// One caller-owned sector cache, independent of library size. A resume rebuilds
// this derived table from the CRC-checked committed locator prefix.
template<class File> class Table {
  File& file;uint8_t* buffer;uint32_t rows,slots,cached=UINT32_MAX;bool valid=false;
  uint16_t* dense=nullptr;uint64_t firstDense=0;size_t denseCells=0;
  bool block(uint32_t index){
    const uint32_t page=index/(HEADER/SLOT);if(cached==page)return true;
    const size_t length=std::min<size_t>(HEADER,size_t(slots-page*(HEADER/SLOT))*SLOT);
    if(!file.seekSet(HEADER+uint64_t(page)*HEADER)||file.read(buffer,length)!=int(length)){valid=false;return false;}cached=page;return true;
  }
 public:
  uint64_t probes=0;
  Table(File& source,uint8_t* sector,uint32_t owner,uint32_t count):file(source),buffer(sector),rows(count),slots(capacity(count)){
    valid=slots&&file.fileSize()==HEADER+uint64_t(slots)*SLOT&&file.seekSet(0)&&file.read(buffer,HEADER)==int(HEADER)&&headerValid(buffer,"BSH1",owner,rows)&&cache::record::get32(buffer+12)==slots;
  }
  bool good()const{return valid;}
  // Optional bounded RAM projection for dense numeric IDs. Sparse/64-bit IDs
  // retain the checked disk hash path. The source is immutable during ranks.
  size_t denseBytes(size_t limit,uint64_t& first){
    if(!valid||!rows||rows>=UINT16_MAX)return 0;
    uint64_t low=UINT64_MAX,high=0;uint32_t count=0;
    for(uint32_t n=0;n<slots;++n){if(!block(n))return 0;const auto* slot=buffer+(n%(HEADER/SLOT))*SLOT;const auto id=get64(slot);
      if(!id){if(cache::record::get32(slot+8)||cache::record::get32(slot+12)){valid=false;return 0;}continue;}
      if(cache::record::get32(slot+12)!=cache::record::crc(slot,12)||cache::record::get32(slot+8)>=rows){valid=false;return 0;}
      low=std::min(low,id);high=std::max(high,id);++count;
      if(high-low>=limit/sizeof(uint16_t))return 0;
    }
    if(count!=rows){valid=false;return 0;}first=low;return size_t(high-low+1)*sizeof(uint16_t);
  }
  bool loadDense(uint16_t* output,size_t bytes,uint64_t first){
    if(!valid||!output||!bytes||bytes%sizeof(uint16_t)||rows>=UINT16_MAX)return false;
    const auto cells=bytes/sizeof(uint16_t);std::memset(output,0,bytes);uint32_t count=0;
    for(uint32_t n=0;n<slots;++n){if(!block(n))return false;const auto* slot=buffer+(n%(HEADER/SLOT))*SLOT;const auto id=get64(slot);
      if(!id){if(cache::record::get32(slot+8)||cache::record::get32(slot+12)){valid=false;return false;}continue;}const auto ordinal=cache::record::get32(slot+8);
      if(cache::record::get32(slot+12)!=cache::record::crc(slot,12)||ordinal>=rows||id<first||id-first>=cells||output[id-first]){valid=false;return false;}
      output[id-first]=uint16_t(ordinal+1);++count;
    }
    if(count!=rows){valid=false;return false;}dense=output;firstDense=first;denseCells=cells;return true;
  }
  Found find(uint64_t id,uint32_t& ordinal,bool insert=false,uint32_t wanted=0){
    if(!valid||!id||(insert&&wanted>=rows))return Found::Failed;
    if(dense&&!insert){
      if(id<firstDense||id-firstDense>=denseCells||!dense[id-firstDense])return Found::No;
      ordinal=dense[id-firstDense]-1;return Found::Yes;
    }
    if(insert)dense=nullptr; // A writer invalidates the immutable projection.
    uint32_t at=uint32_t(mixed(id))&(slots-1);
    for(uint32_t n=0;n<slots;++n,at=(at+1)&(slots-1)){
      ++probes;if(!block(at))return Found::Failed;auto* slot=buffer+(at%(HEADER/SLOT))*SLOT;const auto existing=get64(slot);
      if(existing&&cache::record::get32(slot+12)!=cache::record::crc(slot,12)){valid=false;return Found::Failed;}
      if(existing==id){ordinal=cache::record::get32(slot+8);if(ordinal>=rows||(insert&&ordinal!=wanted)){valid=false;return Found::Failed;}return Found::Yes;}
      if(existing)continue;
      if(cache::record::get32(slot+8)||cache::record::get32(slot+12)){valid=false;return Found::Failed;}
      if(!insert)return Found::No;
      put64(slot,id);cache::record::put32(slot+8,wanted);cache::record::put32(slot+12,cache::record::crc(slot,12));
      if(!file.seekSet(HEADER+uint64_t(at)*SLOT)||file.write(slot,SLOT)!=SLOT){valid=false;return Found::Failed;}ordinal=wanted;return Found::Yes;
    }
    valid=false;return Found::Failed;
  }
};
struct Edge {uint64_t scope=0;uint32_t ordinal=0;};
constexpr size_t EDGE_BYTES=16;
inline void encodeEdge(const Edge& edge,uint8_t* out){put64(out,edge.scope);cache::record::put32(out+8,edge.ordinal);cache::record::put32(out+12,cache::record::crc(out,12));}
inline bool decodeEdge(const uint8_t* in,Edge& edge){if(cache::record::get32(in+12)!=cache::record::crc(in,12))return false;edge={get64(in),cache::record::get32(in+8)};return true;}
struct BitmapSlot {uint64_t scope=0;uint8_t* bits=nullptr;bool used=false;};
template<class Read,class Save,class Cancelled>
bool partition(size_t records,unsigned part,unsigned parts,uint32_t rows,BitmapSlot* slots,size_t capacity,const Read& read,const Save& save,const Cancelled& cancelled){
  if(!capacity||!parts||part>=parts||(parts&(parts-1)))return false;const auto bytes=(uint64_t(rows)+7)/8;
  auto clear=[&]{for(size_t i=0;i<capacity;++i){slots[i].used=false;if(bytes)std::memset(slots[i].bits,0,bytes);}};
  auto flush=[&]{for(size_t i=0;i<capacity;++i)if(slots[i].used&&!save(slots[i].scope,slots[i].bits,bytes))return false;clear();return true;};
  clear();for(size_t n=0;n<records;++n){if(cancelled())return false;Edge edge;if(!read(n,edge)||edge.ordinal>=rows)return false;
    if((uint32_t(edge.scope)&(parts-1))!=part)continue;size_t at=0;
    while(at<capacity&&slots[at].used&&slots[at].scope!=edge.scope)++at;
    if(at==capacity){if(!flush())return false;at=0;}
    slots[at].used=true;slots[at].scope=edge.scope;slots[at].bits[edge.ordinal/8]|=uint8_t(1u<<(edge.ordinal%8));
  }return flush();
}
// Header/body/footer are written sequentially. Publication belongs to the
// complete generation; a truncated or reordered staging rank is never active.
template<class File> class RankWriter {
  File& file;bulk::BufferedSink<File> sink;uint32_t rows,count=0,hash=2166136261u;bool valid=true;
 public:
  RankWriter(File& output,uint8_t* buffer,size_t size,uint32_t owner,uint32_t total,uint64_t key):file(output),sink(output,buffer,size),rows(total){
    uint8_t bytes[32]{};std::memcpy(bytes,"BSQ1",4);cache::record::put32(bytes+4,owner);cache::record::put32(bytes+8,rows);put64(bytes+12,key);
    cache::record::put32(bytes+20,4);cache::record::put32(bytes+28,cache::record::crc(bytes,28));valid=sink.write(bytes,32)==32;
  }
  bool add(uint32_t ordinal){if(!valid||ordinal>=rows||count>=rows)return valid=false;uint8_t bytes[4];cache::record::put32(bytes,ordinal);hash=fnv(bytes,4,hash);++count;return valid=sink.write(bytes,4)==4;}
  bool finish(){uint8_t bytes[32]{};std::memcpy(bytes,"BSQF",4);cache::record::put32(bytes+4,count);cache::record::put32(bytes+8,hash);cache::record::put32(bytes+28,cache::record::crc(bytes,28));return valid&&sink.write(bytes,32)==32&&sink.flush()&&file.sync();}
};
template<class File> class RankReader {
  File& file;BufferedReader<File> input;uint32_t count=0,left=0,rows,expected=0,hash=2166136261u;bool valid=false;
 public:
  RankReader(File& source,char* buffer,size_t size,uint32_t owner,uint32_t total,uint64_t key):file(source),input(source,buffer,size),rows(total){
    uint8_t head[32],tail[32];const auto length=file.fileSize();
    if(length<64||(length-64)%4||!file.seekSet(0)||file.read(head,32)!=32||!file.seekSet(length-32)||file.read(tail,32)!=32)return;
    if(std::memcmp(head,"BSQ1",4)||cache::record::get32(head+4)!=owner||cache::record::get32(head+8)!=rows||get64(head+12)!=key||cache::record::get32(head+20)!=4||cache::record::get32(head+28)!=cache::record::crc(head,28)||std::memcmp(tail,"BSQF",4)||cache::record::get32(tail+28)!=cache::record::crc(tail,28))return;
    count=left=cache::record::get32(tail+4);expected=cache::record::get32(tail+8);valid=count<=rows&&length==64+uint64_t(count)*4&&file.seekSet(32);
  }
  bool good()const{return valid;}uint32_t size()const{return count;}
  bool next(uint32_t& ordinal){if(!valid||!left)return false;uint8_t bytes[4];if(input.readBytes(reinterpret_cast<char*>(bytes),4)!=4){valid=false;return false;}
    ordinal=cache::record::get32(bytes);hash=fnv(bytes,4,hash);--left;if(ordinal>=rows)valid=false;return valid;
  }
  bool complete()const{return valid&&!left&&hash==expected;}
};
}
