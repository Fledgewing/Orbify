// SPDX-License-Identifier: GPL-3.0-or-later
#include "SmallCatalogIndex.h"
#include "SmallCatalogWork.h"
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
  for(uint32_t rows=1;rows<=8;++rows){
    File tiny;uint8_t buffer[512];assert(small::initialize(tiny,"BSH1",7,rows,small::SLOT,small::capacity(rows),buffer));
    small::Table<File> index(tiny,buffer,7,rows);assert(index.good());
    for(uint32_t n=0;n<rows;++n){uint32_t ordinal;assert(index.find(n+1,ordinal,true,n)==small::Found::Yes);}
    uint64_t first;const auto bytes=index.denseBytes(32768,first);std::vector<uint16_t> cache(bytes/2);assert(bytes==rows*2&&index.loadDense(cache.data(),bytes,first));
    for(uint32_t n=0;n<rows;++n){uint32_t ordinal;assert(index.find(n+1,ordinal)==small::Found::Yes&&ordinal==n);}
  }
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
  {
    // Replay the same fourteen permutations with and without the optional
    // dense projection. Sparse/high/gappy identifiers retain exact disk lookup.
    File file;uint8_t block[512];assert(small::initialize(file,"BSH1",9,count,small::SLOT,small::capacity(count),block));
    small::Table<File> dense(file,block,9,count);constexpr uint64_t base=1000000000017ULL;
    auto id=[](uint32_t n){return base+n+uint64_t(n)*420/(count-1);};
    for(uint32_t n=0;n<count;++n){uint32_t result;assert(dense.find(id(n),result,true,count-1-n)==small::Found::Yes);}
    file.reads=0;
    for(unsigned pass=0;pass<14;++pass)for(uint32_t n=0;n<count;++n){uint32_t result;assert(dense.find(id(n),result)==small::Found::Yes&&result==count-1-n);}
    const auto before=file.reads;assert(before>10*count);
    uint64_t first=0;assert(dense.denseBytes(16,first)==0&&dense.good()); // denied/too-small budget is optional
    file.reads=0;const auto bytes=dense.denseBytes(32*1024,first);assert(bytes>0&&bytes<=32*1024);
    std::vector<uint16_t> memory(bytes/2);assert(dense.loadDense(memory.data(),bytes,first));
    for(unsigned pass=0;pass<14;++pass)for(uint32_t n=0;n<count;++n){uint32_t result;assert(dense.find(id((n*97)%count),result)==small::Found::Yes&&result==count-1-(n*97)%count);}
    uint64_t hole=0;for(uint32_t n=0;n+1<count;++n)if(id(n+1)>id(n)+1){hole=id(n)+1;break;}
    uint32_t result;assert(hole&&dense.find(base-1,result)==small::Found::No&&dense.find(hole,result)==small::Found::No);
    assert(file.reads<=2*small::capacity(count)/(small::HEADER/small::SLOT)+2);
    std::printf("dense rank replay: beforeReads=%zu afterReads=%zu cacheBytes=%zu\n",before,file.reads,bytes);
    auto corrupt=file;corrupt.bytes[small::HEADER+11]^=128;small::Table<File> bad(corrupt,block,9,count);uint64_t ignored=0;bad.denseBytes(32*1024,ignored);assert(!bad.good());
    assert(table.denseBytes(32*1024,ignored)==0&&table.good()); // adversarial sparse IDs, exact fallback retained
  }
  {
    // The measured 10k stall completed only four global ranks in 68 guest
    // seconds. Queue strings give those large ranks almost no percentage.
    struct Query {uint32_t rows;bool series;};std::vector<Query> queries;
    for(unsigned n=0;n<14;++n)queries.push_back({count,false});
    queries.push_back({count,false});queries.push_back({0,false});queries.push_back({0,false});
    for(unsigned n=0;n<1482;++n)for(unsigned dir=0;dir<2;++dir)queries.push_back({n<731?6u:5u,true});
    uint64_t total=0,bytes=0;for(auto q:queries){total+=small::rankUnits(q.rows);bytes+=q.series?90:60;}
    double now=0,lastOld=30,lastNew=0,maxOld=0,maxNew=0;unsigned old=80,next=83;uint64_t done=0,offset=0;
    // Metadata preflight is a separate completed step, not a heartbeat.
    now=30;maxNew=30;lastNew=now;
    auto sample=[&]{const auto value=small::rankPercent(done,total);if(value>next){maxNew=std::max(maxNew,now-lastNew);lastNew=now;next=value;}};
    for(auto q:queries){for(uint32_t n=0;n<q.rows;n+=100){const auto rows=std::min<uint32_t>(100,q.rows-n);now+=rows*.0017;done+=rows;sample();}
      now+=q.series?.1:.01;done+=small::rankUnits(0);sample();offset+=q.series?90:60;
      const auto value=80+unsigned(offset*9/bytes);if(value>old){maxOld=std::max(maxOld,now-lastOld);lastOld=now;old=value;}
    }
    maxNew=std::max(maxNew,now-lastNew); // durable rank completion advances to 93
    assert(done==total&&next==92&&maxOld>60&&maxNew<60);
    assert(small::rankPercent(0,total)==83&&small::rankPercent(total,total)==92);
    std::printf("rank progress replay: oldMaxGap=%.3fs rowWorkMaxGap=%.3fs\n",maxOld,maxNew);
  }
  {
    // A paused 80% can be painted at boot, before the reader resumes. Even a
    // sixty-second metadata pass reports completed first-page records promptly.
    double at=22,last=0,gap=0;unsigned shown=80;
    for(unsigned n=1;n<=3000;++n){at+=.02;const auto p=small::rankPreflightPercent(n,3000);if(p>shown){gap=std::max(gap,at-last);last=at;shown=p;}}
    assert(shown==83&&gap<60);
    uint32_t memory[4];small::RankTotals totals;uint32_t result=0;assert(!totals.get(0,result));
    totals.reset(memory,4);totals.remember(0,10020,false);totals.remember(1,0,false);totals.remember(2,27,true);
    assert(totals.get(0,result)&&result==10020&&totals.get(1,result)&&result==0);
    assert(!totals.get(2,result)&&!totals.get(3,result)&&!totals.get(4,result)); // preserve/reload buckets and uncached pages
    size_t diskLoads=0;for(size_t n=0;n<4;++n)if(!totals.get(n,result))++diskLoads;
    assert(diskLoads==2);std::printf("rank metadata replay: cached totals halve source loads; paused preflight max gap=%.3fs\n",gap);
  }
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
