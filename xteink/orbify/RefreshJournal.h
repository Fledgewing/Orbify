// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <Arduino.h>
#include <HalStorage.h>

#include "core/RefreshPlan.h"
#include "core/BufferedReader.h"

namespace OrbifyMirror {
// Append-only queues on SD. Startup streams the journals to rebuild dedup
// markers after an interrupted append. No library-sized RAM allocation,
// including when resuming.
class RefreshJournal final : public orbify::mirror::Journal {
 public:
  explicit RefreshJournal(bool reset, bool (*cancelled)() = nullptr) {
    if (reset && Storage.exists(DIR)) {
      // Rename generations before the run; delete their markers later in short,
      // cancellable operations so SD reads and sleep preparation stay responsive.
      unsigned long generation = millis();
      std::string old;
      do {
        old = std::string(DIR) + ".old." + std::to_string(generation++);
      } while (Storage.exists(old.c_str()));
      if (!Storage.rename(DIR, old.c_str())) {
        ok = false;
        return;
      }
    }
    ok = Storage.exists(DIR) || Storage.mkdir(DIR);
    for (unsigned lane = 0; lane < 3 && ok; ++lane) {
      size_t offset = 0, next;
      orbify::mirror::Step step;
      int page,last;
      HalFile probe = Storage.open(path(lane).c_str());
      const size_t length = probe ? probe.fileSize() : 0;
      probe.close();
      while (offset < length && readRange(lane, offset, step, page,last,next)) {
        if (cancelled && cancelled()) {
          interrupted = true;
          return;
        }
        counts[lane]+=size_t(last-page)+1;
        if(last>page)markRange(lane,step,page,last);else mark(lane, step, page);
        offset = next;
      }
      if (offset != length) ok = false;
    }
  }
  bool append(unsigned lane, const orbify::mirror::Step& step, int page) override {
    if (!ok) return false;
    // Arguments are encoded queries with no newlines/tabs. A malformed row is
    // terminal, never retried into an infinite walk.
    if (step.arg.find_first_of("\r\n\t") != std::string::npos || step.arg.size() > 4096) return ok = false;
    const std::string row = std::to_string(static_cast<unsigned>(step.kind)) + "\t" + std::to_string(page) +
                            "\t" + step.arg + "\n";
    HalFile file = Storage.open(path(lane).c_str(), O_WRONLY | O_CREAT | O_APPEND);
    if (!file || file.write(row.data(), row.size()) != row.size() || !file.sync()) return ok = false;
    file.close();
    ++counts[lane];
    mark(lane, step, page);
    return ok;
  }
  bool read(unsigned lane, size_t offset, orbify::mirror::Step& step, int& page, size_t& next) override {
    int last;return readRange(lane,offset,step,page,last,next);
  }
  bool appendRange(unsigned lane,const orbify::mirror::Step& step,int first,int last)override{
    if(!ok||lane!=1||step.kind!=orbify::mirror::Kind::Books||first<1||last<first||
        step.arg.find_first_of("\r\n\t")!=std::string::npos||step.arg.size()>4096)return ok=false;
    // Installed single-page queues may end partway through a list. Retain
    // their complete prefix, and resume a compact range at the first gap.
    while(first<=last){
      const int saved=rangeEnd(lane,step,first);
      if(saved>=first){if(saved>=last)return true;first=saved+1;}
      else if(contains(lane,step,first))++first;else break;
    }
    if(first>last)return true;
    const auto row=std::to_string(unsigned(step.kind))+"\t"+std::to_string(first)+"\t"+step.arg+"\t"+std::to_string(last)+"\n";
    HalFile file=Storage.open(path(lane).c_str(),O_WRONLY|O_CREAT|O_APPEND);
    if(!file||file.write(row.data(),row.size())!=row.size()||!file.sync())return ok=false;
    file.close();counts[lane]+=size_t(last-first)+1;markRange(lane,step,first,last);return ok;
  }
  bool readRange(unsigned lane,size_t offset,orbify::mirror::Step& step,int& page,int& last,size_t& next)override{
    HalFile file = Storage.open(path(lane).c_str());
    if (!file || !file.seek(offset)) return ok = false;
    std::string row;
    int ch;size_t consumed=0;char buffer[256];orbify::BufferedReader<HalFile> reader(file,buffer,sizeof(buffer));
    while ((ch = reader.read()) >= 0 && ch != '\n' && row.size() < 4160){row+=static_cast<char>(ch);++consumed;}
    // The file handle can have read ahead into later jobs; the durable cursor
    // counts consumed bytes only, including this row's newline.
    next = offset+consumed+(ch>=0);
    file.close();
    const size_t first = row.find('\t'), second = row.find('\t', first + 1);
    if (ch != '\n' || first == std::string::npos || second == std::string::npos) return ok = false;
    const int kind = atoi(row.c_str());
    page = atoi(row.c_str() + first + 1);
    if (kind < 0 || kind > 3 || page < 1) return ok = false;
    const auto third=row.find('\t',second+1);last=page;
    if(third!=std::string::npos){
      if(lane!=1||kind!=int(orbify::mirror::Kind::Books))return ok=false;
      char* end=nullptr;const auto value=strtol(row.c_str()+third+1,&end,10);
      if(end==row.c_str()+third+1||*end||value<page||value>INT32_MAX)return ok=false;
      last=int(value);
    }
    step = {static_cast<orbify::mirror::Kind>(kind), row.substr(second + 1,third==std::string::npos?std::string::npos:third-second-1)};
    return true;
  }
  size_t count(unsigned lane) override { return counts[lane]; }
  bool contains(unsigned lane, const orbify::mirror::Step& step, int page) override {
    return Storage.exists(marker(lane, step, page).c_str());
  }
  bool good() const override { return ok; }
  bool wasInterrupted() const { return interrupted; }
  uint64_t bytes() const {
    uint64_t bytes = 0;
    for (unsigned lane = 0; lane < 3; ++lane) {
      HalFile file = Storage.open(path(lane).c_str());
      if (file) bytes += file.fileSize64();
    }
    return bytes;
  }

  static void cleanup(bool (*cancelled)()) {
    constexpr const char* parent = "/.crosspoint/orbify";
    HalFile dir = Storage.open(parent);
    while (HalFile file = dir.openNextFile()) {
      if (cancelled && cancelled()) return;
      char name[80]{};
      file.getName(name, sizeof(name));
      const bool directory = file.isDirectory();
      file.close();
      if (!directory || std::string(name).find("walk.old.") != 0) continue;
      const auto child = std::string(parent) + "/" + name;
      if (!removeTree(child.c_str(), cancelled)) return;
    }
  }

 private:
  int rangeEnd(unsigned lane,const orbify::mirror::Step& step,int first){
    HalFile file=Storage.open((marker(lane,step,first)+".range").c_str());if(!file)return 0;
    char text[16]{};const int n=file.read(text,sizeof(text)-1);if(n<=0)return 0;
    char* end=nullptr;const auto value=strtol(text,&end,10);
    return end!=text&&!*end&&value>=first&&value<=INT32_MAX?int(value):0;
  }
  void markRange(unsigned lane,const orbify::mirror::Step& step,int first,int last){
    if(rangeEnd(lane,step,first)==last)return;
    const auto name=marker(lane,step,first)+".range";
    Storage.mkdir(name.substr(0,name.find_last_of('/')).c_str());
    HalFile file=Storage.open(name.c_str(),O_WRONLY|O_CREAT|O_TRUNC);const auto text=std::to_string(last);
    if(!file||file.write(text.data(),text.size())!=text.size()||!file.sync())ok=false;
  }
  static bool removeTree(const char* path, bool (*cancelled)()) {
    HalFile dir = Storage.open(path);
    while (HalFile file = dir.openNextFile()) {
      if (cancelled && cancelled()) return false;
      char name[80]{};
      file.getName(name, sizeof(name));
      const bool directory = file.isDirectory();
      file.close();
      const auto child = std::string(path) + "/" + name;
      if (directory) {
        if (!removeTree(child.c_str(), cancelled)) return false;
      } else if (!Storage.remove(child.c_str()))
        return false;
      delay(1);
    }
    dir.close();
    return Storage.rmdir(path);
  }
  static constexpr const char* DIR = "/.crosspoint/orbify/walk";
  bool ok = true, interrupted = false;
  size_t counts[3]{};
  std::string path(unsigned lane) const { return std::string(DIR) + "/" + std::to_string(lane) + ".q"; }
  std::string marker(unsigned lane, const orbify::mirror::Step& step, int page) const {
    const std::string key = std::to_string(lane) + ":" + std::to_string(static_cast<unsigned>(step.kind)) +
                            ":" + std::to_string(page) + ":" + step.arg;
    uint64_t hash = 14695981039346656037ULL;
    for (unsigned char c : key) {
      hash ^= c;
      hash *= 1099511628211ULL;
    }
    char name[96];
    snprintf(name, sizeof(name), "%s/%02x/%016llx.seen", DIR, static_cast<unsigned>(hash >> 56),
             static_cast<unsigned long long>(hash));
    return name;
  }
  void mark(unsigned lane, const orbify::mirror::Step& step, int page) {
    const std::string name = marker(lane, step, page);
    if (Storage.exists(name.c_str())) return;
    Storage.mkdir(name.substr(0, name.find_last_of('/')).c_str());
    HalFile file = Storage.open(name.c_str(), O_WRONLY | O_CREAT);
    if (!file) ok = false;
  }
};
}  // namespace OrbifyMirror
