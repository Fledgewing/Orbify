#pragma once
#include <cstdint>
#include <string>
struct String : std::string {
  using std::string::string;
  String(const std::string& value) : std::string(value) {}
  size_t length() const { return size(); }
};
