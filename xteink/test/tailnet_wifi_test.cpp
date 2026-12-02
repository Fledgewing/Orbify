// SPDX-License-Identifier: MIT
// Real Wi-Fi owner/policy and SavedWifiConnect; only SDK/radio/time are scripted.
#include <cassert>
#include <iostream>
#include <future>
#include <thread>
#include <WiFi.h>
#include <Logging.h>
#include <Tailnet.h>
#include "../orbify/Wifi.h"
#include "network/SavedWifiConnect.h"

bool microLinkRunning = false;
unsigned stops = 0;
void stopMicroLink() {
  // esp_wifi_stop waits for the tailnet worker while offTask owns the radio
  // mutex. Its Wi-Fi-down bookkeeping must not block that worker.
  std::promise<void> done;
  auto completed = done.get_future();
  std::thread worker([&done] { OrbifyWifi::tailnetWifiDown(); done.set_value(); });
  assert(completed.wait_for(std::chrono::seconds(1)) == std::future_status::ready);
  worker.join();
  microLinkRunning = false;
  ++stops;
}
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
  microLinkRunning = true;
  WiFi.beforeOff = stopMicroLink;
  const unsigned duration = outcome == "timeout" ? TAILNET_START_WAIT_MS :
                            outcome == "connected" ? 8000 : 5000;
  for (unsigned elapsed = 0; elapsed < duration; elapsed += 100) {
    nowMs = joinedAt + elapsed;
    // Repeated admission checks must neither lose nor extend the hold.
    OrbifyWifi::tailnetStarting();
    OrbifyWifi::tailnetTick();
    OrbifyWifi::tick(false);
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
  assert(!microLinkRunning && stops == 1);
  assert(logs.find("Wi-Fi hold + tailnet") != std::string::npos);
  assert(logs.find("Wi-Fi hold - tailnet") != std::string::npos);
  // A new Wi-Fi session receives a fresh bounded hold.
  OrbifyWifi::tailnetWifiDown();
  OrbifyWifi::tailnetStarting();
  assert(logs.rfind("Wi-Fi hold + tailnet") > logs.find("Wi-Fi hold - tailnet"));
  OrbifyWifi::tailnetSettled();
  std::cout << "tailnet Wi-Fi hold: " << outcome << " passed\n";
}
