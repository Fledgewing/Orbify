// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <array>
#include <string>
namespace orbify::bulk {
// Positive, bounded hints only. The caller clears on removal/remount/open
// failure and retries the real probe; unsuccessful probes are never cached.
template<size_t Count> class KnownDirectories {
  std::array<std::string,Count> paths{};size_t next=0;
 public:
  template<class Ensure> bool ensure(const std::string& path,Ensure probe){
    for(const auto& known:paths)if(known==path)return true;
    if(!probe(path))return false;
    if constexpr(Count){paths[next]=path;next=(next+1)%Count;}
    return true;
  }
  void clear(){for(auto& path:paths)path.clear();next=0;}
};
}
