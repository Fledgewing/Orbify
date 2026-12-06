// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <array>
#include <cstddef>
#include <cstdint>
#include <string>

namespace orbify::bulk {
constexpr size_t CatalogReadHandleCount=4;
// Caller serializes access and invalidates before replacing/removing a path.
// Keep only handles, not record contents or an unbounded path dictionary.
template<class File, size_t Count> class ReadHandles {
  static_assert(Count>0);
  struct Slot { File file;std::string path;uint64_t used=0; };
  std::array<Slot,Count> slots{};
  uint64_t clock=0;
public:
  File* find(const std::string& path) {
    for(auto& slot:slots)if(slot.path==path&&slot.file){slot.used=++clock;return &slot.file;}
    return nullptr;
  }
  template<class Open> File* get(const std::string& path,Open open) {
    if(auto* file=find(path))return file;
    Slot* victim=&slots[0];
    for(auto& slot:slots){if(!slot.file){victim=&slot;break;}if(slot.used<victim->used)victim=&slot;}
    victim->file.close();victim->path.clear();victim->used=0;
    if(!open(path,victim->file)){victim->file.close();return nullptr;}
    victim->path=path;victim->used=++clock;return &victim->file;
  }
  void invalidate(const std::string& path) {
    for(auto& slot:slots)if(slot.path==path){slot.file.close();slot.path.clear();slot.used=0;}
  }
  void clear() {
    for(auto& slot:slots){slot.file.close();slot.path.clear();slot.used=0;}
    clock=0;
  }
};
}
