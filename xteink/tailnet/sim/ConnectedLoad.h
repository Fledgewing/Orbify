// SPDX-License-Identifier: MIT
#pragma once
#include <esp_heap_caps.h>
#include "../shim/TailnetPacketMemory.h"
#include <cstdlib>
#include <cstdio>
#include <cstring>

extern "C" void orbify_sim_catalog_transport_held(void);

// Host curl does not allocate lwIP/WireGuard buffers. Charge their measured
// aggregate envelope to the real packet allocation policy, not a success flag.
// The unmodified baseline fixture uses default/internal malloc at these sites.
class OrbifySimConnectedLoad {
  void* packet[6]{};
  void* retained[2]{};
  void* burst[2]{};
  bool active = false;
 public:
  bool good = true;
  OrbifySimConnectedLoad() {
    const char* spec = std::getenv("ORBIFY_SIM_CONNECTED_LOAD");
    if (!spec) return;
    // An explicit recorded heap already includes the connected tailnet. Do
    // not charge the older build-967 envelope or fragmentation a second time.
    if (!std::strcmp(spec,"measured") && std::getenv("ORBIFY_SIM_HEAP")) {
      std::fprintf(stderr,"SIMNETWORK measured connected heap (no duplicate charge)\n");
      return;
    }
    active = true;
    const bool worst = std::atoi(spec) != 0;
    // Software TCP window pbufs (MSS 1436 plus pbuf/IP/WG overhead), then
    // two UDP/DERP queue copies. Their size is below the 4 KiB default threshold.
    for (int n=0;n<(worst?4:3);++n) packet[n]=__wrap_mem_malloc(1536);
    for (int n=4;n<6;++n) packet[n]=tailnet_packet_malloc(1344);
    // Socket RX uses the same policy as the build-local NetworkClient copy.
    // HTTP/control nodes and DMA allowance stay internal. Worst
    // demand=12,464: the observed 17,060 -> 4,596 drop, charged against 16,936.
    retained[0]=tailnet_packet_malloc(1436);
    retained[1]=heap_caps_malloc(worst?2196:164,MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT);
    for (int n=0;n<6;++n) if(worst || n!=3) good=good&&packet[n];
    for (auto* p:retained) good=good&&p;
    orbify_sim_heap::networkMinimum.store(SIZE_MAX);
    orbify_sim_heap::networkBlock.store(worst?2292:4596);
    std::fprintf(stderr,"SIMNETWORK after handshake free=%zu largest=%zu\n",
        heap_caps_get_free_size(MALLOC_CAP_INTERNAL),heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
    // Keep an additional two DMA-sized blocks alive through the request.
    // No model credit for moving the stack or shrinking native Wi-Fi buffers.
    for (auto& p:burst) { p=heap_caps_malloc(2048,MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT);good=good&&p; }
    std::fprintf(stderr,"SIMNETWORK transfer floor free=%zu largest=%zu\n",
        heap_caps_get_free_size(MALLOC_CAP_INTERNAL),heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
  }
  ~OrbifySimConnectedLoad() {
    if(orbify_sim_heap::phaseFree.exchange(0))orbify_sim_heap::networkBlock.store(0);
    if (!active) return;
    std::fprintf(stderr,"SIMNETWORK observed minimum free=%zu\n",orbify_sim_heap::networkMinimum.load());
    for(auto* p:packet)heap_caps_free(p);
    for(auto* p:retained)heap_caps_free(p);
    for(auto* p:burst)heap_caps_free(p);
    orbify_sim_heap::networkBlock.store(0);
  }
};
