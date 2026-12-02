// SPDX-License-Identifier: MIT
#pragma once
#include "Arduino.h"
#include <vector>
enum wl_status_t { WL_IDLE_STATUS, WL_NO_SSID_AVAIL, WL_SCAN_COMPLETED, WL_CONNECTED,
                   WL_CONNECT_FAILED, WL_CONNECTION_LOST, WL_DISCONNECTED };
constexpr int WIFI_OFF=0, WIFI_STA=1, WIFI_FAST_SCAN=0, WIFI_ALL_CHANNEL_SCAN=1;
constexpr int WIFI_CONNECT_AP_BY_SIGNAL=0, WIFI_SCAN_RUNNING=-1;
struct TestWifi {
  void (*beforeOff)() = nullptr;
  int modeValue = WIFI_OFF;
  unsigned long beganAt = 0, associationMs = 3000;
  bool joining = false, stale = false, pinned = false;
  std::string unavailable;
  int scanMethod = WIFI_FAST_SCAN;
  unsigned fullScans = 0;
  bool rawScanUp = false, scanRunning = false;
  unsigned attempts = 0, scans = 0, disconnects = 0;
  std::string ssid;
  std::vector<std::string> networks{"Saved", "Other", "Guest"};
  bool mode(int m) { if (m == WIFI_OFF && beforeOff) beforeOff(); modeValue = m; return true; }
  int getMode() { return modeValue; }
  void persistent(bool) {}
  bool disconnect(bool off=false, bool=false, unsigned long=100) {
    ++disconnects; joining = false;
    if(off) modeValue = WIFI_OFF;
    return true;
  }
  void setScanMethod(int value) { scanMethod = value; }
  void setSortMethod(int) {}
  void begin(const char* s, const char*, int channel=0, const uint8_t* =nullptr) {
    if (modeValue != WIFI_STA) return;
    joining = true; beganAt = millis(); pinned = channel != 0; ssid = s; ++attempts;
    if (!pinned && scanMethod == WIFI_ALL_CHANNEL_SCAN) ++fullScans;
  }
  wl_status_t status() {
    if (!joining) return WL_DISCONNECTED;
    if (ssid == unavailable || (stale && pinned)) return millis()-beganAt >= 1000 ? WL_NO_SSID_AVAIL : WL_IDLE_STATUS;
    return millis()-beganAt >= associationMs ? WL_CONNECTED : WL_IDLE_STATUS;
  }
  int RSSI(int=-1) { return -50; }
  int channel() { return 1; }
  const uint8_t* BSSID() { static uint8_t value[6] = {2,0,0,0,0,1}; return value; }
  void macAddress(uint8_t* out) { memset(out, 0, 6); }
  void setHostname(const char*) {}
  int scanNetworks(bool) { ++scans; rawScanUp = modeValue == WIFI_STA; scanRunning = true; return WIFI_SCAN_RUNNING; }
  int scanComplete() { if(scanRunning) { scanRunning = false; return WIFI_SCAN_RUNNING; }
    return rawScanUp ? static_cast<int>(networks.size()) : 0; }
  std::string SSID(int i) { return networks.at(i); }
  void scanDelete() {}
};
inline TestWifi WiFi;
