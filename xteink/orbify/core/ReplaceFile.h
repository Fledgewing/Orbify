// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <string>
namespace orbify::cache {
// The temporary is synced by its writer. Preserve the current file or its
// recovery backup until the new name is published; avoid redundant directory
// walks and removals when creating a new cache entry.
template<class StorageType>
bool replaceFile(StorageType& storage,const std::string& temporary,const std::string& path){
  const auto backup=path+".bak";
  bool current=storage.exists(path.c_str()),saved=storage.exists(backup.c_str());
  if(!current&&!saved)return storage.rename(temporary.c_str(),path.c_str());
  if(!current){
    if(!storage.rename(backup.c_str(),path.c_str()))return false;
    current=true;saved=false;
  }
  if(saved&&!storage.remove(backup.c_str()))return false;
  if(!storage.rename(path.c_str(),backup.c_str()))return false;
  if(!storage.rename(temporary.c_str(),path.c_str())){
    storage.rename(backup.c_str(),path.c_str());return false;
  }
  storage.remove(backup.c_str());return true;
}
}
