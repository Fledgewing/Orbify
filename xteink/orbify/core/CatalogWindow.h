// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstddef>
namespace orbify::catalog {
// Refreshed source pages and browser windows address the same sequence by
// absolute offset, including the bulk catalog's numeric ranks.
constexpr size_t FETCH_SIZE = 100;
#if defined(CROSSINK_TAILNET_TLS_PSRAM) && !CROSSINK_TAILNET_TLS_PSRAM
constexpr size_t BROWSE_SIZE=10;
#else
constexpr size_t BROWSE_SIZE=20;
#endif
struct Window {
  size_t offset, size;
  static Window page(size_t number, size_t size) {
    return {(std::max(size_t(1),number)-1)*size,size};
  }
  size_t end(size_t total) const {return offset>=total?total:offset+std::min(size,total-offset);}
};
}  // namespace orbify::catalog

#include <ArduinoJson.h>
#include <functional>
#include <string>
namespace orbify::catalog {
using PageReader = std::function<bool(const std::string&, JsonDocument&)>;
using SliceReader = std::function<bool(const std::string&,size_t,size_t,JsonDocument&)>;
bool readCachedSlice(const std::string& url,const SliceReader& read,JsonDocument& out);
bool readCachedWindow(const std::string& url, const PageReader& read, JsonDocument& out,
                      ArduinoJson::Allocator* allocator = nullptr);
}
