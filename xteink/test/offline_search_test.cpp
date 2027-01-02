// SPDX-License-Identifier: GPL-3.0-or-later
#include "BulkCatalog.h"
#include "OfflineSearch.h"
#include "TestSupport.h"
#include <chrono>
#include <map>

struct Disk : orbify::bulk::Files {
  std::map<std::string,std::string> files;
  size_t maxRange=0,reads=0,membershipReads=0;
  bool read(const std::string& p,std::string& out) override {
    // Search must stream rank chunks and must never load the manifest index.
    CHECK(p.find("/ranks/")==std::string::npos);
    CHECK(p.find("manifest/index")==std::string::npos);
    auto at=files.find(p);if(at==files.end())return false;out=at->second;++reads;return true;
  }
  bool write(const std::string&,const std::string&)override{return false;}
  bool erase(const std::string&)override{return false;}
  bool exists(const std::string& p)override{return files.count(p);}
  size_t size(const std::string& p)override{auto at=files.find(p);return at==files.end()?0:at->second.size();}
  bool readRange(const std::string& p,void* out,size_t at,size_t n)override {
    if(p.find("/members/")!=std::string::npos)++membershipReads;
    maxRange=std::max(maxRange,n);auto it=files.find(p);
    if(it==files.end()||at>it->second.size()||n>it->second.size()-at)return false;
    memcpy(out,it->second.data()+at,n);return true;
  }
};
struct Arena : ArduinoJson::Allocator {
  size_t live=0,peak=0;
  std::map<void*,size_t> blocks;
  void* allocate(size_t n)override{void* p=malloc(n);if(p){blocks[p]=n;live+=n;peak=std::max(peak,live);}return p;}
  void deallocate(void* p)override{if(p){live-=blocks[p];blocks.erase(p);free(p);}}
  void* reallocate(void* p,size_t n)override{if(!p)return allocate(n);auto old=blocks[p];void* q=realloc(p,n);if(q){blocks.erase(p);blocks[q]=n;live=live-old+n;peak=std::max(peak,live);}return q;}
};
int main(){
  CHECK(orbify::search::contains("Mixed CASE","case"));
  CHECK(!orbify::search::contains("one","longer"));
  CHECK(orbify::search::contains("Caf\xc3\xa9","f\xc3\xa9"));
  CHECK(orbify::search::serverReplyRequired("/plugin/catalog/books?sort=title&q=term",true));
  CHECK(orbify::search::serverReplyRequired("/plugin/catalog/books?q=term&size=20",true));
  CHECK(!orbify::search::serverReplyRequired("/plugin/catalog/books?q=term",false));
  CHECK(!orbify::search::serverReplyRequired("/plugin/catalog/books?q=&size=20",true));
  CHECK(!orbify::search::serverReplyRequired("/plugin/catalog/books?sort=title",true));
  Disk disk;disk.files["bulk/active"]="a";
  constexpr int count=10020;
  std::string rank;
  for(int64_t id=1;id<=count;++id){
    rank.append(reinterpret_cast<const char*>(&id),sizeof(id));
    disk.files["bulk/a/books/"+std::to_string(id&255)+"/"+std::to_string(id)+".json"]=
      "{\"id\":"+std::to_string(id)+",\"title\":\""+(id%2?"Alpha":"Other")+" "+std::to_string(id)+"\",\"authors\":[\"First\",\"Second Author\"],\"formats\":[\""+(id%3?"epub":"cbz")+"\"]}";
  }
  disk.files["bulk/a/ranks/title:asc"]=rank;
  Arena arena;
  const auto began=std::chrono::steady_clock::now();
  {
    orbify::bulk::Catalog catalog(disk,&arena);JsonDocument out(&arena);
    CHECK(catalog.reply("/plugin/catalog/books?sort=title&q=aLPHa&size=10&page=2",out));
    CHECK(out["total"]==5010&&out["hasNext"]==true);
    CHECK(out["items"].size()==10&&out["items"][0]["id"]==21);
    CHECK(disk.maxRange<=512);
    const auto peak=arena.peak;
    CHECK(catalog.reply("/plugin/catalog/books?sort=title&q=second+AUTHOR&size=10&page=1002",out));
    CHECK(out["total"]==count&&out["hasNext"]==false);
    CHECK(out["items"].size()==10&&out["items"][0]["id"]==10011);
    // Cardinality and match count cannot grow the live search allocation.
    CHECK(arena.peak<=peak+1024);
    CHECK(catalog.reply("/plugin/catalog/books?sort=title&q=absent",out));
    CHECK(out["total"]==0&&out["items"].size()==0&&!out["hasNext"].as<bool>());
    CHECK(catalog.reply("/plugin/catalog/books?sort=title&q=Alpha&offset=5010",out));
    CHECK(out["items"].size()==0&&out["total"]==5010);
    // The real browser always requests EPUB. That ordinary search must not
    // binary-search the SD membership file once per book.
    CHECK(catalog.reply("/plugin/catalog/books?sort=title&q=second+AUTHOR&format=epub&size=10",out));
    CHECK(out["total"]==6680&&out["items"].size()==10&&out["items"][0]["id"]==1);
    CHECK(disk.membershipReads==0);
    CHECK(arena.peak<=peak+1024);
    CHECK(catalog.reply("/plugin/catalog/books?sort=title&q=second+AUTHOR&format=cbz&size=10",out));
    CHECK(out["total"]==3340&&out["items"][0]["id"]==3&&disk.membershipReads==0);
    // A missing rich row is a local miss, never a manifest-sized allocation.
    disk.files.erase("bulk/a/books/1/1.json");
    CHECK(!catalog.reply("/plugin/catalog/books?sort=title&q=Alpha",out));
  }
  CHECK(arena.live==0);
  printf("offline search: 10,020 rows, 512-byte rank reads, peak arena %zu bytes, six scans %lld ms\n",arena.peak,
      static_cast<long long>(std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-began).count()));
  return report("offline search");
}
