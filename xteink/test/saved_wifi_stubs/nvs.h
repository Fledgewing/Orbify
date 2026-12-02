// SPDX-License-Identifier: MIT
#pragma once
#include <cstring>
#include <cstdint>
using nvs_handle_t = int;
#define NVS_READONLY 0
#define NVS_READWRITE 1
inline bool cached = true;
inline int nvs_open(const char*, int, nvs_handle_t* h) { *h = 1; return 0; }
inline int nvs_get_blob(nvs_handle_t, const char*, void* out, size_t* size) {
  if (!cached) return 1;
  uint8_t cache[7] = {6, 2, 0, 0, 0, 0, 1};
  memcpy(out, cache, *size); return 0;
}
inline void nvs_close(nvs_handle_t) {}
inline int nvs_set_blob(nvs_handle_t, const char*, const void*, size_t) { return 0; }
inline int nvs_commit(nvs_handle_t) { return 0; }
