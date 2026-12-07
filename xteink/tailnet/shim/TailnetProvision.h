// SPDX-License-Identifier: MIT
#pragma once
#include <nvs.h>

// MicroLink copies config pointers, so these buffers live as long as its handle.
// Keep the runtime key for automatic re-registration, but erase provisioning
// after the first CONNECTED state. No diagnostics may inspect these buffers.
namespace tailnet_provision {
struct Config {
  char auth[256]{};
  char name[64]{};
  bool pending = false;
  void load() {
    nvs_handle_t h;
    auth[0] = name[0] = 0;
    pending = false;
    if (nvs_open("tailnet", NVS_READONLY, &h) != ESP_OK) return;
    size_t size = sizeof(auth);
    if (nvs_get_str(h, "auth_key", auth, &size) != ESP_OK) auth[0] = 0;
    size = sizeof(name);
    if (nvs_get_str(h, "device_name", name, &size) != ESP_OK) name[0] = 0;
    nvs_close(h);
    pending = auth[0] != 0;
  }
  const char* key() const { return auth[0] ? auth : nullptr; }
  const char* deviceName() const { return name[0] ? name : nullptr; }
  void connected() {
    if (!pending) return;
    nvs_handle_t h;
    if (nvs_open("tailnet", NVS_READWRITE, &h) != ESP_OK) return;
    const auto err = nvs_erase_key(h, "auth_key");
    if ((err == ESP_OK || err == ESP_ERR_NVS_NOT_FOUND) && nvs_commit(h) == ESP_OK) pending = false;
    nvs_close(h);
  }
};
}
