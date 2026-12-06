// SPDX-License-Identifier: GPL-3.0-or-later
#include "EdgeBuckets.h"
#include <cassert>
#include <cstdio>
#include <map>
#include <vector>
int main(){
 using namespace orbify::small;
 std::vector<Edge> expected;for(uint32_t row=0;row<10020;++row){
  expected.push_back({key("author",std::to_string(row%2725)),row});
  if(row%3==0)expected.push_back({key("author",std::to_string((row+1)%2725)),row});
 }
 size_t last=0;
 for(size_t chunk:{size_t(32),size_t(128),size_t(256)}){
  std::vector<uint8_t> memory(64*chunk);EdgeBuckets bucket(memory.data(),64,chunk);size_t opens=0,bytes=0;std::map<uint64_t,std::vector<uint32_t>> actual,wanted;
  auto append=[&](unsigned part,const uint8_t* data,size_t length){++opens;bytes+=length;assert(length<=chunk&&length%EDGE_BYTES==0);
   for(size_t n=0;n<length;n+=EDGE_BYTES){Edge edge;assert(decodeEdge(data+n,edge)&&unsigned(edge.scope%64)==part);actual[edge.scope].push_back(edge.ordinal);}return true;};
  for(const auto& edge:expected){assert(bucket.push(edge,append));wanted[edge.scope].push_back(edge.ordinal);}
  assert(bucket.finish(append)&&actual==wanted&&bytes==expected.size()*EDGE_BYTES);
  if(chunk==256)assert(opens<900&&last>opens);last=opens;
  std::printf("C3 10,020-row edge replay: buffer=%zu opens=%zu bytes=%zu\n",memory.size(),opens,bytes);
 }
 uint8_t buffer[32];EdgeBuckets failed(buffer,1,32);auto no=[](unsigned,const uint8_t*,size_t){return false;};
 assert(failed.push({1,0},no)&&failed.push({1,1},no));assert(!failed.push({1,2},no)&&!failed.finish(no));
 assert(!EdgeBuckets(nullptr,1,32).finish(no));assert(!EdgeBuckets(buffer,3,16).finish(no));
}
