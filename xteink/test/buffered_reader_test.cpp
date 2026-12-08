// SPDX-License-Identifier: GPL-3.0-or-later
#include "BufferedReader.h"
#include <ArduinoJson.h>
#include "TestSupport.h"
#include <string>
struct Card {
  std::string bytes;
  size_t position=0, calls=0, shortRead=SIZE_MAX;
  int read(void* out,size_t n) {
    ++calls;n=std::min({n,bytes.size()-position,shortRead});
    std::memcpy(out,bytes.data()+position,n);position+=n;return int(n);
  }
};
int main() {
  // Representative large manifest. Bound filesystem calls, including its
  // per-call SD lock: correctness alone hid the byte-at-a-time regression.
  Card card;card.bytes="{\"items\":[";
  for(unsigned n=0;n<200;++n)card.bytes+=(n?",":"")+std::string("{\"id\":")+std::to_string(n)+",\"title\":\""+std::string(400,'x')+"\"}";
  card.bytes+="]}";
  char buffer[2048];
  orbify::BufferedReader<Card> reader(card,buffer,sizeof(buffer));
  JsonDocument doc;CHECK(!deserializeJson(doc,reader));
  CHECK(doc["items"].size()==200);CHECK(doc["items"][199]["id"]==199);
  std::printf("catalog JSON: bytes=%zu SD calls=%zu\n",card.bytes.size(),card.calls);
  CHECK(card.calls<50);
  Card source{card.bytes};orbify::HashingFile<Card> hashed(source);orbify::BufferedReader<orbify::HashingFile<Card>> hashReader(hashed,buffer,sizeof(buffer));
  JsonDocument same;CHECK(!deserializeJson(same,hashReader));uint32_t expectedHash=2166136261u;
  for(unsigned char c:card.bytes)expectedHash=(expectedHash^c)*16777619u;
  CHECK(hashed.hash==expectedHash&&source.calls<50);CHECK(same.as<JsonVariantConst>()==doc.as<JsonVariantConst>());
  for(size_t chunk:{size_t(1),size_t(17),size_t(2048)}) {
    Card partial{std::string("a\0b\xff",4)};partial.shortRead=chunk;
    orbify::BufferedReader<Card> stream(partial,buffer,sizeof(buffer));
    char out[9]{};CHECK(stream.readBytes(out,sizeof(out))==4);
    CHECK(std::string(out,4)==partial.bytes);CHECK(stream.read()==-1);
  }
  Card unused;std::string body=R"({"title":"owned copy"})";
  orbify::BufferedReader<Card> memory(unused,body.data(),body.size(),true);
  JsonDocument saved;CHECK(!deserializeJson(saved,memory));
  body.assign(body.size(),'x');CHECK(saved["title"]=="owned copy");
  CHECK(unused.calls==0&&memory.read()==-1);
  orbify::BufferedReader<Card> empty(unused,nullptr,0,true);CHECK(empty.read()==-1&&unused.calls==0);
  return report("buffered catalog JSON and bounded SD calls");
}
