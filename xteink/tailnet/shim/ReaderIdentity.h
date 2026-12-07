// SPDX-License-Identifier: MIT
#pragma once
#include <stddef.h>
#ifndef SIMULATOR
#include <nvs.h>
#endif

// Optional emulator identity, independent of the eFuse MAC used to decode the
// signed-in account. Physical readers without provisioning keep their identity.
inline bool tailnet_reader_identity(char* out, size_t capacity) {
#ifdef SIMULATOR
  (void)out;
  (void)capacity;
  return false;
#else
  nvs_handle_t h;
  if (nvs_open("tailnet", NVS_READONLY, &h) != ESP_OK) return false;
  const bool ok = nvs_get_str(h, "reader_id", out, &capacity) == ESP_OK && out[0];
  nvs_close(h);
  return ok;
#endif
}
