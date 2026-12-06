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
 std::map<std::string,std::string> data;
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
 std::puts("PASS denied key/node/buffer/consolidation allocation: no invalid writes, old head readable, retry succeeds");
}
