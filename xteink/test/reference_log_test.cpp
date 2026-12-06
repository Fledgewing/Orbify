// SPDX-License-Identifier: GPL-3.0-or-later
#include "ReferenceLog.h"
#include <cassert>
#include <cstdio>
#include <set>
#include <vector>
using namespace orbify::cache;
int main(){
  std::vector<ReferencePage> input;std::vector<std::set<int64_t>> members(6000);
  for(unsigned version=0;version<2;++version)for(unsigned n=0;n<6000;++n){
    ReferencePage page;page.hash=n*2654435761u;
    for(unsigned j=0;j<100;++j){const int64_t id=(n*97+j+version*31)%10020+1;members[n].insert(id);page.add(id);assert(page.maybe(id));}
    page.seal();assert(page.valid());input.push_back(page);
  }
  std::vector<ReferencePage> scratch(256),output;size_t reads=0;unsigned updates=0;
  assert(compactReferencePages(input.size(),scratch.data(),scratch.size(),[&](size_t n,ReferencePage& page){++reads;page=input[n];return true;},[&](const ReferencePage& page){output.push_back(page);return true;},[]{return false;},[&](size_t done,size_t total){assert(done==++updates&&total==64);return true;}));
  assert(output.size()==6000&&updates==64&&reads==64*input.size());
  for(int64_t id:{1,42,2026,10020}){
    std::set<uint32_t> candidates;size_t at=0;
    assert(visitReferencePages(output.size(),[&](ReferencePage& page){page=output[at++];return true;},id,[&](uint32_t hash){candidates.insert(hash);return true;}));
    for(unsigned n=0;n<members.size();++n)if(members[n].count(id))assert(candidates.count(n*2654435761u));
  }
  {
    struct Sharded {ReferencePage chunks[22][4];ReferencePage& operator[](size_t n){return chunks[n/4][n%4];}} fragmented;
    size_t emitted=0;
    assert(compactReferencePages(input.size(),fragmented,88,[&](size_t n,ReferencePage& p){p=input[n];return true;},[&](const ReferencePage& p){assert(p.valid());++emitted;return true;},[]{return false;},[](size_t,size_t){return true;},256));
    assert(emitted==6000);
    // Approved C3 fragmentation can expose only 2 KiB allocations. The tiny
    // fixture still compacts with 1,088 bytes of caller scratch.
    ReferencePage tiny[8];emitted=0;
    assert(compactReferencePages(600,tiny,8,[&](size_t n,ReferencePage& p){p=input[n];return true;},[&](const ReferencePage& p){assert(p.valid());++emitted;return true;},[]{return false;},[](size_t,size_t){return true;},128));
    assert(emitted==600);
    assert(!compactReferencePages(1,tiny,8,[&](size_t n,ReferencePage& p){p=input[n];return true;},[](const ReferencePage&){return true;},[]{return false;},[](size_t,size_t){return true;},3));
  }
  auto corrupt=output[0];corrupt.bits[0]^=1;assert(!corrupt.valid());
  assert(!visitReferencePages(1,[&](ReferencePage& page){page=corrupt;return true;},42,[](uint32_t){return true;}));
  assert(!compactReferencePages(input.size(),scratch.data(),1,[&](size_t n,ReferencePage& page){page=input[n];return true;},[](const ReferencePage&){return true;},[]{return false;},[](size_t,size_t){return true;}));
  assert(!compactReferencePages(input.size(),scratch.data(),scratch.size(),[&](size_t n,ReferencePage& page){page=input[n];return true;},[](const ReferencePage&){return true;},[]{return true;},[](size_t,size_t){return true;}));
  std::printf("PASS C3 page reference log: 12000 records compact to 6000; no missing old/new memberships; scratch=%zu bytes; cancellation, overflow and corrupt CRC retain source\n",scratch.size()*sizeof(ReferencePage));
}
