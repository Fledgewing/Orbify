// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <cstddef>
#include <string>
namespace orbify::refresh {
inline std::string running(unsigned percent, uint32_t elapsedMs, unsigned advanced) {
  std::string text = "Full refresh · " + std::to_string(percent) + "%";
  if (percent < 100 && elapsedMs >= 5000 && advanced) {
    const uint64_t remainingMs = uint64_t(elapsedMs) * (100-percent) / advanced;
    const auto minutes = (remainingMs + 59999) / 60000;
    text += " · about " + std::to_string(minutes ? minutes : 1) + " min left";
  }
  return text;
}
inline std::string counts(std::size_t done, std::size_t total, std::size_t books) {
  return std::to_string(done) + " of " + std::to_string(total) + " lists · " + std::to_string(books) + " books saved";
}
}  // namespace orbify::refresh
