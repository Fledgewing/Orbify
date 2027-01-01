#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Host replay of the production C3 query reader over its real rank/row formats."""
from pathlib import Path
import os,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[2]
text=(root/'xteink/orbify/SmallCatalogStore.cpp').read_text()
start=text.index('bool read(const std::string& url,JsonVariantConst filter,JsonDocument& out)')
reader=text[start:text.index('\nvoid patch(',start)]
program=r'''
#include <ArduinoJson.h>
#include <cassert>
#include <cstdio>
#include <memory>
#include <vector>
#include "HalStorage.h"
#include "SmallCatalogQuery.h"
#include "OfflineSearch.h"
#include "JsonInput.h"
namespace record=orbify::cache::record;
using namespace orbify::small;
namespace OrbifyCache {struct Lock{};Lock lockForRead(){return {};}}
struct State{char generation='a';uint32_t owner=7,rows=201;}head;
struct Scratch{std::unique_ptr<uint8_t[]> data;bool reserve(size_t n){data.reset(new uint8_t[n]);return true;}};
std::string path(char gen,const char* part){return std::string(1,gen)+"/"+part;}
std::string object(char gen,const char* kind,uint64_t key){return std::string(1,gen)+"/"+kind+"/"+std::to_string(key);}
bool active(){return true;}
bool queryFailure(unsigned stage){std::printf("query failed stage %u\n",stage);return false;}
bool readBlob(const std::string&,uint64_t,void*,size_t){return false;}
bool mask(char,uint64_t scope,uint8_t* bits,size_t size){
 std::memset(bits,0,size);
 if(scope==key("author","First"))for(uint32_t n=0;n<head.rows;++n)if(n%2)bits[n/8]|=1u<<(n%8);
 return true;
}
''' + reader + r'''
int main(){
 auto loc=Storage.open(path('a',"loc").c_str(),O_CREAT|O_RDWR);
 auto data=Storage.open(path('a',"rows").c_str(),O_CREAT|O_RDWR);
 uint8_t sector[512];assert(initialize(loc,"BSL1",head.owner,head.rows,LOCATION,head.rows,sector));
 for(uint32_t n=0;n<head.rows;++n){
  const std::string row="{\"id\":"+std::to_string(n+1)+",\"title\":\""+(n%2?"Alpha":"Other")+" "+std::to_string(n)+"\",\"authors\":[\"First\",\"Secondary Author\"]}";
  Location entry{n+1,{0,uint32_t(data.position()),uint32_t(row.size()),0,fnv(reinterpret_cast<const uint8_t*>(row.data()),row.size()),0}};
  assert(writeLocation(loc,n,entry));assert(data.write(row.data(),row.size())==row.size());
 }
 auto rank=Storage.open(object('a',"r",rankKey("title","asc")).c_str(),O_CREAT|O_RDWR);
 uint8_t bytes[512];RankWriter<HalFile> writer(rank,bytes,sizeof(bytes),head.owner,head.rows,rankKey("title","asc"));
 for(uint32_t n=head.rows;n--;)assert(writer.add(n));assert(writer.finish());
 JsonDocument filter,out;filter["items"][0]=true;
 const auto wanted=filter.as<JsonVariantConst>();
 assert(read("/plugin/catalog/books?q=AlPhA&sort=title&size=10&page=2",wanted,out));
 assert(out["total"]==100&&out["items"].size()==10&&out["items"][0]["id"]==180&&out["hasNext"]==true);
 assert(read("/plugin/catalog/books?q=sEcOnDaRy+author&sort=title&size=10&page=21",wanted,out));
 assert(out["total"]==201&&out["items"].size()==1&&out["items"][0]["id"]==1&&out["hasNext"]==false);
 assert(read("/plugin/catalog/books?q=missing&sort=title&buckets=1",wanted,out));
 assert(out["total"]==0&&out["items"].size()==0&&out["buckets"].size()==0&&out["hasNext"]==false);
 assert(read("/plugin/catalog/books?q=secondary&sort=title&author=First&offset=98&size=10",wanted,out));
 assert(out["total"]==100&&out["items"].size()==2&&out["items"][0]["id"]==4);
 assert(read("/plugin/catalog/books?q=Alpha&sort=title&offset=100",wanted,out));
 assert(out["total"]==100&&out["items"].size()==0);
 // CRC corruption fails closed rather than returning partial search results.
 auto& body=*Storage.files[path('a',"rows")];body[0]='!';
 assert(!read("/plugin/catalog/books?q=Alpha&sort=title",wanted,out));
 std::puts("PASS production C3 saved search: title, secondary author, case, rank order, paging, filters, no matches and corrupt row");
}
'''
with tempfile.TemporaryDirectory() as directory:
 p=Path(directory);(p/'test.cpp').write_text(program)
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-O1','-I'+sys.argv[1],'-I'+str(root/'xteink/orbify/core'),'-I'+str(root/'xteink/test/refresh_journal_stubs'),str(p/'test.cpp'),str(root/'xteink/orbify/core/Mirror.cpp'),'-o',str(p/'test')],check=True)
 subprocess.run([str(p/'test')],check=True)
