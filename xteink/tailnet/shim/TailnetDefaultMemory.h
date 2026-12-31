// SPDX-License-Identifier: MIT
#pragma once
#include <esp_heap_caps.h>
// Ordinary CPU-owned strings/work buffers below the framework's 4 KiB cutoff
// also compete with DMA and task stacks. The SDK keeps explicit INTERNAL/DMA
// allocations internal; only its default malloc/realloc preference changes.
static inline void tailnet_default_memory_init() {
#if defined(BOARD_HAS_PSRAM) && !defined(SIMULATOR)
  if (heap_caps_get_total_size(MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT))
    heap_caps_malloc_extmem_enable(512);
#endif
}
