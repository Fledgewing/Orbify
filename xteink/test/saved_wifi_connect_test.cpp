// SPDX-License-Identifier: MIT
// Compile the overlaid firmware source against a scripted radio and clock.
#include <cassert>
#include <iostream>
#include <Logging.h>
#include <WiFi.h>
#include <WifiCredentialStore.h>
#include <TailnetNetPhase.h>
#include <nvs.h>
#include "network/SavedWifiConnect.h"

bool stop() { return false; }
void reset() { WiFi = TestWifi{}; store = TestStore{}; nowMs = 0; logs.clear(); joinedCalls = 0; cached = true; }
int main() {
  reset();
  assert(SavedWifiConnect::connect(stop));
  assert(nowMs >= 3000 && WiFi.attempts == 1 && joinedCalls == 1);

  reset();
  // GOT_IP updates the SDK status and wakes the tailnet worker before the
  // catalog polls again. Wi-Fi teardown clears the tailnet admission flag.
  auto handoff = +[] { return WiFi.joining && millis()-WiFi.beganAt >= WiFi.associationMs; };
  assert(SavedWifiConnect::connect(handoff));
  assert(WiFi.status() == WL_CONNECTED && WiFi.attempts == 1 && joinedCalls == 1);
  assert(logs.find("Stopped joining") == std::string::npos);

  reset();
  // Also cover GOT_IP arriving during the stop callback, between radio polls.
  auto arriving = +[] { WiFi.associationMs = 0; return true; };
  assert(SavedWifiConnect::connect(arriving));
  assert(WiFi.status() == WL_CONNECTED && WiFi.attempts == 1 && joinedCalls == 1);

  reset(); WiFi.associationMs = 12000;
  assert(SavedWifiConnect::connect(stop));
  assert(nowMs >= 12000 && WiFi.attempts == 1);

  reset(); WiFi.stale = true;
  assert(SavedWifiConnect::connect(stop));
  assert(WiFi.attempts == 2 && WiFi.fullScans == 1 && !WiFi.pinned && joinedCalls == 1);
  assert(logs.find("Fast join failed; scanning all channels") != std::string::npos);

  reset(); cached = false; store.last.clear();
  assert(SavedWifiConnect::connect(stop));
  assert(WiFi.scans == 1 && WiFi.rawScanUp && joinedCalls == 1);
  assert(logs.find("Background scan found 3 raw networks") != std::string::npos);

  reset(); cached = false; WiFi.unavailable = "Saved";
  store.credentials.push_back({"Other", ""});
  assert(SavedWifiConnect::connect(stop));
  assert(WiFi.scans == 1 && WiFi.rawScanUp && WiFi.ssid == "Other");
  assert(logs.find("Background scan found 3 raw networks") != std::string::npos);

  reset(); cached = false; WiFi.unavailable = "Saved";
  assert(!SavedWifiConnect::connect(stop));
  assert(WiFi.scans == 1 && WiFi.rawScanUp);
  assert(logs.find("Background scan found 3 raw networks") != std::string::npos);
  assert(logs.find("0 other saved visible") != std::string::npos);

  reset();
  // A one-shot cancellation must never become a fallback scan when cleared.
  auto cancel = +[] { static bool sent=false; if(!sent && WiFi.joining && millis()-WiFi.beganAt >= 1150) {
    sent=true; return true; } return false; };
  assert(!SavedWifiConnect::connect(cancel));
  assert(WiFi.scans == 0 && WiFi.attempts == 1);
  std::cout << "saved Wi-Fi: slow join, GOT_IP handoff, 12s router, stale cache, live scan, cancellation passed\n";
}
