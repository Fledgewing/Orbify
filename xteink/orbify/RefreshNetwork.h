// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <atomic>
#include <cstdint>
namespace OrbifyRefreshNetwork {
enum class Failure : unsigned { None, Dns, Tls, Connect, Tunnel, Timeout, Auth, Response, Busy };
struct Context {
  std::atomic<bool> cancel{false};
  std::atomic<Failure> failure{Failure::None};
  std::atomic<uint32_t> requestAt{0};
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
void endRequest();
void fail(Failure value);
Failure failure();
const char* message(Failure value);
bool simulateFailure();
}
extern "C" bool booksync_http_cancelled();
extern "C" unsigned booksync_http_budget_ms();
extern "C" void booksync_http_failure(unsigned);
extern "C" void booksync_http_connected();
