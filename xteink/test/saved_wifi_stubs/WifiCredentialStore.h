// SPDX-License-Identifier: MIT
#pragma once
#include <optional>
#include <string>
#include <vector>
struct WifiCredential { std::string ssid, password; };
struct TestStore {
  std::vector<WifiCredential> credentials{{"Saved", ""}};
  std::string last = "Saved";
  size_t getCredentialCount() { return credentials.size(); }
  std::string getLastConnectedSsid() { return last; }
  void setLastConnectedSsid(const std::string& ssid) { last = ssid; }
  std::optional<WifiCredential> findCredential(const std::string& ssid) {
    for (auto& c : credentials) if(c.ssid == ssid) return c;
    return {};
  }
  bool hasSavedCredential(const std::string& ssid) { return bool(findCredential(ssid)); }
};
inline TestStore store;
#define WIFI_STORE store
