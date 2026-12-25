#pragma once
#include <Arduino.h>
// Hashing is outside the storage/edit tests; never manufacture a usable
// credential.
struct MD5Builder {
  void begin() {}
  void add(const char *) {}
  void calculate() {}
  String toString() { return ""; }
};
