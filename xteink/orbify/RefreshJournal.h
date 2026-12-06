// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <Arduino.h>
#include <HalStorage.h>
#include <cstdlib>
#include <memory>
#if !CROSSINK_TAILNET_TLS_PSRAM
#include "core/SmallCatalogIndex.h"
#endif

#include "core/RefreshPlan.h"
#include "core/BufferedReader.h"
#include "core/BufferedSink.h"

namespace OrbifyMirror {
// Append-only queues on SD. Startup streams the journals to rebuild dedup
// markers after an interrupted append. No library-sized RAM allocation,
// including when resuming.
class RefreshJournal final : public orbify::mirror::Journal {
 public:
  explicit RefreshJournal(bool reset, bool (*cancelled)() = nullptr,bool indexed=false) {
#if !CROSSINK_TAILNET_TLS_PSRAM
    compact=indexed;
#endif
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
#if !CROSSINK_TAILNET_TLS_PSRAM
    if(compact){
      seenFile=Storage.open((std::string(DIR)+"/seen-table").c_str(),O_RDWR|O_CREAT|O_TRUNC);
      if(!seenFile||!orbify::small::initialize(seenFile,"BSH1",0,SEEN_ROWS,orbify::small::SLOT,orbify::small::capacity(SEEN_ROWS),seenBuffer)){ok=false;return;}
      seen.reset(new orbify::small::Table<HalFile>(seenFile,seenBuffer,0,SEEN_ROWS));if(!seen->good()){ok=false;return;}batch=true;
    }
    std::vector<int64_t> detailIds;detailIds.reserve(100);
    for(unsigned bucket=0;bucket<16;++bucket)if(Storage.exists(detailBucket(bucket).c_str())&&!Storage.remove(detailBucket(bucket).c_str()))ok=false;
#endif
    for (unsigned lane = 0; lane < 3 && ok; ++lane) {
      size_t offset = 0, next;
      orbify::mirror::Step step;
      int page,last;
      HalFile probe = Storage.open(path(lane).c_str());
      const size_t length = probe ? probe.fileSize() : 0;
#if !CROSSINK_TAILNET_TLS_PSRAM
      laneBytes[lane]=length;
#endif
      probe.close();
      while (offset < length && readRow(lane, offset, step, page,last,next)) {
        if (cancelled && cancelled()) {
          interrupted = true;
          return;
        }
        counts[lane]+=size_t(last-page)+1;
        #if !CROSSINK_TAILNET_TLS_PSRAM
        if(last>page)markRange(lane,step,page,last);else
#endif
#if !CROSSINK_TAILNET_TLS_PSRAM
        if(lane==2&&step.kind==orbify::mirror::Kind::Detail&&!compact){
          const auto id=detailId(step);if(id<=0){ok=false;return;}detailIds.push_back(id);
          if(detailIds.size()==100){if(!indexDetails(detailIds)){ok=false;return;}detailIds.clear();}
        }else
#endif
        mark(lane, step, page);
        offset = next;
      }
#if !CROSSINK_TAILNET_TLS_PSRAM
      if(lane==2&&!detailIds.empty()&&!indexDetails(detailIds))ok=false;
#endif
      if (offset != length) ok = false;
    }
#if !CROSSINK_TAILNET_TLS_PSRAM
    batch=false;if(compact&&!seenFile.sync())ok=false;
#endif
  }
  bool append(unsigned lane, const orbify::mirror::Step& step, int page) override {
    if (!ok) return false;
#if !CROSSINK_TAILNET_TLS_PSRAM
    if(lane==2&&step.kind==orbify::mirror::Kind::Detail){const auto id=detailId(step);return page==1&&id>0?appendDetails({id}):ok=false;}
#endif
    // Arguments are encoded queries with no newlines/tabs. A malformed row is
    // terminal, never retried into an infinite walk.
    if (step.arg.find_first_of("\r\n\t") != std::string::npos || step.arg.size() > 4096) return ok = false;
    const std::string row = std::to_string(static_cast<unsigned>(step.kind)) + "\t" + std::to_string(page) +
                            "\t" + step.arg + "\n";
#if !CROSSINK_TAILNET_TLS_PSRAM
    invalidateReader(lane);
#endif
#if !CROSSINK_TAILNET_TLS_PSRAM
    if(compact){if(!queueWrite(lane,row))return ok=false;}
    else {
#endif
    HalFile file = Storage.open(path(lane).c_str(), O_WRONLY | O_CREAT | O_APPEND);
    if (!file || file.write(row.data(), row.size()) != row.size() || !file.sync()) return ok = false;
    file.close();
#if !CROSSINK_TAILNET_TLS_PSRAM
    }
#endif
    ++counts[lane];
#if !CROSSINK_TAILNET_TLS_PSRAM
    laneBytes[lane]+=row.size();
#endif
    mark(lane, step, page);
    return ok;
  }
  bool read(unsigned lane, size_t offset, orbify::mirror::Step& step, int& page, size_t& next) override {
    int last;return readRow(lane,offset,step,page,last,next);
  }
  #if !CROSSINK_TAILNET_TLS_PSRAM
  bool appendDetails(const std::vector<int64_t>& wanted)override{
    if(!ok||wanted.size()>100)return ok=false;
    if(compact){
      for(auto id:wanted){if(id<=0)return ok=false;const orbify::mirror::Step step{orbify::mirror::Kind::Detail,std::to_string(id)};
        if(contains(2,step,1))continue;if(!ok)return false;
        const auto row=std::string("3\t1\t")+step.arg+"\n";
        invalidateReader(2);if(!queueWrite(2,row))return ok=false;
        ++counts[2];laneBytes[2]+=row.size();mark(2,step,1);if(!ok)return false;
      }return true;
    }
    std::vector<int64_t> ids;ids.reserve(wanted.size());
    for(auto id:wanted){if(id<=0)return ok=false;if(std::find(ids.begin(),ids.end(),id)==ids.end())ids.push_back(id);}
    bool keep[100];std::fill(keep,keep+ids.size(),true);
    for(unsigned bucket=0;bucket<16;++bucket){
      if(std::none_of(ids.begin(),ids.end(),[&](auto id){return unsigned(id&15)==bucket;}))continue;
      HalFile file=Storage.open(detailBucket(bucket).c_str());
      if(!file){if(Storage.exists(detailBucket(bucket).c_str()))return ok=false;continue;}
      const size_t records=file.fileSize()/sizeof(int64_t);if(file.fileSize()%sizeof(int64_t))return ok=false;
      char buffer[256];orbify::BufferedReader<HalFile> input(file,buffer,sizeof(buffer));int64_t saved;
      for(size_t n=0;n<records;++n){
        if(input.readBytes(reinterpret_cast<char*>(&saved),sizeof(saved))!=sizeof(saved))return ok=false;
        for(size_t i=0;i<ids.size();++i)if(ids[i]==saved)keep[i]=false;
      }
    }
    std::vector<int64_t> fresh;fresh.reserve(ids.size());
    for(size_t n=0;n<ids.size();++n)if(keep[n])fresh.push_back(ids[n]);
    if(fresh.empty())return true;
    invalidateReader(2);
    HalFile file=Storage.open(path(2).c_str(),O_WRONLY|O_CREAT|O_APPEND);if(!file)return ok=false;
    uint8_t buffer[512];orbify::bulk::BufferedSink<HalFile> output(file,buffer,sizeof(buffer));
    size_t addedBytes=0;
    for(auto id:fresh){char row[32];const int size=snprintf(row,sizeof(row),"3\t1\t%lld\n",static_cast<long long>(id));
      if(size<=0||size>=int(sizeof(row))||output.write(reinterpret_cast<const uint8_t*>(row),size)!=size_t(size))return ok=false;
      addedBytes+=size_t(size);
    }
    if(!output.flush()||!file.sync())return ok=false;
    file.close();counts[2]+=fresh.size();laneBytes[2]+=addedBytes;
    if(!indexDetails(fresh))return ok=false;return true;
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
    invalidateReader(lane);
    if(compact){if(!queueWrite(lane,row))return ok=false;}
    else {HalFile file=Storage.open(path(lane).c_str(),O_WRONLY|O_CREAT|O_APPEND);
    if(!file||file.write(row.data(),row.size())!=row.size()||!file.sync())return ok=false;file.close();}
    laneBytes[lane]+=row.size();counts[lane]+=size_t(last-first)+1;markRange(lane,step,first,last);return ok;
  }
  bool readRange(unsigned lane,size_t offset,orbify::mirror::Step& step,int& page,int& last,size_t& next)override{
    return readRow(lane,offset,step,page,last,next);
  }
  #endif
  bool readRow(unsigned lane,size_t offset,orbify::mirror::Step& step,int& page,int& last,size_t& next){
#if !CROSSINK_TAILNET_TLS_PSRAM
    std::string row;int ch='\n';
    if(cachedRow&&lane==readerLane&&offset==cachedOffset){row.assign(rowCache);next=cachedNext;}
    else {
      if(!queueFile||readerLane!=lane){
        invalidateReader();queueFile=Storage.open(path(lane).c_str());readerLane=lane;readerAt=0;
      }
      if(!queueFile)return ok=false;
      if(readerAt!=offset){if(!queueFile.seek(offset))return ok=false;queueInput.invalidate();readerAt=offset;}
      size_t consumed=0;
      while((ch=queueInput.read())>=0&&ch!='\n'&&row.size()<4160){row+=static_cast<char>(ch);++consumed;}
      next=offset+consumed+(ch>=0);readerAt=next;
      cachedRow=ch=='\n'&&row.size()<sizeof(rowCache);cachedOffset=offset;cachedNext=next;
      if(cachedRow)std::memcpy(rowCache,row.c_str(),row.size()+1);
    }
#else
    HalFile file = Storage.open(path(lane).c_str());
    if (!file || !file.seek(offset)) return ok = false;
    std::string row;
    int ch;size_t consumed=0;char buffer[256];orbify::BufferedReader<HalFile> reader(file,buffer,sizeof(buffer));
    while ((ch = reader.read()) >= 0 && ch != '\n' && row.size() < 4160){row+=static_cast<char>(ch);++consumed;}
    // The file handle can have read ahead into later jobs; the durable cursor
    // counts consumed bytes only, including this row's newline.
    next = offset+consumed+(ch>=0);
    file.close();
#endif
    const size_t first = row.find('\t'), second = row.find('\t', first + 1);
    if (ch != '\n' || first == std::string::npos || second == std::string::npos) return ok = false;
    const int kind = atoi(row.c_str());
    page = atoi(row.c_str() + first + 1);
    if (kind < 0 || kind > 3 || page < 1) return ok = false;
    last=page;
#if !CROSSINK_TAILNET_TLS_PSRAM
    const auto third=row.find('\t',second+1);
    if(third!=std::string::npos){
      if(lane!=1||kind!=int(orbify::mirror::Kind::Books))return ok=false;
      char* end=nullptr;const auto value=strtol(row.c_str()+third+1,&end,10);
      if(end==row.c_str()+third+1||*end||value<page||value>INT32_MAX)return ok=false;
      last=int(value);
    }
    step = {static_cast<orbify::mirror::Kind>(kind), row.substr(second + 1,third==std::string::npos?std::string::npos:third-second-1)};
#else
    step={static_cast<orbify::mirror::Kind>(kind),row.substr(second+1)};
#endif
    return true;
  }
  size_t count(unsigned lane) override { return counts[lane]; }
  bool contains(unsigned lane, const orbify::mirror::Step& step, int page) override {
#if !CROSSINK_TAILNET_TLS_PSRAM
    if(lane==2&&step.kind==orbify::mirror::Kind::Detail&&!compact){
      const auto id=detailId(step);if(page!=1||id<=0)return false;
      HalFile file=Storage.open(detailBucket(unsigned(id&15)).c_str());if(!file)return false;
      const size_t records=file.fileSize()/sizeof(int64_t);
      if(file.fileSize()%sizeof(int64_t)){ok=false;return false;}
      char buffer[256];orbify::BufferedReader<HalFile> input(file,buffer,sizeof(buffer));int64_t saved;
      for(size_t n=0;n<records;++n){if(input.readBytes(reinterpret_cast<char*>(&saved),sizeof(saved))!=sizeof(saved)){ok=false;return false;}if(saved==id)return true;}
      return false;
    }
#endif
#if !CROSSINK_TAILNET_TLS_PSRAM
    if(compact){uint32_t saved;const auto found=seen->find(markerKey(lane,step,page),saved);if(found==orbify::small::Found::Failed)ok=false;return found==orbify::small::Found::Yes;}
#endif
    return Storage.exists(marker(lane, step, page).c_str());
  }
  bool good() const override { return ok; }
  bool wasInterrupted() const { return interrupted; }
  uint64_t bytes() const {
#if !CROSSINK_TAILNET_TLS_PSRAM
    const uint64_t bytes=laneBytes[0]+laneBytes[1]+laneBytes[2]+detailBytes+(compact?orbify::small::HEADER+uint64_t(orbify::small::capacity(SEEN_ROWS))*orbify::small::SLOT:0);
#else
    uint64_t bytes=0;
    for(unsigned lane=0;lane<3;++lane){HalFile file=Storage.open(path(lane).c_str());if(file)bytes+=file.fileSize64();}
#endif
    return bytes;
  }

#if !CROSSINK_TAILNET_TLS_PSRAM
  size_t length(unsigned lane) const {return lane<3?laneBytes[lane]:0;}
  void beginBatch(){batch=compact;}
  bool finishBatch(){const bool result=flushQueue()&&(!compact||seenFile.sync());batch=false;if(!result)ok=false;return result;}

#endif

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
#if !CROSSINK_TAILNET_TLS_PSRAM
  // One bounded read lease for the immutable queue prefix. Full owns this
  // journal; appends invalidate the handle before publishing a longer file.
  HalFile queueFile;char queueBuffer[256],rowCache[257]{};
  orbify::BufferedReader<HalFile> queueInput{queueFile,queueBuffer,sizeof(queueBuffer)};
  unsigned readerLane=3;size_t readerAt=0,cachedOffset=0,cachedNext=0;bool cachedRow=false;
  void invalidateReader(unsigned lane=3){if(lane!=3&&readerLane!=lane)return;
    queueFile.close();queueInput.invalidate();readerLane=3;readerAt=0;cachedRow=false;
  }

  static constexpr uint32_t SEEN_ROWS=32768;
  bool compact=false,batch=false;HalFile seenFile,writeFile;unsigned writeLane=3;
  uint8_t seenBuffer[512],writeBuffer[512];
  std::unique_ptr<orbify::small::Table<HalFile>> seen;
  orbify::bulk::BufferedSink<HalFile> writeSink{writeFile,writeBuffer,sizeof(writeBuffer)};
  bool flushQueue(){if(!writeFile)return true;const bool result=writeSink.flush()&&writeFile.sync();writeFile.close();writeLane=3;return result;}
  bool queueWrite(unsigned lane,const std::string& row){
    if(!writeFile||writeLane!=lane){if(!flushQueue())return false;writeFile=Storage.open(path(lane).c_str(),O_WRONLY|O_CREAT|O_APPEND);writeLane=lane;}
    if(!writeFile||writeSink.write(reinterpret_cast<const uint8_t*>(row.data()),row.size())!=row.size())return false;
    return batch||flushQueue();
  }
  static uint64_t markerKey(unsigned lane,const orbify::mirror::Step& step,int page){
    const std::string value=std::to_string(lane)+":"+std::to_string(unsigned(step.kind))+":"+std::to_string(page)+":"+step.arg;
    uint64_t hash=14695981039346656037ULL;for(uint8_t byte:value)hash=(hash^byte)*1099511628211ULL;return hash?hash:1;
  }
  bool remember(unsigned lane,const orbify::mirror::Step& step,int first,int last){
    uint32_t saved;const auto found=seen->find(markerKey(lane,step,first),saved,true,last);
    return found==orbify::small::Found::Yes&&(batch||seenFile.sync());
  }
  static int64_t detailId(const orbify::mirror::Step& step){
    char* end=nullptr;const auto id=strtoll(step.arg.c_str(),&end,10);return end!=step.arg.c_str()&&!*end&&id>0?id:0;
  }
  std::string detailBucket(unsigned bucket)const{return std::string(DIR)+"/details-"+std::to_string(bucket);}
  bool indexDetails(const std::vector<int64_t>& ids){
    std::vector<int64_t> group;group.reserve(ids.size());
    for(unsigned bucket=0;bucket<16;++bucket){
      group.clear();for(auto id:ids)if(unsigned(id&15)==bucket)group.push_back(id);if(group.empty())continue;
      HalFile file=Storage.open(detailBucket(bucket).c_str(),O_WRONLY|O_CREAT|O_APPEND);
      const auto bytes=group.size()*sizeof(int64_t);
      if(!file||file.write(group.data(),bytes)!=bytes||!file.sync())return false;
      detailBytes+=bytes;
    }return true;
  }
  int rangeEnd(unsigned lane,const orbify::mirror::Step& step,int first){
    if(compact){uint32_t saved;const auto found=seen->find(markerKey(lane,step,first),saved);if(found==orbify::small::Found::Failed)ok=false;return found==orbify::small::Found::Yes?int(saved):0;}
    HalFile file=Storage.open((marker(lane,step,first)+".range").c_str());if(!file)return 0;
    char text[16]{};const int n=file.read(text,sizeof(text)-1);if(n<=0)return 0;
    char* end=nullptr;const auto value=strtol(text,&end,10);
    return end!=text&&!*end&&value>=first&&value<=INT32_MAX?int(value):0;
  }
  void markRange(unsigned lane,const orbify::mirror::Step& step,int first,int last){
    if(rangeEnd(lane,step,first)==last)return;
    if(compact){if(!remember(lane,step,first,last))ok=false;return;}
    const auto name=marker(lane,step,first)+".range";
    Storage.mkdir(name.substr(0,name.find_last_of('/')).c_str());
    HalFile file=Storage.open(name.c_str(),O_WRONLY|O_CREAT|O_TRUNC);const auto text=std::to_string(last);
    if(!file||file.write(text.data(),text.size())!=text.size()||!file.sync())ok=false;
  }
 #endif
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
#if !CROSSINK_TAILNET_TLS_PSRAM
  uint64_t detailBytes=0,laneBytes[3]{};
#endif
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
#if !CROSSINK_TAILNET_TLS_PSRAM
    if(compact){if(!remember(lane,step,page,page))ok=false;return;}
#endif
    const std::string name = marker(lane, step, page);
    if (Storage.exists(name.c_str())) return;
    Storage.mkdir(name.substr(0, name.find_last_of('/')).c_str());
    HalFile file = Storage.open(name.c_str(), O_WRONLY | O_CREAT);
    if (!file) ok = false;
  }
};
}  // namespace OrbifyMirror
