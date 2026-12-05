#pragma once
#include <Arduino.h>
namespace base64 {
inline String encode(const uint8_t* bytes, size_t size) {
  constexpr char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  String out;
  for (size_t i = 0; i < size; i += 3) {
    const unsigned v = (unsigned(bytes[i]) << 16) | (i+1<size ? unsigned(bytes[i+1]) << 8 : 0) |
                       (i+2<size ? bytes[i+2] : 0);
    out += alphabet[(v >> 18) & 63]; out += alphabet[(v >> 12) & 63];
    out += i+1<size ? alphabet[(v >> 6) & 63] : '=';
    out += i+2<size ? alphabet[v & 63] : '=';
  }
  return out;
}
}
