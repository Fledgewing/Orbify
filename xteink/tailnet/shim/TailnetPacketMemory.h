// SPDX-License-Identifier: MIT
#pragma once
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
// CPU-owned tunnel and lwIP storage. Never used for Wi-Fi DMA or task stacks.
void* tailnet_packet_malloc(size_t size);
void tailnet_packet_free(void* ptr);
void* __wrap_mem_malloc(size_t size);
void* __wrap_mem_calloc(size_t count, size_t size);
// Cumulative successful software allocation bytes, not retained/live bytes.
size_t tailnet_packet_bytes(void);
void tailnet_packet_probe(const char* phase);

#ifdef __cplusplus
}
#endif
