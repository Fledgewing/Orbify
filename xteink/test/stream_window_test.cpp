// SPDX-License-Identifier: GPL-3.0-or-later
#include "JsonArrayStream.h"
#include "CacheReply.h"
#include "CatalogWindow.h"
#include "StreamRewrite.h"
#include "CatalogCache.h"
#include "TestSupport.h"
#include <map>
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
  CHECK(heap.live==0&&heap.peak<=11*1024);CHECK(calls<30000);
  std::printf("C3 streamed windows: 235 books, 24 exact windows, allocator peak=%zu SD calls=%llu\n",heap.peak,(unsigned long long)calls);
  return report("bounded C3 source-page windows and references");
}
