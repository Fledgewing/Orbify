// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <cstring>
#include <initializer_list>
namespace orbify::cache {
inline bool externalBudgetPath(const char* path){
  if(!path)return false;
  for(const char* dir:{"/.crosspoint/bookorbit_home","/.crosspoint/orbify_sleep"}){
    const size_t n=std::strlen(dir);if(std::strncmp(path,dir,n)==0&&(path[n]=='/'||path[n]==0))return true;
  }return false;
}
// Caller serializes access. Store the revision from BEFORE the read: if a
// writer changes it during a scan, the next access necessarily scans again.
class RevisionSnapshot {
  bool known=false;uint32_t revision=0;uint64_t value=0;
 public:
  void reset(){known=false;}
  template<class Read> uint64_t get(uint32_t current,const Read& read){
    if(!known||revision!=current){value=read();revision=current;known=true;}
    return value;
  }
};
}
