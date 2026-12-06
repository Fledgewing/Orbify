// SPDX-License-Identifier: GPL-3.0-or-later
#include "JsonArrayStream.h"
#include "CacheReply.h"
#include "CatalogWindow.h"
#include "StreamRewrite.h"
#include "CatalogProjection.h"
#include "CatalogCache.h"
#include "TestSupport.h"
#include <map>
#include <ctime>
struct Card {
  std::string bytes;size_t at=0,calls=0;
  int read(void* p,size_t n){++calls;n=std::min(n,bytes.size()-at);std::memcpy(p,bytes.data()+at,n);at+=n;return int(n);}
  bool seekSet(size_t n){if(n>bytes.size())return false;at=n;return true;}
  size_t fileSize()const{return bytes.size();}
  size_t position()const{return at;}
  bool failWrite=false;
  size_t write(const uint8_t* p,size_t n){if(failWrite)return 0;if(at+n>bytes.size())bytes.resize(at+n);std::memcpy(bytes.data()+at,p,n);at+=n;return n;}
};
struct Cap:ArduinoJson::Allocator {
  struct alignas(std::max_align_t) Header{size_t size;};size_t live=0,peak=0;
  void* allocate(size_t n)override{if(n>11*1024-live)return nullptr;auto* p=static_cast<Header*>(std::malloc(sizeof(Header)+n));if(!p)return nullptr;p->size=n;live+=n;peak=std::max(peak,live);return p+1;}
  void deallocate(void* p)override{if(!p)return;auto* h=static_cast<Header*>(p)-1;live-=h->size;std::free(h);}
  void* reallocate(void* p,size_t n)override{
    if(!p)return allocate(n);auto* h=static_cast<Header*>(p)-1;const auto old=h->size;
    if(n>11*1024-live+old)return nullptr;auto* next=static_cast<Header*>(std::realloc(h,sizeof(Header)+n));if(!next)return nullptr;
    next->size=n;live=live-old+n;peak=std::max(peak,live);return next+1;
  }
};
int main(){
  JsonDocument filter;deserializeJson(filter,R"({"page":true,"size":true,"total":true,"buckets":true,"items":[{"id":true,"title":true,"authors":true,"seriesName":true,"addedAt":true}]})");
  std::map<unsigned,std::string> pages;std::map<unsigned,JsonDocument> expected;
  for(unsigned page=1;page<=3;++page){JsonDocument raw;raw["page"]=page;raw["size"]=100;raw["total"]=235;
    raw["ignored"]=R"(escaped "items":[ is just text)";raw["nested"]["items"][0]="also ignored";
    raw["buckets"][0]["key"]="A";raw["buckets"][0]["index"]=0;
    for(unsigned n=(page-1)*100;n<std::min(page*100,235u);++n){auto row=raw["items"].add<JsonObject>();row["id"]=n+1;
      row["title"]="Synthetic "+std::to_string(n)+std::string(100,'x');row["authors"][0]="Author";
      row["seriesName"]="Series "+std::to_string(n%3);row["addedAt"]="2026-01-01";row["description"]=std::string(1200,'z');}
    serializeJson(raw,pages[page]);CHECK(!deserializeJson(expected[page],pages[page],DeserializationOption::Filter(filter)));
  }
  Cap heap;uint64_t calls=0;
  {
    Cap fullHeap;JsonDocument full(&fullHeap);Card file{pages[1]};char buffer[256];orbify::BufferedReader<Card> reader(file,buffer,sizeof(buffer));
    const auto error=deserializeJson(full,reader,DeserializationOption::Filter(filter));CHECK(error==DeserializationError::NoMemory||full.overflowed());
  }
  for(unsigned page=1;page<=24;++page){JsonDocument out(&heap);
    const auto url="/plugin/catalog/books?format=epub&sort=title&size=10&page="+std::to_string(page);
    CHECK(orbify::catalog::readCachedSlice(url,[&](const std::string& source,size_t offset,size_t count,JsonDocument& doc){
      const auto mark=source.find("page=");if(mark==std::string::npos)return false;unsigned p=std::strtoul(source.c_str()+mark+5,nullptr,10);
      auto it=pages.find(p);if(it==pages.end())return false;Card file{it->second};char buffer[256];
      const bool ok=orbify::readJsonWindow(file,filter.as<JsonVariantConst>(),offset,count,doc,buffer,sizeof(buffer));calls+=file.calls;return ok;
    },out));
    const unsigned start=(page-1)*10,source=start/100+1;
    CHECK(out["page"]==page&&out["size"]==10&&out["total"]==235);CHECK(out["hasNext"]==(page<24));
    CHECK(out["items"].size()==std::min(10u,235-start));CHECK(out["buckets"][0]["key"]=="A");
    for(unsigned n=0;n<out["items"].size();++n)CHECK(out["items"][n].as<JsonVariantConst>()==expected[source]["items"][start%100+n].as<JsonVariantConst>());
  }
  {
    Card file{pages[1]};char buffer[256];unsigned seen=0;
    CHECK(orbify::cache::visitReferenceIds(file,&heap,buffer,sizeof(buffer),[&](JsonVariantConst row){CHECK(row["id"]==++seen);CHECK(!row["title"].isNull());}));CHECK(seen==100);
  }
  {
    Card source{pages[1]},output;const auto before=source.bytes;
    JsonDocument fields;fields["title"]="Changed locally";
    const auto result=orbify::rewriteItems(source,output,&heap,[&](JsonVariant row){return orbify::cache::patchBook(row,42,fields.as<JsonObjectConst>());});
    CHECK(result.located&&result.ok&&result.changed&&result.bytes==output.bytes.size());CHECK(source.bytes==before);
    uint32_t hash=2166136261u;for(unsigned char c:output.bytes)hash=(hash^c)*16777619u;CHECK(hash==result.hash);
    JsonDocument actual,wanted;CHECK(!deserializeJson(actual,output.bytes));CHECK(!deserializeJson(wanted,before));
    CHECK(orbify::cache::patchBook(wanted.as<JsonVariant>(),42,fields.as<JsonObjectConst>()));
    CHECK(actual.as<JsonVariantConst>()==wanted.as<JsonVariantConst>());
    Card failed;failed.failWrite=true;source.at=0;
    const auto fault=orbify::rewriteItems(source,failed,&heap,[&](JsonVariant row){return orbify::cache::patchBook(row,42,fields.as<JsonObjectConst>());});
    CHECK(fault.located&&!fault.ok&&source.bytes==before);
  }
  {
    // Full's retained list has the union of all browser fields. Every 10-row
    // view must equal the original rich response under the same reader filter.
    std::string compact=pages[1];size_t length=compact.size();
    CHECK(orbify::projectListInPlace(reinterpret_cast<uint8_t*>(compact.data()),length));compact.resize(length);
    Card projected{compact};CHECK(compact.size()<pages[1].size()/3);
    for(unsigned offset=0;offset<100;offset+=10){JsonDocument out(&heap);char scratch[256];
      CHECK(orbify::readJsonWindow(projected,filter.as<JsonVariantConst>(),offset,10,out,scratch,sizeof(scratch)));
      for(unsigned n=0;n<10;++n)CHECK(out["items"][n].as<JsonVariantConst>()==expected[1]["items"][offset+n].as<JsonVariantConst>());
      CHECK(out["buckets"][0]["key"]=="A"&&out["total"]==235&&out["size"]==100);
    }
    JsonDocument actual;CHECK(!deserializeJson(actual,projected.bytes));CHECK(actual["nested"]["items"][0]=="also ignored");
    CHECK(actual["items"][0]["description"].isNull());
    const auto began=std::clock();size_t replayBytes=0;
    // 10,100 rich source rows replayed through the real projection, with a
    // fresh bounded row arena on each visit. This catches raw-body retention
    // and accidental whole-page DOM work without SD or network variability.
    for(unsigned page=0;page<101;++page){auto replay=pages[1];size_t size=replay.size();
      CHECK(orbify::projectListInPlace(reinterpret_cast<uint8_t*>(replay.data()),size));replayBytes+=size;
    }
    const double cpu=double(std::clock()-began)/CLOCKS_PER_SEC;
    CHECK(replayBytes<3*1024*1024&&cpu<10.0);
    std::printf("C3 projection replay: rows=10100 written=%zu CPU=%.3fs limit=10s\n",replayBytes,cpu);
    for(const std::string broken:{"{}","{\"items\":[{\"id\":1,}]}","{\"items\":[1]}","{\"items\":[{\"id\":1}"}){
      auto copy=broken;size_t n=copy.size();CHECK(!orbify::projectListInPlace(reinterpret_cast<uint8_t*>(copy.data()),n));
    }
    for(const std::string raw:{R"({"items":[]})",R"({"items":[{}]})",R"( { "items" : [ { "title" : "\"a\\b\u0043", "unused" : {"items":[true,null,1.25e-4]} , "id": 5 } ], "total": 1 } )"}){
      auto copy=raw;size_t n=copy.size();CHECK(orbify::projectListInPlace(reinterpret_cast<uint8_t*>(copy.data()),n));copy.resize(n);
      JsonDocument wanted,actual,keep;keep["items"][0]["id"]=true;keep["items"][0]["title"]=true;keep["total"]=true;
      CHECK(!deserializeJson(wanted,raw,DeserializationOption::Filter(keep)));CHECK(!deserializeJson(actual,copy));
      CHECK(actual.as<JsonVariantConst>()==wanted.as<JsonVariantConst>());
    }
  }
  CHECK(heap.live==0&&heap.peak<=11*1024);CHECK(calls<30000);
  std::printf("C3 streamed windows: 235 books, 24 exact windows, allocator peak=%zu SD calls=%llu\n",heap.peak,(unsigned long long)calls);
  return report("bounded C3 source-page windows and references");
}
