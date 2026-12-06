// SPDX-License-Identifier: GPL-3.0-or-later
#include "SmallCatalogIndex.h"
#include <cassert>
#include <cstdio>
#include <ctime>
#include <map>
#include <vector>
namespace small=orbify::small;
struct File {
  std::vector<uint8_t> bytes;size_t at=0,reads=0,writes=0;int64_t writeLeft=-1;bool failRead=false,failSync=false;
  size_t fileSize()const{return bytes.size();}
  bool seekSet(size_t offset){if(offset>bytes.size())return false;at=offset;return true;}
  int read(void* out,size_t n){++reads;if(failRead)return -1;n=std::min(n,bytes.size()-at);if(n)std::memcpy(out,bytes.data()+at,n);at+=n;return int(n);}
  size_t write(const void* p,size_t n){++writes;if(writeLeft>=0){n=std::min<size_t>(n,size_t(writeLeft));writeLeft-=n;}
    if(at+n>bytes.size())bytes.resize(at+n);if(n)std::memcpy(bytes.data()+at,p,n);at+=n;return n;}
  bool sync(){return !failSync;}
};
int main(){
  uint8_t buffer[512];File tableFile,locations;constexpr uint32_t count=10020;
  assert(small::initialize(tableFile,"BSH1",7,count,small::SLOT,small::capacity(count),buffer));
  assert(small::initialize(locations,"BSL1",7,count,small::LOCATION,count,buffer));
  small::Table<File> table(tableFile,buffer,7,count);assert(table.good());const auto began=std::clock();
  for(uint32_t n=0;n<count;++n){const uint64_t id=uint64_t(n+1)*32768+5;uint32_t ordinal=0;
    assert(table.find(id,ordinal)==small::Found::No);assert(table.find(id,ordinal,true,n)==small::Found::Yes&&ordinal==n);
    small::Location row{id,{n/100,17+n,21,123,456,n%100}};assert(small::writeLocation(locations,n,row));
  }
  for(unsigned pass=0;pass<14;++pass)for(uint32_t n=0;n<count;++n){uint32_t ordinal;
    assert(table.find(uint64_t(n+1)*32768+5,ordinal)==small::Found::Yes&&ordinal==n);
  }
  for(uint32_t n=0;n<count;++n){small::Location row;assert(small::readLocation(locations,n,row));assert(row.id==uint64_t(n+1)*32768+5&&row.reply.offset==17+n&&row.reply.row==n%100);}
  const auto cpu=double(std::clock()-began)/CLOCKS_PER_SEC;
  // A linear per-ID scan grows to billions of probes on this same replay.
  assert(table.probes<32*count&&tableFile.reads<32*count&&cpu<10);
  uint32_t ordinal;assert(table.find(6,ordinal)==small::Found::No);
  small::Table<File> wrongOwner(tableFile,buffer,8,count);assert(!wrongOwner.good());
  auto broken=locations;broken.bytes[small::HEADER+10]^=128;small::Location invalid;assert(!small::readLocation(broken,0,invalid));
  File partial;partial.writeLeft=200;assert(!small::initialize(partial,"BSH1",7,count,16,small::capacity(count),buffer));
  small::Table<File> truncated(partial,buffer,7,count);assert(!truncated.good());
  {
    File rank;uint8_t output[512];small::RankWriter<File> writer(rank,output,sizeof(output),7,count,99);
    for(uint32_t n=count;n--;)assert(writer.add(n));assert(writer.finish());
    char input[512];small::RankReader<File> reader(rank,input,sizeof(input),7,count,99);assert(reader.good()&&reader.size()==count);
    for(uint32_t n=count;n--;){uint32_t actual;assert(reader.next(actual)&&actual==n);}assert(reader.complete());
    rank.bytes[50]^=128;small::RankReader<File> bad(rank,input,sizeof(input),7,count,99);assert(bad.good());uint32_t actual;while(bad.next(actual)){}assert(!bad.complete());
    rank.bytes.pop_back();small::RankReader<File> cut(rank,input,sizeof(input),7,count,99);assert(!cut.good());
  }
  {
    std::vector<small::Edge> edges;for(unsigned n=0;n<400;++n)edges.push_back({uint64_t(n%31)*1024,n%97});
    std::map<uint64_t,std::vector<uint8_t>> actual,expected;for(auto e:edges){auto& bits=expected[e.scope];bits.resize(13);bits[e.ordinal/8]|=1u<<(e.ordinal%8);}
    uint8_t a[13],b[13];small::BitmapSlot scratch[]={{0,a,false},{0,b,false}};size_t saves=0;
    // Deliberately collide every scope into one partition and spill repeatedly.
    assert(small::partition(edges.size(),0,1024,97,scratch,2,[&](size_t n,auto& e){e=edges[n];return true;},[&](uint64_t key,const uint8_t* bits,size_t size){++saves;auto& result=actual[key];result.resize(size);for(size_t i=0;i<size;++i)result[i]|=bits[i];return true;},[]{return false;}));
    assert(actual==expected&&saves<=edges.size());
    assert(!small::partition(edges.size(),0,1024,97,scratch,2,[&](size_t,auto&){return false;},[](uint64_t,const uint8_t*,size_t){return true;},[]{return false;}));
    assert(!small::partition(edges.size(),0,1024,97,scratch,2,[&](size_t n,auto& e){e=edges[n];return true;},[](uint64_t,const uint8_t*,size_t){return true;},[]{return true;}));
  }
  {
    File empty;uint8_t output[512];small::RankWriter<File> writer(empty,output,sizeof(output),7,0,99);assert(writer.finish());
    char input[512];small::RankReader<File> reader(empty,input,sizeof(input),7,0,99);assert(reader.good()&&reader.size()==0&&reader.complete());
  }
  std::printf("PASS C3 disk index: 10020 rows, 14 rank lookups, probes=%llu reads=%zu CPU=%.3fs; CRC, owner, truncation and bounded bitmap spill\n",static_cast<unsigned long long>(table.probes),tableFile.reads,cpu);
}
