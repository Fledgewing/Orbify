// SPDX-License-Identifier: GPL-3.0-or-later
#include "ReadHandles.h"
#include <cassert>
#include <iostream>
struct File {
  bool valid=false;unsigned value=0;size_t cursor=0;
  std::string path;
  explicit operator bool()const{return valid;}
  void close(){valid=false;cursor=0;path.clear();}
};
struct SameKey {
  uint64_t* calls;
  bool operator()(const std::string& a,const std::string& b)const{if(calls)++*calls;return a==b;}
};
template<size_t Slots> unsigned replay(uint64_t* comparisons=nullptr) {
  orbify::bulk::ReadHandles<File,Slots,SameKey> cache{SameKey{comparisons}};unsigned opens=0;
  auto open=[&](const std::string& path,File& f){++opens;f.valid=true;f.path=path;return true;};
  for(unsigned row=0;row<10020;++row)for(unsigned stream=0;stream<32;++stream) {
    const auto path=std::string("page-journal/a/segments/0/0/")+std::to_string(stream);
    auto* f=cache.get(path,open);assert(f&&f->path==path);f->cursor=row;
  }
  return opens;
}
int main(){
  uint64_t comparisons=0;
  const auto before=replay<1>(),after=replay<orbify::bulk::CatalogReadHandleCount>(&comparisons);assert(before==320640&&after<=64);
  std::cout<<"full-path comparisons="<<comparisons<<" limit=350000\n"<<std::flush;
  assert(comparisons<=350000);
  orbify::bulk::ReadHandles<File,2> cache;unsigned opens=0,value=1;
  auto open=[&](const std::string& p,File& f){++opens;f.valid=p!="missing";f.value=value;return bool(f);};
  assert(cache.get("a",open)->value==1);assert(cache.get("b",open));
  assert(cache.find("a"));assert(cache.get("c",open));assert(!cache.find("b"));
  assert(!cache.get("missing",open));assert(cache.find("c"));
  cache.invalidate("c");value=2;assert(cache.get("c",open)->value==2);
  cache.clear();assert(!cache.find("a")&&!cache.find("c"));
  assert(cache.get("a",open)->value==2);assert(opens==6);
  orbify::bulk::ReadHandles<File,3> admission;
  assert(admission.get("a",open));assert(admission.get("b",open,[]{return false;}));
  assert(!admission.find("a")&&admission.find("b"));
  assert(admission.get("c",open,[]{return true;}));assert(admission.find("b"));
  assert(orbify::bulk::readPathHash("costarring")==orbify::bulk::readPathHash("liquid"));
  orbify::bulk::ReadHandles<File,2> collisions;
  auto collidingOpen=[](const std::string& path,File& f){f.valid=true;f.path=path;return true;};
  assert(collisions.get("costarring",collidingOpen)->path=="costarring");
  assert(collisions.get("liquid",collidingOpen)->path=="liquid");
  assert(collisions.find("costarring")->path=="costarring");
  collisions.invalidate("costarring");assert(!collisions.find("costarring"));
  assert(collisions.find("liquid")->path=="liquid");
  std::cout<<"read handles: 10020 rows / 32 streams, opens "<<before<<" -> "<<after<<"; eviction/failure/replacement/reset/admission pass\n";
}
