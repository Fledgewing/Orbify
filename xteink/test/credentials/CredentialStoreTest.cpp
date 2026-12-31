// SPDX-License-Identifier: GPL-3.0-or-later
#include <BookOrbitCredentialStore.h>
#include <ObfuscationUtils.h>
#include <cstdlib>
#include <iostream>
void check(bool ok, const char *name) {
  if (!ok) {
    std::cerr << "FAIL: " << name << '\n';
    std::exit(1);
  }
}
int main() {
  auto &store = BookOrbitCredentialStore::getInstance();
  JsonDocument doc;
  doc["username"] = "dummy-user";
  doc["serverUrl"] = "synthetic-origin";
  doc["password_obf"] = obfuscation::obfuscateToBase64("dummy-password");
  for (unsigned cycle = 0; cycle < 5; ++cycle) {
    check(store.fromJson(doc.as<JsonVariantConst>()), "store loads");
    const std::string editor = store.getPassword();
    check(editor == "dummy-password", "editor receives decoded value");
    store.setCredentials(store.getUsername(), editor);
    JsonDocument saved;
    store.toJson(saved);
    check(std::string(saved["password_obf"].as<const char *>()) ==
              doc["password_obf"].as<const char *>(),
          "save does not double encode");
    doc = saved;
  }
  const auto garbage = std::string("S2-") + char(0xff) + char(1) + "dummy";
  doc["password_obf"] = obfuscation::obfuscateToBase64(garbage);
  check(store.fromJson(doc.as<JsonVariantConst>()),
        "store can retain nonsecret fields");
  check(store.getPassword().empty(), "unreadable password leaves editor empty");
  check(!store.hasCredentials(), "unreadable password cannot authenticate");
  check(store.needsPasswordReentry(), "editor explains reentry");
  JsonDocument cleared;
  store.toJson(cleared);
  check(std::string(cleared["password_obf"].as<const char *>()).empty(),
        "resave removes corrupted value");
  store.setCredentials(store.getUsername(), "dummy-reentered");
  JsonDocument repaired;
  store.toJson(repaired);
  check(store.fromJson(repaired.as<JsonVariantConst>()),
        "reentered store loads");
  check(store.getPassword() == "dummy-reentered", "reentry repairs store");
  check(!store.needsPasswordReentry(), "reentry clears recovery wording");
  std::cout << "Credential store regression checks passed (values redacted)\n";
}
