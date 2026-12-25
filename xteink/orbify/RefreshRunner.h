// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <CrossInkTailnetCuts.h>

#include <cstddef>
#include <cstdint>
#include <string>
namespace OrbifyMirror {
struct Snapshot {
  bool active = false, finished = false, paused = false, retryable = false, complete = false;
  unsigned percent = 0;
  uint32_t retryAt = 0, progressBegan = 0, completedAt = 0;
  unsigned progressStart = 0;
  size_t done = 0, total = 0, failures = 0;
  size_t books = 0;
  unsigned phase=0,etaMinutes=0;uint64_t stepDone=0,stepTotal=0;
  std::string result;
  bool terminalControls() const { return finished && (retryable || result == "Cancelled" || complete); }
  bool stopped() const { return finished && failures != 0; }
};
#if CROSSINK_TAILNET_ORBIFY_MIRROR
void bootBegin();
void bootComplete();
Snapshot snapshot();
void freshRequest();
// Explicit user intent for this boot; retains the existing generation/cursor.
void resumeRequested();
void cancel();
std::string statusLine();
std::string homeStatusLine();
void homeViewClosed();
// Returns true when the bulk worker owns this normal refresh (including recovery).
bool requestIncremental();
bool recoveryPending();
// Main-loop scheduling only: no network, parsing, scans, or waiting on the UI
// task.
void service();
// Tailnet worker: request quiescence without blocking its event loop.
bool prepareTailnetStart();
void releaseTailnetStart();
// A transport failure without an HTTP response may need a missing tailnet.
void catalogNetworkFailed();
// A bulk request received 401: retain its checkpoint, wait for explicit sign-in/retry.
void catalogAuthFailed();
// The catalog worker owns static storage-step labels. Deadline polling performs no SD IO.
bool beginCatalogStorage(const char* step);
void catalogStorageStep(const char* step);
void endCatalogStorage();
void statusViewOpened();
void statusViewClosed();
void abortConnecting();
bool keepsParkedNetwork();
void beforeRestart();
void stopForSleep();
void credentialsChanging();
bool busy();
void countCatalogRequest();
void catalogProgress(size_t done, size_t total, size_t books);
void catalogStep(unsigned phase,uint64_t done,uint64_t total);
bool cancelCatalogRequest();
bool catalogTask();
#else
inline void bootBegin() {}
inline void bootComplete() {}
inline void service() {}
inline bool prepareTailnetStart() { return true; }
inline void releaseTailnetStart() {}
inline void catalogNetworkFailed() {}
inline void beforeRestart() {}
inline void stopForSleep() {}
inline bool busy() { return false; }
#endif
}  // namespace OrbifyMirror
