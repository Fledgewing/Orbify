// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "core/IndexContext.h"
#include <atomic>
#include <cstdint>
namespace OrbifyRefreshNetwork {
constexpr uint32_t CONNECT_MS=5000;
// Connected reads poll cancellation independently; allow a WireGuard path handover.
constexpr uint32_t READ_IDLE_MS=30000;
enum class Failure : unsigned { None, Dns, Tls, Connect, Tunnel, Timeout, Auth, Response, Busy, Memory };
struct Context {
  orbify::bulk::IndexContext indexes;
  std::atomic<bool> cancel{false},bufferWaiting{false},tunnelWaiting{false},tunnelStarted{false};
  std::atomic<Failure> failure{Failure::None};
  std::atomic<uint32_t> requestAt{0},tunnelAt{0};
};
class Scope {
  Context* context;
 public:
  explicit Scope(Context& value);
  ~Scope();
  Scope(const Scope&)=delete;
  Scope& operator=(const Scope&)=delete;
};
bool active();
bool stopped();
void beginRequest();
void bufferWait(bool waiting,uint32_t elapsed=0);
void endRequest();
void fail(Failure value);
Failure failure();
const char* message(Failure value);
bool simulateFailure();
void tunnelWait(bool waiting);
uint32_t tunnelStart(uint32_t startup,uint32_t now);
}
extern "C" bool booksync_http_cancelled();
extern "C" unsigned booksync_http_budget_ms();
extern "C" void booksync_http_failure(unsigned);
extern "C" void booksync_http_connected();
