// SPDX-License-Identifier: MIT
#pragma once
// Keep logs in memory: no credentials or connection data go to test output.
#include <cstdarg>
#include <string>
inline std::string logs;
inline void testLog(const char* format, ...) {
  char buffer[256]; va_list args; va_start(args, format);
  vsnprintf(buffer, sizeof(buffer), format, args); va_end(args);
  logs += buffer; logs += '\n';
}
#define LOG_INF(tag, ...) testLog(__VA_ARGS__)
#define LOG_ERR(tag, ...) testLog(__VA_ARGS__)
#define LOG_DBG(tag, ...) testLog(__VA_ARGS__)
