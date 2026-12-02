// SPDX-License-Identifier: MIT
#pragma once
inline void vTaskDelete(void*) {}
inline int xTaskCreate(void (*fn)(void*), const char*, unsigned, void*, unsigned, void*) { fn(nullptr); return 1; }
