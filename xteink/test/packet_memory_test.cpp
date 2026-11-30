// SPDX-License-Identifier: MIT
#include <esp_heap_caps.h>
#include <orbify_sim_wifi.h>
#include "../tailnet/shim/TailnetPacketMemory.h"
#include "../tailnet/sim/ConnectedLoad.h"
#include <cassert>
#include <cstdint>
#include <cstdio>
#include "SdkPacketAllocator.h"
#include "../orbify/core/HeapBudget.h"
int main() {
  orbify_sim_wifi::began();
  const auto internal=heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
  assert(internal==16936);
  assert(__wrap_mem_calloc(SIZE_MAX,2)==nullptr);
  if(!heap_caps_get_total_size(MALLOC_CAP_SPIRAM)) {
    assert(!tailnet_packet_malloc(128));
    assert(!__wrap_mem_malloc(128));
    assert(!__wrap_mem_calloc(8,16));
    assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==internal);
    return 0;
  }
  const auto external=heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
  {
    freeink::BookSyncPacketString request;
    const std::string path="/catalog";
    request.reserve(4096);request.append("GET ").append(path).append(" HTTP/1.1\r\n");
    assert(std::string(request.data(),request.size())=="GET /catalog HTTP/1.1\r\n");
    assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==internal);
    assert(heap_caps_get_free_size(MALLOC_CAP_SPIRAM)<external);
    freeink::BookSyncPacketString line("content-type: application/json");
    const auto colon=line.find(':');
    assert(std::string(line.data(),colon)=="content-type");
    assert(std::string(line.data()+colon+1,line.size()-colon-1)==" application/json");
  }
  assert(heap_caps_get_free_size(MALLOC_CAP_SPIRAM)==external);
  const auto requestedBefore=tailnet_packet_bytes();
  auto* zero=static_cast<unsigned char*>(__wrap_mem_calloc(8,16));assert(zero);
  for(size_t n=0;n<128;++n)assert(zero[n]==0);
  assert(heap_caps_get_free_size(MALLOC_CAP_SPIRAM)==external-128);
  assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==internal);
  heap_caps_free(zero);
  {
    OrbifySimConnectedLoad load;
    assert(load.good);
    const auto free=heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    assert(free==10644);
    assert(orbify_sim_heap::networkMinimum.load()==free);
    void* transient=heap_caps_malloc(1024,MALLOC_CAP_INTERNAL);assert(transient);
    heap_caps_free(transient);
    assert(orbify_sim_heap::networkMinimum.load()==free-1024); // 16,936 - 2,196 retained - 4,096 extra DMA reserve.
    assert(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL)==2292);
    assert(tailnet_packet_bytes()==requestedBefore+128+8832+1436);
    orbify_sim_heap::catalogStackCredit.store(orbify::heap::BULK_MEASURED_STACK-orbify::heap::bulkStackBytes(true));
    assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==free+2048);
    setenv("ORBIFY_SIM_HEAP","w0:16936/7156",1);
    assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==free); // exact fault schedules get no credit
    unsetenv("ORBIFY_SIM_HEAP");
    assert(orbify_sim_heap::networkMinimum.load()==free-1024); // credit cannot erase a previous trough
    orbify_sim_heap::catalogStackCredit.store(0);
    std::printf("connected policy: transfer floor=%zu reserve margin=%zu stack saving=2048\n",free,free-8192);
  }
  assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==internal);
  assert(heap_caps_get_free_size(MALLOC_CAP_SPIRAM)==external);
}
