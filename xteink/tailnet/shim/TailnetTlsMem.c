// mbedTLS allocations in PSRAM.
//
// The prebuilt framework has CONFIG_MBEDTLS_INTERNAL_MEM_ALLOC, so every
// mbedTLS buffer comes from internal RAM. MicroLink holds two TLS sessions
// (control server and relay), and with its task stacks that took the X4 Pro
// from ~180 KB of free internal RAM to ~33 KB, below what BookOrbit sync
// requires (it refused: "Insufficient heap for sync request"). The link wraps
// esp_mbedtls_mem_calloc (tailnet_build.py) to require PSRAM, including the
// small certificate/session nodes on the X4s. Boards
// without PSRAM use internal RAM, as before.
#include <esp_heap_caps.h>
#include <stddef.h>
#include <stdint.h>

void *__wrap_esp_mbedtls_mem_calloc(size_t n, size_t size) {
    if (size && n > SIZE_MAX / size) return NULL;
#if defined(BOARD_HAS_PSRAM)
    return heap_caps_calloc(n, size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
#else
    return heap_caps_calloc(n, size, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
#endif
}
