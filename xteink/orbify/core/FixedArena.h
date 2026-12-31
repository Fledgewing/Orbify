// SPDX-License-Identifier: MIT
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
namespace orbify::memory {
class FixedArena {
  struct alignas(std::max_align_t) Block {
    uint32_t size, used;
  };
  uint8_t *base = nullptr;
  size_t bytes = 0, live = 0, peak = 0;
  Block *at(size_t n) const { return reinterpret_cast<Block *>(base + n); }

public:
  void reset(void *data, size_t size) {
    const auto raw = reinterpret_cast<uintptr_t>(data),
               aligned =
                   (raw + alignof(Block) - 1) & ~uintptr_t(alignof(Block) - 1);
    const auto skip = aligned - raw;
    base = data ? reinterpret_cast<uint8_t *>(aligned) : nullptr;
    bytes = size >= skip ? (size - skip) & ~(alignof(Block) - 1) : 0;
    live = peak = 0;
    if (base && bytes >= sizeof(Block))
      *at(0) = {uint32_t(bytes), 0};
  }
  bool owns(const void *p) const {
    return base &&
           reinterpret_cast<uintptr_t>(p) >=
               reinterpret_cast<uintptr_t>(base) + sizeof(Block) &&
           reinterpret_cast<uintptr_t>(p) <
               reinterpret_cast<uintptr_t>(base) + bytes;
  }
  void *allocate(size_t n) {
    if (!n || !base || n > bytes)
      return nullptr;
    const auto need =
        (n + sizeof(Block) + alignof(Block) - 1) & ~(alignof(Block) - 1);
    Block *best = nullptr;
    for (size_t i = 0; i < bytes; i += at(i)->size)
      if (!at(i)->used && at(i)->size >= need &&
          (!best || at(i)->size < best->size))
        best = at(i);
    if (!best)
      return nullptr;
    if (best->size >= need + sizeof(Block) + alignof(Block)) {
      auto *next =
          reinterpret_cast<Block *>(reinterpret_cast<uint8_t *>(best) + need);
      *next = {uint32_t(best->size - need), 0};
      best->size = need;
    }
    best->used = 1;
    live += best->size;
    if (live > peak)
      peak = live;
    return reinterpret_cast<uint8_t *>(best) + sizeof(Block);
  }
  size_t size(const void *p) const {
    return owns(p) ? reinterpret_cast<const Block *>(
                         static_cast<const uint8_t *>(p) - sizeof(Block))
                             ->size -
                         sizeof(Block)
                   : 0;
  }
  void release(void *p) {
    if (!owns(p))
      return;
    auto *block =
        reinterpret_cast<Block *>(static_cast<uint8_t *>(p) - sizeof(Block));
    if (!block->used)
      return;
    block->used = 0;
    live -= block->size;
    for (size_t i = 0; i < bytes; i += at(i)->size)
      if (!at(i)->used)
        while (i + at(i)->size < bytes && !at(i + at(i)->size)->used)
          at(i)->size += at(i + at(i)->size)->size;
  }
  size_t inUse() const { return live; }
  size_t highWater() const { return peak; }
};
} // namespace orbify::memory
