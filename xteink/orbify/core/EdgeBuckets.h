// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "SmallCatalogIndex.h"
#include <array>
namespace orbify::small {
// Fixed caller-owned storage; neither scope cardinality nor edge count can
// grow RAM. File adapters append each full chunk in one operation.
class EdgeBuckets {
  uint8_t* bytes;unsigned parts;size_t chunk;std::array<uint16_t,256> used{};bool valid=false;
 public:
  EdgeBuckets(uint8_t* buffer,unsigned count,size_t capacity):bytes(buffer),parts(count),chunk(capacity){reset(buffer);}
  bool reset(uint8_t* buffer){bytes=buffer;used.fill(0);return valid=bytes&&parts&&parts<=256&&!(parts&(parts-1))&&chunk>=EDGE_BYTES&&chunk<=UINT16_MAX&&chunk%EDGE_BYTES==0;}
  template<class Append> bool push(const Edge& edge,const Append& append){
    if(!valid)return false;const unsigned part=uint32_t(edge.scope)&(parts-1);auto* start=bytes+part*chunk;
    if(used[part]==chunk){if(!append(part,start,chunk)){valid=false;return false;}used[part]=0;}
    encodeEdge(edge,start+used[part]);used[part]+=EDGE_BYTES;return true;
  }
  template<class Append> bool finish(const Append& append){
    if(!valid)return false;for(unsigned part=0;part<parts;++part)if(used[part]){
      if(!append(part,bytes+part*chunk,used[part])){valid=false;return false;}used[part]=0;
    }return true;
  }
};
}
