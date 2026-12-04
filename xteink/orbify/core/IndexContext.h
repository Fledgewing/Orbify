// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <atomic>
namespace orbify::bulk {
struct IndexNode;
struct IndexContext {std::atomic<bool> failed{false};IndexNode* node=nullptr;};
#if defined(ARDUINO_ARCH_ESP32) && !defined(SIMULATOR)
extern "C" IndexContext* booksync_index_context();
#endif
inline IndexContext& indexContext(){
#if defined(ARDUINO_ARCH_ESP32) && !defined(SIMULATOR)
 return *booksync_index_context();
#else
 static thread_local IndexContext context;return context;
#endif
}
struct IndexFailure {operator bool()const{return indexContext().failed.load();}IndexFailure& operator=(bool value){indexContext().failed.store(value);return *this;}};
inline IndexFailure indexMemoryFailed;
}
