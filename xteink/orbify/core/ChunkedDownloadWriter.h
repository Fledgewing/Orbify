// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace orbify {
// Coalesce transport fragments into sector-aligned checkpoints. Storage belongs
// to the caller (PSRAM on S3); an absent buffer preserves the low-heap C3 path.
// finish() must succeed before closing, retrying at the accepted offset, or
// validating/publishing the file. A failed checkpoint poisons this attempt.
class ChunkedDownloadWriter {
 public:
  static constexpr size_t CAPACITY = 32 * 1024;
  ChunkedDownloadWriter(uint8_t* buffer, size_t capacity) : buffer_(buffer), capacity_(capacity) {}
  void reset(size_t offset) { used_ = 0; offset_ = offset; failed_ = false; }
  template <class Write> bool append(const uint8_t* data, size_t length, Write&& write) {
    if (failed_) return false;
    if (!length) return true;
    if (!data) return false;
    if (!buffer_ || !capacity_) return checkpoint(data, length, write);
    while (length) {
      // A resumed prefix may end inside a sector. The first checkpoint ends on
      // the next capacity boundary, and every subsequent full chunk is aligned.
      const size_t target = capacity_ - offset_ % capacity_;
      const size_t count = std::min(length, target - used_);
      std::memcpy(buffer_ + used_, data, count);
      used_ += count; data += count; length -= count;
      if (used_ == target && !finish(write)) return false;
    }
    return true;
  }
  template <class Write> bool finish(Write&& write) {
    if (failed_) return false;
    if (!used_) return true;
    if (!checkpoint(buffer_, used_, write)) return false;
    used_ = 0;
    return true;
  }
 private:
  template <class Write> bool checkpoint(const uint8_t* data, size_t length, Write&& write) {
    if (!write(data, length)) { failed_ = true; return false; }
    offset_ += length;
    return true;
  }
  uint8_t* buffer_;
  size_t capacity_, used_ = 0, offset_ = 0;
  bool failed_ = false;
};
}  // namespace orbify
