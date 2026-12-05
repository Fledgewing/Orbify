// SPDX-License-Identifier: GPL-3.0-or-later
#ifdef BOOKSYNC_DEVICE_TEST
#include "DeviceTest.h"
#include "RefreshRunner.h"
#include "RefreshAdmission.h"
#include "Wifi.h"
#include <Arduino.h>
#include <Logging.h>
#include <WiFi.h>
#include <esp_heap_caps.h>
#include <atomic>
#include <cstring>

namespace BookSyncDeviceTest {
namespace {
std::atomic<size_t> low{SIZE_MAX}, block{SIZE_MAX}, psram{SIZE_MAX};
std::atomic<bool> active{false};
char command[48]{};
size_t used = 0;
const char* scenario = nullptr;
uint32_t began = 0, sampled = 0;
unsigned phase = ~0u, percent = ~0u;
bool held = false;
void lower(std::atomic<size_t>& target, size_t value) {
  auto previous = target.load();
  while (previous > value && !target.compare_exchange_weak(previous, value)) {}
}
void sample() {
  // Lifetime minimum also catches short TLS/crypto peaks between sampler ticks.
  lower(low, heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
  lower(block, heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
  lower(psram, heap_caps_get_minimum_free_size(MALLOC_CAP_SPIRAM));
}
void sampler(void*) {
  for (;;) { if (active.load()) sample(); vTaskDelay(pdMS_TO_TICKS(10)); }
}
void finish(bool success, const char* reason) {
  sample();
  logSerial.printf("[TEST] RESULT scenario=%s status=%s reason=%s elapsedMs=%lu internalMin=%u internalLargest=%u psramMin=%u\n",
      scenario, success ? "PASS" : "FAIL", reason, (unsigned long)(millis()-began),
      (unsigned)low.load(), (unsigned)block.load(), (unsigned)psram.load());
  active.store(false);
  if (held) { OrbifyWifi::release(OrbifyWifi::Owner::BackgroundSync); held=false; }
  scenario = nullptr;
}
}
void poll() {
  static bool initialized = false;
  if (!initialized) {
    initialized = true;
    if (xTaskCreate(sampler, "device_test", 2048, nullptr, 1, nullptr) != pdPASS) return;
    logSerial.println("[TEST] READY");
  }
  // Bounded nonblocking USB input, no dynamic command buffer.
  for (unsigned n=0; n<48 && logSerial.available(); ++n) {
    const char c = logSerial.read();
    if (c == '\n') {
      command[used] = 0; used = 0;
      if (active.load()) continue;
      if (!strcmp(command,"test full-refresh")) scenario="full-refresh";
      else if (!strcmp(command,"test boot")) scenario="boot";
      else if (!strcmp(command,"test idle-wifi")) scenario="idle-wifi";
      else continue;
      began=millis(); sampled=0; phase=percent=~0u;
      low.store(SIZE_MAX);block.store(SIZE_MAX);psram.store(SIZE_MAX);active.store(true);sample();
      if (!strcmp(scenario,"full-refresh")) {
        OrbifyMirror::freshRequest();
        // USB automation acknowledges the preparation barrier without UI input.
        OrbifyRefreshAdmission::present();
      }
      if (!strcmp(scenario,"idle-wifi")) {
        OrbifyWifi::acquire(OrbifyWifi::Owner::BackgroundSync);held=true;
        if (!OrbifyWifi::connect("device-test", [](){return false;})) finish(false,"wifi");
      }
    } else if (c != '\r') {
      if (used+1 < sizeof(command)) command[used++]=c;
      else { used=0; command[0]=0; }
    }
  }
  if (!scenario) return;
  sample();
  const auto s = OrbifyMirror::snapshot();
  if (millis()-sampled >= 1000 || s.phase != phase || s.percent != percent) {
    sampled=millis();phase=s.phase;percent=s.percent;
    logSerial.printf("[TEST] SAMPLE phase=%u percent=%u internalMin=%u internalLargest=%u psramMin=%u\n",
        phase,percent,(unsigned)low.load(),(unsigned)block.load(),(unsigned)psram.load());
  }
  if (!strcmp(scenario,"boot")) finish(true,"ok");
  else if (!strcmp(scenario,"idle-wifi") && millis()-began>=60000) finish(WiFi.status()==WL_CONNECTED,"wifi");
  else if (!strcmp(scenario,"full-refresh") && s.finished) finish(s.complete,"refresh");
}
}
#endif
