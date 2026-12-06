// SPDX-License-Identifier: GPL-3.0-or-later
#include "ReadHandles.h"
#include <cassert>
#include <iostream>
struct File {
  bool valid=false;unsigned value=0;size_t cursor=0;
  explicit operator bool()const{return valid;}
  void close(){valid=false;cursor=0;}
};
template<size_t Slots> unsigned replay() {
  orbify::bulk::ReadHandles<File,Slots> cache;unsigned opens=0;
  auto open=[&](const std::string& path,File& f){++opens;f.valid=true;f.value=unsigned(path[0]);return true;};
  for(unsigned row=0;row<10020;++row)for(const char* path:{"books","states","names","members"}) {
    auto* f=cache.get(path,open);assert(f&&f->value==unsigned(path[0]));f->cursor=row;
  }
  return opens;
}
int main(){
  const auto before=replay<1>(),after=replay<orbify::bulk::CatalogReadHandleCount>();assert(before==40080&&after<=8);
  orbify::bulk::ReadHandles<File,2> cache;unsigned opens=0,value=1;
  auto open=[&](const std::string& p,File& f){++opens;f.valid=p!="missing";f.value=value;return bool(f);};
  assert(cache.get("a",open)->value==1);assert(cache.get("b",open));
  assert(cache.find("a"));assert(cache.get("c",open));assert(!cache.find("b"));
  assert(!cache.get("missing",open));assert(cache.find("c"));
  cache.invalidate("c");value=2;assert(cache.get("c",open)->value==2);
  cache.clear();assert(!cache.find("a")&&!cache.find("c"));
  assert(cache.get("a",open)->value==2);assert(opens==6);
  std::cout<<"read handles: 10020 rows, opens "<<before<<" -> "<<after<<"; eviction/failure/replacement/reset pass\n";
}
