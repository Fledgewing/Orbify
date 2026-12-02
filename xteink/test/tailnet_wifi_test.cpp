// SPDX-License-Identifier: MIT
// Real Wi-Fi owner/policy and SavedWifiConnect; only SDK/radio/time are scripted.
#include <cassert>
#include <iostream>
#include <WiFi.h>
#include <Logging.h>
#include <Tailnet.h>
#include "../orbify/Wifi.h"
#include "network/SavedWifiConnect.h"

int main(int argc, char** argv) {
  assert(argc == 2);
  const std::string outcome = argv[1];
  {
    OrbifyWifi::Hold refresh(OrbifyWifi::Owner::Refresh);
    WiFi.associationMs = 1200;
    assert(OrbifyWifi::connect("refresh", +[] { return false; }));
    // GOT_IP starts tailnet admission before the refresh worker unwinds.
    OrbifyWifi::tailnetStarting();
  }
  const auto joinedAt = millis();
  bool microLinkRunning = true;
  unsigned stops = 0;
  const unsigned duration = outcome == "timeout" ? TAILNET_START_WAIT_MS :
                            outcome == "connected" ? 8000 : 5000;
  for (unsigned elapsed = 0; elapsed < duration; elapsed += 100) {
    nowMs = joinedAt + elapsed;
    // Repeated admission checks must neither lose nor extend the hold.
    OrbifyWifi::tailnetStarting();
    OrbifyWifi::tailnetTick();
    OrbifyWifi::tick(false);
    if (WiFi.getMode() == WIFI_OFF) { microLinkRunning = false; ++stops; }
    assert(WiFi.getMode() != WIFI_OFF);
    assert(microLinkRunning && stops == 0);
  }
  nowMs = joinedAt + duration;
  if (outcome == "connected" || outcome == "failed") OrbifyWifi::tailnetSettled();
  else if (outcome == "cancel" || outcome == "back") OrbifyWifi::cancelTailnetWait();
  else { assert(outcome == "timeout"); OrbifyWifi::tailnetTick(); }
  // A worker still waiting for admission cannot re-acquire after cancellation/timeout.
  OrbifyWifi::tailnetStarting();
  for (unsigned elapsed = 0; elapsed < 6000; elapsed += 1000) {
    nowMs = joinedAt + duration + elapsed;
    OrbifyWifi::tick(false);
  }
  assert(WiFi.getMode() == WIFI_OFF);
  assert(logs.find("Wi-Fi hold + tailnet") != std::string::npos);
  assert(logs.find("Wi-Fi hold - tailnet") != std::string::npos);
  // A new Wi-Fi session receives a fresh bounded hold.
  OrbifyWifi::tailnetWifiDown();
  OrbifyWifi::tailnetStarting();
  assert(logs.rfind("Wi-Fi hold + tailnet") > logs.find("Wi-Fi hold - tailnet"));
  OrbifyWifi::tailnetSettled();
  std::cout << "tailnet Wi-Fi hold: " << outcome << " passed\n";
}
