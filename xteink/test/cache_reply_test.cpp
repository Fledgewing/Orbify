// SPDX-License-Identifier: GPL-3.0-or-later
#include "CacheReply.h"
#include "TestSupport.h"
#include <string>
struct Card {
  std::string bytes;size_t at=0,calls=0;
  int read(void* p,size_t n){++calls;n=std::min(n,bytes.size()-at);std::memcpy(p,bytes.data()+at,n);at+=n;return int(n);}
};
int main(){
  uint64_t total=0;char buffer[256];
  for(unsigned n=1;n<=10020;++n){
    Card file{"{\"id\":"+std::to_string(n)+",\"title\":\"Synthetic\",\"description\":\""+std::string(1200,'x')+"\"}"};
    JsonDocument ids;CHECK(orbify::cache::readReferenceIds(file,ids,buffer,sizeof(buffer)));
    CHECK(ids["id"]==n&&ids["title"]=="Synthetic"&&ids["description"].isNull());
    total+=file.calls;
  }
  CHECK(total<60000); // per-byte reader performs more than 12 million IO calls
  Card list{R"({"items":[{"id":1,"title":"One"},{"id":2,"title":"Two"}]})"};JsonDocument ids;
  CHECK(orbify::cache::readReferenceIds(list,ids,buffer,sizeof(buffer)));CHECK(ids["items"].size()==2);
  Card bad{R"({"items":[{"id":1)"};CHECK(!orbify::cache::readReferenceIds(bad,ids,buffer,sizeof(buffer)));
  std::printf("C3 cache reference replay: books=10020 SD calls=%llu\n",(unsigned long long)total);
  return report("bounded C3 cache reference parsing");
}
