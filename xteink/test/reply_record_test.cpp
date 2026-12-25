// SPDX-License-Identifier: GPL-3.0-or-later
#include "ReplyRecord.h"
#include <cassert>
#include <cstdio>
#include <string>
#include <vector>
#include <ctime>
namespace rec=orbify::cache::record;
struct File {
  std::vector<uint8_t> live,durable;size_t at=0,writes=0,reads=0,syncs=0,written=0;
  int64_t writeLeft=-1;int failSync=0;int64_t flushPrefix=-1;bool failRead=false;
  size_t fileSize()const{return live.size();}
  size_t position()const{return at;}
  bool seekSet(size_t n){if(n>live.size())return false;at=n;return true;}
  int read(void* out,size_t n){++reads;if(failRead)return -1;if(at>=live.size())return 0;n=std::min(n,live.size()-at);std::memcpy(out,live.data()+at,n);at+=n;return int(n);}
  size_t write(const void* p,size_t n){++writes;if(writeLeft>=0){n=std::min<size_t>(n,size_t(writeLeft));writeLeft-=n;}
    if(at+n>live.size())live.resize(at+n);if(n)std::memcpy(live.data()+at,p,n);at+=n;written+=n;return n;}
  bool sync(){++syncs;if(failSync==int(syncs)){
      if(flushPrefix>=0){const auto n=std::min<size_t>(live.size(),size_t(flushPrefix));if(n>durable.size())durable.resize(n);std::copy_n(live.begin(),n,durable.begin());}
      return false;
    }durable=live;return true;}
  void crash(){live=durable;at=0;writeLeft=-1;failSync=0;syncs=0;flushPrefix=-1;failRead=false;}
};
auto metadata(const std::string& tag){return [tag](uint32_t hash,uint8_t* out,size_t cap,size_t& n){
  n=tag.size()+4;if(n>cap)return false;std::memcpy(out,tag.data(),tag.size());rec::put32(out+tag.size(),hash);return true;
};}
bool put(File& f,rec::Header& h,const std::string& body,const std::string& tag="meta"){
  return rec::write(f,h,7,9,uint32_t(body.size()),[&](auto& out){
    for(size_t at=0;at<body.size();at+=77){const auto n=std::min<size_t>(77,body.size()-at);if(out.write(reinterpret_cast<const uint8_t*>(body.data()+at),n)!=n)return false;}return true;
  },metadata(tag),[](uint64_t,uint64_t){return true;},[]{return true;});
}
std::string read(File& f,const rec::Header& h){
  rec::Slice<File> slice{f,h.offset(),h.length()};std::string out(h.length(),' ');
  assert(slice.read(out.data(),out.size()+17)==int(out.size()));assert(slice.read()==-1);assert(!slice.seekSet(out.size()+1));assert(slice.seekSet(0));assert(slice.read()>=0);return out;
}
int main(){
  File f;rec::Header h;const std::string first="{\"id\":1,\"title\":\"before\"}",second="{\"id\":1,\"title\":\"after\",\"long\":\""+std::string(700,'x')+"\"}";
  assert(put(f,h,first));f.crash();assert(rec::load(f,7,9,h,true)&&read(f,h)==first);
  const File baseline=f;const auto oldHeader=h;size_t cutCases=0;
  for(int64_t cut=0;cut<2000;++cut){File cutFile=baseline;auto prior=oldHeader;cutFile.writeLeft=cut;
    const bool ok=put(cutFile,prior,second);cutFile.crash();rec::Header visible;
    assert(rec::load(cutFile,7,9,visible,true));const auto body=read(cutFile,visible);assert(body==first||body==second);if(ok)assert(body==second);++cutCases;
  }
  for(int stage:{1})for(int prefix=0;prefix<3100;prefix+=7){File cutFile=baseline;auto prior=oldHeader;cutFile.syncs=0;cutFile.failSync=stage;cutFile.flushPrefix=prefix;
    assert(!put(cutFile,prior,second));cutFile.crash();rec::Header visible;
    assert(rec::load(cutFile,7,9,visible,true));const auto body=read(cutFile,visible);assert(body==first||body==second);++cutCases;
  }
  // A failed initial creation has either no published record or its complete
  // first payload. Never accept a partial body/header as a usable reply.
  for(int64_t cut=0;cut<2200;++cut){File item;rec::Header header;item.writeLeft=cut;
    const bool ok=put(item,header,first);item.crash();rec::Header visible;
    const bool found=rec::load(item,7,9,visible,true);if(found)assert(read(item,visible)==first);if(ok)assert(found);++cutCases;
  }
  for(int64_t cut=0;cut<600;++cut){File item=baseline;auto header=oldHeader;item.writeLeft=cut;
    const bool ok=rec::metadata(item,header,7,9,metadata("new stamp"));item.crash();rec::Header visible;
    assert(rec::load(item,7,9,visible,true)&&read(item,visible)==first);if(ok)assert(visible.sequence()==oldHeader.sequence()+1);++cutCases;
  }
  {
    File item=baseline;item.failRead=true;rec::Header header;assert(!rec::load(item,7,9,header,true)&&header.ioError);
    const auto before=item.live;assert(!put(item,header,second));assert(item.live==before);
    assert(rec::newer(0,UINT32_MAX)&&!rec::newer(UINT32_MAX,0));
    auto wrapped=oldHeader;rec::put32(wrapped.bytes.data()+4,UINT32_MAX);rec::put32(wrapped.bytes.data()+508,rec::crc(wrapped.bytes.data(),508));
    item=baseline;std::copy(wrapped.bytes.begin(),wrapped.bytes.end(),item.live.begin()+wrapped.index*512);item.durable=item.live;
    assert(put(item,wrapped,second));item.crash();assert(rec::load(item,7,9,wrapped,true)&&wrapped.sequence()==0&&read(item,wrapped)==second);
  }
  // Reorder whole sector persistence with either header slot current. A
  // single failed commit may leave its header ahead of its body; readers must
  // still select exactly the previous payload or the complete replacement.
  for(unsigned generation=1;generation<=2;++generation){
    File source;rec::Header current;assert(put(source,current,first));if(generation==2)assert(put(source,current,second));
    source.crash();const std::string previous=generation==1?first:second;
    const std::string replacement="{\"id\":1,\"title\":\"third\",\"data\":\""+std::string(1100,'y')+"\"}";
    for(unsigned mask=0;mask<128;++mask){File item=source;auto before=current;item.failSync=1;
      assert(!put(item,before,replacement));const auto pending=item.live;
      for(unsigned sector=0;sector<7;++sector)if(mask&(1u<<sector)){
        const size_t start=sector*512;if(start>=pending.size())continue;
        const auto end=std::min(pending.size(),start+512);if(item.durable.size()<end)item.durable.resize(end);
        std::copy(pending.begin()+start,pending.begin()+end,item.durable.begin()+start);
      }
      item.crash();rec::Header visible;assert(rec::load(item,7,9,visible,true));const auto body=read(item,visible);
      assert(body==previous||body==replacement);++cutCases;
    }
  }
  assert(put(f,h,second));const auto secondHeader=h;const auto physical=f.fileSize();
  assert(rec::metadata(f,h,7,9,metadata("not-updated")));assert(h.active()==secondHeader.active()&&f.fileSize()==physical&&read(f,h)==second);
  assert(put(f,h,first));assert(f.fileSize()==physical);
  for(unsigned n=0;n<100;++n)assert(put(f,h,n%2?first:second));assert(f.fileSize()==physical);
  // A damaged newest body falls back to a verified older reply, and future
  // writes must keep that usable fallback rather than reuse its live region.
  f.live[h.offset()]^=128;f.durable=f.live;rec::Header fallback;
  assert(rec::load(f,7,9,fallback,true));assert(read(f,fallback)!=read(f,h));
  f.writeLeft=15;assert(!put(f,fallback,first));f.crash();assert(rec::load(f,7,9,fallback,true));
  assert(!rec::load(f,8,9,h,true)&&!rec::load(f,7,10,h,true));
  File untouched=baseline;auto prior=oldHeader;
  assert(!rec::write(untouched,prior,7,9,12,[](auto&){return true;},metadata("x"),[](uint64_t,uint64_t){return false;},[]{return true;}));
  assert(untouched.live==baseline.live);
  // Fixed work bound for 10,020 cold records. One storage object per key;
  // payload and opaque metadata never become separate temp/index files.
  size_t writes=0,syncs=0,bytes=0;const auto began=std::clock();
  for(unsigned n=0;n<10020;++n){File item;rec::Header header;assert(put(item,header,first));
    writes+=item.writes;syncs+=item.syncs;bytes+=item.written;
    assert(rec::load(item,7,9,header,true)&&read(item,header)==first);
  }
  const auto cpu=double(std::clock()-began)/CLOCKS_PER_SEC;
  assert(writes<=6*10020&&syncs==10020&&bytes<20*1024*1024&&cpu<10);
  std::printf("Reply records: crash cuts=%zu records=10020 writes=%zu syncs=%zu bytes=%zu CPU=%.3fs\n",cutCases,writes,syncs,bytes,cpu);
}
