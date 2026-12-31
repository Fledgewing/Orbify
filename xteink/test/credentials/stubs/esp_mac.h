#pragma once
#include <cstdint>
#include <cstring>
inline int esp_efuse_mac_get_default(uint8_t* out) {
  // Synthetic key chosen so a ciphertext CPV1 header starts S2-.
  constexpr uint8_t key[6]{0x10, 0x62, 0x7b, 0xf1, 0x80, 0xff};
  std::memcpy(out, key, 6);
  return 0;
}
