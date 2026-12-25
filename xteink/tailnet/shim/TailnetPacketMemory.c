// SPDX-License-Identifier: MIT
#include "TailnetPacketMemory.h"
#include <esp_heap_caps.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifndef SIMULATOR
#include "Tailnet.h"
#endif
#ifdef SIMULATOR
#ifdef __cplusplus
extern "C" {
#endif
__attribute__((weak)) void orbify_sim_post_tls_heap(void) {}
#ifdef __cplusplus
}
#endif
#endif
static size_t requestedBytes;
static void* record(void* p,size_t size) {
  if(p)__atomic_fetch_add(&requestedBytes,size,__ATOMIC_RELAXED);
  return p;
}
size_t tailnet_packet_bytes(void) { return __atomic_load_n(&requestedBytes,__ATOMIC_RELAXED); }
void tailnet_packet_probe(const char* phase) {
#ifdef SIMULATOR
  if(!strcmp(phase,"after TLS") && orbify_sim_post_tls_heap)orbify_sim_post_tls_heap();
#endif
#if defined(BOARD_HAS_PSRAM) && !defined(SIMULATOR)
  tailnet_log_emit("I tailnet memory: %s internal=%u largest=%u software PSRAM requested=%u\n",
      phase,(unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT),
      (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT),
      (unsigned)tailnet_packet_bytes());
#else
  (void)phase;
#endif
}

// Equivalent storage domain to ESP-IDF's CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP,
// but strict: exhausted external RAM must not consume the Wi-Fi/DMA reserve.
// mem_free/mem_trim remain the framework's free/no-op trim, which accept these
// unmodified heap pointers. No prefix, ownership table or alternate free ABI.
void* tailnet_packet_malloc(size_t size) {
#if defined(BOARD_HAS_PSRAM)
  return record(heap_caps_malloc(size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT),size);
#elif defined(SIMULATOR)
  return heap_caps_malloc(size, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
#else
  return malloc(size);
#endif
}
void tailnet_packet_free(void* ptr) { heap_caps_free(ptr); }
void* __wrap_mem_malloc(size_t size) { return tailnet_packet_malloc(size); }
void* __wrap_mem_calloc(size_t count, size_t size) {
  if (size && count > SIZE_MAX / size) return NULL;
#if defined(BOARD_HAS_PSRAM)
  void* p=tailnet_packet_malloc(count*size);
  if(p)memset(p,0,count*size);
  return p;
#else
  return calloc(count, size);
#endif
}
