// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <array>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>
#include <utility>

namespace orbify::bulk {
constexpr size_t CatalogReadHandleCount=32;
inline uint32_t readPathHash(const std::string& path){
  uint32_t value=2166136261u;for(unsigned char c:path)value=(value^c)*16777619u;return value;
}
// Caller serializes access and invalidates before replacing/removing a path.
// Keep only handles, not record contents or an unbounded path dictionary.
template<class File, size_t Count,class Equal=std::equal_to<std::string>> class ReadHandles:private Equal {
  static_assert(Count>0);
  struct Slot { File file;std::string path;uint32_t hash=0;uint64_t used=0; };
  std::array<Slot,Count> slots{};
  uint64_t clock=0;
  File* find(const std::string& path,uint32_t hash) {
    for(auto& slot:slots)if(slot.hash==hash&&static_cast<Equal&>(*this)(slot.path,path)&&slot.file){slot.used=++clock;return &slot.file;}
    return nullptr;
  }
public:
  explicit ReadHandles(Equal equal=Equal{}):Equal(std::move(equal)){}
  File* find(const std::string& path) {
    return find(path,readPathHash(path));
  }
  template<class Open> File* get(const std::string& path,Open open) {
    return get(path,open,[]{return true;});
  }
  template<class Open,class Admit> File* get(const std::string& path,Open open,Admit admit) {
    const auto hash=readPathHash(path);if(auto* file=find(path,hash))return file;
    Slot* victim=nullptr;Slot* empty=nullptr;
    for(auto& slot:slots){
      if(!slot.file){if(!empty)empty=&slot;}
      else if(!victim||slot.used<victim->used)victim=&slot;
    }
    // Denied growth reuses an existing handle; it never makes an otherwise
    // readable file fail just because the optional cache cannot grow.
    if(empty&&(!victim||admit()))victim=empty;
    victim->file.close();victim->path.clear();victim->hash=0;victim->used=0;
    if(!open(path,victim->file)){victim->file.close();return nullptr;}
    victim->path=path;victim->hash=hash;victim->used=++clock;return &victim->file;
  }
  void invalidate(const std::string& path) {
    const auto hash=readPathHash(path);
    for(auto& slot:slots)if(slot.hash==hash&&static_cast<Equal&>(*this)(slot.path,path)){slot.file.close();slot.path.clear();slot.hash=0;slot.used=0;}
  }
  void clear() {
    for(auto& slot:slots){slot.file.close();std::string{}.swap(slot.path);slot.hash=0;slot.used=0;}
    clock=0;
  }
};
}
