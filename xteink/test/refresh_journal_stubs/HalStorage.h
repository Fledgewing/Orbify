// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstring>
#include <cstdint>
#include <fcntl.h>
#include <map>
#include <memory>
#include <set>
#include <string>
struct HalFile {
  inline static size_t reads=0,opens=0,writes=0,syncs=0;
  std::shared_ptr<std::string> bytes;size_t at=0;
  explicit operator bool()const{return bool(bytes);}
  bool seekSet(size_t n){return seek(n);}
  bool seek(size_t n){if(!bytes||n>bytes->size())return false;at=n;return true;}
  size_t position()const{return at;}
  size_t fileSize()const{return bytes?bytes->size():0;}
  uint64_t fileSize64()const{return fileSize();}
  int read(void* out,size_t n){++reads;if(!bytes)return -1;n=std::min(n,bytes->size()-at);std::memcpy(out,bytes->data()+at,n);at+=n;return int(n);}
  int read(){unsigned char c;return read(&c,1)==1?c:-1;}
  size_t write(const void* p,size_t n){++writes;if(!bytes)return 0;if(at+n>bytes->size())bytes->resize(at+n);std::memcpy(bytes->data()+at,p,n);at+=n;return n;}
  bool sync(){++syncs;return bool(bytes);}
  void close(){bytes.reset();}
  HalFile openNextFile(){return {};}
  bool isDirectory()const{return false;}
  void getName(char* p,size_t n){if(n)*p=0;}
};
struct StorageStub {
  std::map<std::string,std::shared_ptr<std::string>> files;std::set<std::string> dirs;
  bool exists(const char* p){return files.count(p)||dirs.count(p);}
  bool mkdir(const char* p){dirs.insert(p);return true;}
  bool mkdir(const std::string& p){return mkdir(p.c_str());}
  bool rmdir(const char* p){dirs.erase(p);return true;}
  bool remove(const char* p){files.erase(p);return true;}
  bool rename(const char* a,const char* b){auto it=files.find(a);if(it==files.end())return false;files[b]=it->second;files.erase(it);return true;}
  HalFile open(const char* p,int flags=O_RDONLY){
    ++HalFile::opens;
    if((flags&O_CREAT)&&!files.count(p))files[p]=std::make_shared<std::string>();
    auto it=files.find(p);if(it==files.end())return {};
    if(flags&O_TRUNC)it->second->clear();
    HalFile f;f.bytes=it->second;if(flags&O_APPEND)f.at=f.bytes->size();return f;
  }
};
inline StorageStub Storage;
