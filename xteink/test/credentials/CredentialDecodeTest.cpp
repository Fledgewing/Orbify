// SPDX-License-Identifier: GPL-3.0-or-later
// Dummy values only. Assertions report case names, never credential material.
#include <ObfuscationUtils.h>
#include <base64.h>
#include <mbedtls/base64.h>

#include <cstdlib>
#include <iostream>

void check(bool ok, const char* name) {
  if (!ok) {
    std::cerr << "FAIL: " << name << '\n';
    std::exit(1);
  }
}
std::string load(const String& encoded, obfuscation::DecodeStatus& status, size_t limit = 128) {
  return obfuscation::deobfuscateFromBase64(encoded.c_str(), limit, &status);
}
int main() {
  using namespace obfuscation;
  DecodeStatus status;
  for (const auto& plain : {std::string("dummy-pass"), std::string(u8"dummy-密碼-🔑"), std::string("S2-dummy")}) {
    String disk = obfuscateToBase64(plain);
    for (int cycle = 0; cycle < 5; ++cycle) {
      const auto editor = load(disk, status);
      check(editor == plain && status == DecodeStatus::VALIDATED, "load edit save round trip");
      const auto next = obfuscateToBase64(editor);
      check(next == disk, "repeated saves preserve encoding");
      disk = next;
    }
  }
  std::string legacy = "dummy-legacy";
  xorTransform(legacy);
  const auto legacyDisk = base64::encode(reinterpret_cast<const uint8_t*>(legacy.data()), legacy.size());
  check(load(legacyDisk, status) == "dummy-legacy" && status == DecodeStatus::LEGACY, "text legacy import");
  const auto modern = obfuscateToBase64(load(legacyDisk, status));
  check(load(modern, status) == "dummy-legacy" && status == DecodeStatus::VALIDATED, "legacy resave");

  // A marker-damaged modern record is misclassified as LEGACY before the fix.
  auto disk = obfuscateToBase64("dummy-pass");
  size_t count = 0;
  std::string bytes(128, '\0');
  check(mbedtls_base64_decode(reinterpret_cast<unsigned char*>(bytes.data()), bytes.size(), &count,
                              reinterpret_cast<const unsigned char*>(disk.data()), disk.size()) == 0,
        "fixture decode");
  bytes.resize(count);
  bytes[0] ^= 0x10;
  bytes[1] ^= 0x62;
  bytes[2] ^= 0x7b;
  auto damaged = base64::encode(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size());
  check(load(damaged, status).empty() && status == DecodeStatus::INVALID, "damaged marker never enters editor");

  // Already resaved binary garbage has a valid outer checksum. It must also be rejected.
  const std::string garbage = std::string("S2-") + char(0xff) + char(0x01) + "dummy";
  const auto wrapped = obfuscateToBase64(garbage);
  check(load(wrapped, status).empty() && status == DecodeStatus::INVALID, "validated binary never enters editor");
  check(load(obfuscateToBase64(std::string("dummy\0tail", 10)), status).empty(), "embedded NUL rejected");
  for (const auto& bad : {std::string("\xc0\xaf"), std::string("\xed\xa0\x80"), std::string("\xf4\x90\x80\x80"),
                          std::string("\xe2\x82")}) {
    check(load(obfuscateToBase64(bad), status).empty(), "invalid UTF-8 rejected");
  }
  check(load(obfuscateToBase64("dummy-pass"), status, 3).empty() && status == DecodeStatus::TOO_LONG,
        "bounded decoding");
  std::cout << "Credential decode regression checks passed (values redacted)\n";
}
