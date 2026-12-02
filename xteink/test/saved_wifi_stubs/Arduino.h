// SPDX-License-Identifier: MIT
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
inline unsigned long nowMs = 0;
inline unsigned long millis() { return nowMs; }
inline void delay(unsigned long ms) { nowMs += ms; }
inline size_t strlcpy(char* out, const char* in, size_t n) {
  const auto len = strlen(in);
  if (n) { const auto count = len < n - 1 ? len : n - 1; memcpy(out, in, count); out[count] = 0; }
  return len;
}
struct Esp { unsigned getFreeHeap() { return 120000; } unsigned getMaxAllocHeap() { return 60000; } };
inline Esp ESP;
