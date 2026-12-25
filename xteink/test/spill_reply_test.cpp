// SPDX-License-Identifier: GPL-3.0-or-later
#include "SpillReply.h"
#include <cassert>
#include <string>
#include <vector>
#include <cstdio>
int main(){
  assert(orbify::identityCopyFits(1000,32768+4096+1000,16384+4096+1000));
  assert(!orbify::identityCopyFits(1000,32768+4096+999,65536));
  assert(!orbify::identityCopyFits(1000,65536,16384+4096+999));
  assert(!orbify::identityCopyFits(1901,65536,65536));
  assert(!orbify::identityCopyFits(0,65536,65536));

 // A heap that previously skipped the optional window must still skip it.
 assert(orbify::bulkReplyCapacity(false,SIZE_MAX)==0);
 assert(orbify::bulkReplyCapacity(true,512*1024+2*1024*1024-1)==0);
 const auto capacity=orbify::bulkReplyCapacity(true,512*1024+2*1024*1024);
 assert(capacity==128*1024);
 assert((512*1024+2*1024*1024-capacity)>=2*1024*1024+384*1024);
 std::vector<uint8_t> memory(capacity);orbify::SpillReply reply;
 std::string payload(84301,'x'),disk;unsigned calls=0;
 auto write=[&](const uint8_t* p,size_t n){++calls;disk.append(reinterpret_cast<const char*>(p),n);return true;};
 reply.reset(memory.data(),memory.size());
 for(size_t i=0;i<payload.size();i+=2048)assert(reply.append(reinterpret_cast<const uint8_t*>(payload.data()+i),std::min<size_t>(2048,payload.size()-i),write));
 assert(reply.inMemory()&&reply.size()==payload.size()&&calls==0&&disk.empty());
 assert(std::string(reinterpret_cast<char*>(memory.data()),reply.size())==payload);
 payload.resize(2*memory.size()+37,'z');disk.clear();calls=0;reply.reset(memory.data(),memory.size());
 for(size_t i=0;i<payload.size();i+=3001)assert(reply.append(reinterpret_cast<const uint8_t*>(payload.data()+i),std::min<size_t>(3001,payload.size()-i),write));
 assert(!reply.inMemory()&&disk==payload&&calls>1);
 reply.reset(nullptr,0);disk.clear();calls=0;
 assert(reply.append(reinterpret_cast<const uint8_t*>(payload.data()),payload.size(),write));assert(!reply.inMemory()&&calls==1&&disk==payload);
 reply.reset(memory.data(),2);assert(reply.append(reinterpret_cast<const uint8_t*>("ab"),2,write));
 assert(!reply.append(reinterpret_cast<const uint8_t*>("c"),1,[](const uint8_t*,size_t){return false;}));
 reply.reset(memory.data(),memory.size());assert(reply.inMemory()&&reply.size()==0);
 assert(reply.append(nullptr,0,write));
 // The C3 loan uses one prepaid chunk, including exact-boundary and
 // overflowing transfers fragmented differently by the HTTP transport.
 for(size_t size:{size_t(0),size_t(1),size_t(1899),size_t(1900),size_t(1901),size_t(6201)}){
  payload.assign(size,'c');for(size_t chunk:{size_t(1),size_t(256),size_t(2048)}){
   disk.clear();calls=0;reply.reset(memory.data(),1900);
   for(size_t at=0;at<size;at+=chunk)assert(reply.append(reinterpret_cast<const uint8_t*>(payload.data()+at),std::min(chunk,size-at),write));
   assert(reply.inMemory()==(size<=1900));
   if(size<=1900){assert(calls==0&&disk.empty()&&reply.size()==size);assert(!size||!std::memcmp(memory.data(),payload.data(),size));}
   else assert(disk==payload);
  }
 }
 puts("bounded reply: 84301-byte response, zero SD writes; oversized spill exact; failed spill aborts; reset and empty chunks pass");
}
