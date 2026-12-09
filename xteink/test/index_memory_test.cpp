// SPDX-License-Identifier: GPL-3.0-or-later
#include "PageJournal.h"
#include <cassert>
#include <map>
#include <cstdio>
struct Heap:ArduinoJson::Allocator{
 struct alignas(std::max_align_t) Header{size_t size;};size_t live=0,limit=SIZE_MAX;
 void* allocate(size_t n)override{if(n>limit-live)return nullptr;auto* p=static_cast<Header*>(malloc(sizeof(Header)+n));assert(p);p->size=n;live+=n;return p+1;}
 void deallocate(void* p)override{if(p){auto* h=static_cast<Header*>(p)-1;live-=h->size;free(h);}}
 void* reallocate(void*,size_t)override{assert(false);return nullptr;}
};
struct Disk:orbify::bulk::Files{
 std::map<std::string,std::string> data;size_t roomLimit=SIZE_MAX;
 bool room(size_t n)override{return n<=roomLimit;}
 bool read(const std::string& p,std::string& s)override{auto i=data.find(p);if(i==data.end())return false;s=i->second;return true;}
 bool write(const std::string& p,const std::string& s)override{data[p]=s;return true;}
 bool exists(const std::string& p)override{return data.count(p);}
 bool erase(const std::string& p)override{for(auto i=data.begin();i!=data.end();)if(i->first.find(p)==0)i=data.erase(i);else ++i;return true;}
};
int main(){
 using namespace orbify::bulk;Heap heap;Disk disk;
 {Heap denied;denied.limit=0;Disk empty;PageJournal fresh(empty,&denied);indexMemoryFailed=false;assert(!fresh.write("unpublished","value"));assert(indexMemoryFailed&&empty.data.empty());denied.limit=SIZE_MAX;indexMemoryFailed=false;assert(fresh.write("retry","value"));}

 {PageJournal journal(disk,&heap);assert(journal.write("kept","value"));const auto head=disk.data["page-journal/head"];
  heap.limit=heap.live;indexMemoryFailed=false;
  assert(!journal.write("synthetic key longer than inline storage","unpublished"));assert(indexMemoryFailed);assert(disk.data["page-journal/head"]==head);
  heap.limit=heap.live+5;indexMemoryFailed=false;assert(!journal.write("node","unpublished"));assert(indexMemoryFailed);assert(disk.data["page-journal/head"]==head);
  heap.limit=heap.live;std::string out;assert(journal.read("kept",out)&&out=="value");
  indexMemoryFailed=false;char split[5];assert(journal.readRange("kept",split,0,2));assert(journal.readRange("kept",split+2,2,3));assert(std::string(split,5)=="value"&&!indexMemoryFailed); // optional sequential read-ahead may be denied
  indexMemoryFailed=false;assert(!journal.consolidate([]{return false;},[](size_t,size_t){}));assert(indexMemoryFailed);assert(disk.data["page-journal/head"]==head);
  heap.limit=heap.live+12;indexMemoryFailed=false;assert(!journal.consolidate([]{return false;},[](size_t,size_t){}));assert(indexMemoryFailed);assert(disk.data["page-journal/head"]==head);
  heap.limit=SIZE_MAX;indexMemoryFailed=false;assert(journal.consolidate([]{return false;},[](size_t,size_t){}));assert(journal.read("kept",out)&&out=="value");
 }
 assert(heap.live==0);
 // A full catalog retains its journal index and append buffer. Consolidation
 // may add one pointer per entry and optional read-ahead, reusing the append
 // page rather than allocating a second 512 KiB page or destination table. Include multiple output segments and tombstones.
 {Heap bounded;Disk card;
  {PageJournal journal(card,&bounded);constexpr size_t count=12000;
   const auto payload=[](size_t i){return std::to_string(i)+std::string(128,char('a'+i%26));};
   for(size_t first=0;first<count;first+=256){assert(journal.beginBatch());
    for(size_t i=first;i<std::min(count,first+256);++i)assert(journal.write("record/"+std::to_string(i),payload(i)));
    assert(journal.endBatch());}
   assert(journal.erase("absent/"));assert(journal.write("absent/kept","retained"));
   card.roomLimit=(count+2)*sizeof(void*)+64*1024;
   bounded.limit=bounded.live+card.roomLimit;
   indexMemoryFailed=false;assert(journal.consolidate([]{return false;},[](size_t,size_t){}));assert(!indexMemoryFailed);
   for(size_t i=0;i<count;++i){std::string out;assert(journal.read("record/"+std::to_string(i),out)&&out==payload(i));}
   // The moved-from append vector must retain its PSRAM allocator. A later
   // batch must be charged to the same heap, not fall back to ordinary malloc.
   card.roomLimit=SIZE_MAX;bounded.limit=SIZE_MAX;const auto before=bounded.live;
   assert(journal.beginBatch());assert(bounded.live>=before+512*1024);
   journal.abortBatch();
   journal.reset();PageJournal reopened(card,&bounded);std::string out;
   assert(reopened.read("absent/kept",out)&&out=="retained");assert(!reopened.exists("absent/missing"));
   for(size_t i=0;i<count;++i)assert(reopened.read("record/"+std::to_string(i),out)&&out==payload(i));
  }assert(bounded.live==0);
 }
 std::puts("PASS consolidation working set: 12,000 records, bounded pointer/page scratch, tombstones and reopened offsets");
 std::puts("PASS denied key/node/buffer/consolidation allocation: no invalid writes, old head readable, retry succeeds");
}
