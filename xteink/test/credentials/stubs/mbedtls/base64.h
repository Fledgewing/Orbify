#pragma once
#include <cstddef>
#include <cstring>
#define MBEDTLS_ERR_BASE64_BUFFER_TOO_SMALL -42
inline int mbedtls_base64_decode(unsigned char* out, size_t capacity, size_t* length,
                                 const unsigned char* in, size_t size) {
  constexpr char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  *length = 0;
  if (!size || size % 4) return -44;
  const size_t required = size / 4 * 3 - (in[size-1]=='=') - (in[size-2]=='=');
  if (!out || capacity < required) { *length = required; return -42; }
  for (size_t i = 0; i < size; i += 4) {
    unsigned value = 0, padding = 0;
    for (size_t j = 0; j < 4; ++j) {
      if (in[i+j]=='=') { ++padding; value <<= 6; }
      else {
        const char* p = std::strchr(alphabet, in[i+j]);
        if (!p || !in[i+j] || padding) return -44;
        value = (value << 6) | unsigned(p-alphabet);
      }
    }
    if (padding > 2 || (padding && i+4 != size)) return -44;
    for (unsigned j = 0; j < 3-padding; ++j) out[(*length)++] = value >> (16-8*j);
  }
  return 0;
}
