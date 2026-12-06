// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <array>
#include <cstdio>

#include "Mirror.h"

namespace orbify::mirror {
// SD-backed append journals, never a vector of a library's pages/books. The
// backend reads one bounded record at a time and durably appends before
// remembering its identity.
struct Journal {
  virtual ~Journal() = default;
  virtual bool append(unsigned lane, const Step& step, int page) = 0;
#if !CROSSINK_TAILNET_TLS_PSRAM
  virtual bool appendDetails(const std::vector<int64_t>& ids){
    for(auto id:ids){Step step{Kind::Detail,std::to_string(id)};if(!contains(2,step,1)&&!append(2,step,1))return false;}
    return true;
  }
  virtual bool appendRange(unsigned lane,const Step& step,int first,int last){
    for(int page=first;page<=last;++page)if(!contains(lane,step,page)&&!append(lane,step,page))return false;
    return true;
  }
#endif
  virtual bool read(unsigned lane, size_t offset, Step& step, int& page, size_t& next) = 0;
#if !CROSSINK_TAILNET_TLS_PSRAM
  virtual bool readRange(unsigned lane,size_t offset,Step& step,int& page,int& last,size_t& next){
    const bool ok=read(lane,offset,step,page,next);last=page;return ok;
  }
#endif
  virtual size_t count(unsigned lane) = 0;
  virtual bool contains(unsigned lane, const Step& step, int page) = 0;
  virtual bool good() const = 0;
};
// Discovery: root, every facet page, first page of every linked list. Then all
// remaining book pages, then deduplicated details. The all-books header
// supplies the detail count before the denominator is sealed; data pages can
// enqueue ids without changing it.
class RefreshPlan {
 public:
  explicit RefreshPlan(Journal& journal) : journal(journal) {}
  bool add(Kind kind, const std::string& arg, int page = 1, bool dataPage = false) {
    const unsigned lane = kind == Kind::Detail ? 2 : dataPage ? 1 : 0;
    if (fixedTotal && lane != 2) return false;
    const Step step{kind, arg};
    if (journal.contains(lane, step, page)) return false;
    return journal.append(lane, step, page);
  }
#if CROSSINK_TAILNET_TLS_PSRAM
  bool next(Step& step, int& page) {
    for (lane = 0; lane < 3; ++lane) {
      if (done[lane] < journal.count(lane)) return journal.read(lane, offsets[lane], step, page, nextOffset);
    }
    return false;
  }
#else
  bool next(Step& step, int& page) {
    for (lane = 0; lane < 3; ++lane) {
      if (done[lane] < journal.count(lane)) {
#if !CROSSINK_TAILNET_TLS_PSRAM
        if(!journal.readRange(lane,offsets[lane],step,page,lastPage,nextOffset))return false;
#else
        if(!journal.read(lane,offsets[lane],step,page,nextOffset))return false;lastPage=page;
#endif
        if(lane==1&&rangePage){if(rangePage<page||rangePage>lastPage)return false;page=rangePage;}
        currentPage=page;return true;
      }
    }
    return false;
  }
#endif
#if !CROSSINK_TAILNET_TLS_PSRAM
  bool addDetails(const std::vector<int64_t>& ids){return journal.appendDetails(ids);}
#endif
  bool addPages(const std::string& arg,int first,int last){
    const Step step{Kind::Books,arg};
    if(fixedTotal||first<1||last<first)return false;
#if !CROSSINK_TAILNET_TLS_PSRAM
    return journal.appendRange(1,step,first,last);
#else
    for(int page=first;page<=last;++page)if(!journal.contains(1,step,page)&&!journal.append(1,step,page))return false;
    return true;
#endif
  }
#if CROSSINK_TAILNET_TLS_PSRAM
  void advance(bool failed = false) {
    offsets[lane] = nextOffset;
    ++done[lane];
    failures += failed;
    if (!fixedTotal && done[0] == journal.count(0))
      fixedTotal = journal.count(0) + journal.count(1) + std::max(expectedDetails, journal.count(2));
    shown = std::max(shown, percent());
  }
#else
  void advance(bool failed = false) {
    if(lane==1&&currentPage<lastPage)rangePage=currentPage+1;
    else {offsets[lane]=nextOffset;if(lane==1)rangePage=0;}
    ++done[lane];
    failures += failed;
    if (!fixedTotal && done[0] == journal.count(0))
      fixedTotal = journal.count(0) + journal.count(1) + std::max(expectedDetails, journal.count(2));
    shown = std::max(shown, percent());
  }
#endif
  void expectDetails(size_t count) { expectedDetails = std::max(expectedDetails, count); }
  void expectDiscovery(size_t count){
#if !CROSSINK_TAILNET_TLS_PSRAM
    discoveryExpected=std::max(discoveryExpected,count);
#endif
  }
  size_t total() const {
    if (fixedTotal) return fixedTotal;
    return journal.count(0) + journal.count(1) + std::max(expectedDetails, journal.count(2));
  }
  size_t doneCount() const { return done[0] + done[1] + done[2]; }
  size_t errors() const {
    const size_t details = journal.count(2);
    const size_t missing =
        finished() ? (expectedDetails > details ? expectedDetails - details : details - expectedDetails) : 0;
    return failures + missing;
  }
  size_t savedCount() const { return doneCount() - failures; }
  size_t bookCount() const { return expectedDetails; }
  size_t detailsSaved() const { return done[2]; }
  size_t listsSaved() const { return done[0]+done[1]; }
  size_t listCount() { return journal.count(0)+journal.count(1); }
  bool enumerated() const { return done[0] == journal.count(0); }
  size_t discoveryDone()const{return done[0];}
  size_t discoveryCount(){
#if CROSSINK_TAILNET_TLS_PSRAM
    return journal.count(0);
#else
    return std::max(discoveryExpected,journal.count(0));
#endif
  }
  bool finished() const {
    return done[0] == journal.count(0) && done[1] == journal.count(1) && done[2] == journal.count(2);
  }
#if CROSSINK_TAILNET_TLS_PSRAM
  unsigned percent() const {
    // During enumeration 0%; once discovery ends the denominator is fixed.
    // Retain the displayed high-water mark across reset, including a library
    // changing during a run.
    if (done[0] < journal.count(0)) return shown;
    if (finished() && journal.good()) return 100;
    return std::max(shown,
                    static_cast<unsigned>(std::min<size_t>(99, total() ? doneCount() * 100 / total() : 0)));
  }
#else
  unsigned scaledPercent(unsigned span) const {
    if(done[0]<journal.count(0))return shown*span/100;
    if(finished()&&journal.good()&&errors()==0)return span;
    const uint64_t work=uint64_t(done[0]+done[1])*60+uint64_t(done[2])*20+journal.count(2);
    const uint64_t all=uint64_t(journal.count(0)+journal.count(1))*60+uint64_t(std::max(expectedDetails,journal.count(2)))*21;
    return std::max(shown*span/100,static_cast<unsigned>(all?std::min<uint64_t>(span-1,work*span/all):0));
  }
  unsigned percent()const{return scaledPercent(100);}
#endif
#if CROSSINK_TAILNET_TLS_PSRAM
  std::string checkpoint() const {
    char text[256];
    std::snprintf(text, sizeof(text), "W9 1\n%zu %zu %zu %zu %zu %zu %zu %zu %u %zu\n", offsets[0],
                  offsets[1], offsets[2], done[0], done[1], done[2], expectedDetails, failures, percent(),
                  fixedTotal);
    return text;
  }
  bool restore(const std::string& text) {
    if (std::sscanf(text.c_str(), "W9 1\n%zu %zu %zu %zu %zu %zu %zu %zu %u %zu", &offsets[0], &offsets[1],
                    &offsets[2], &done[0], &done[1], &done[2], &expectedDetails, &failures, &shown,
                    &fixedTotal) < 9)
      return false;
    return shown <= 100 && done[0] <= journal.count(0) && done[1] <= journal.count(1) &&
           done[2] <= journal.count(2);
  }
#else
  std::string checkpoint() const {
    char text[256];
    std::snprintf(text, sizeof(text), "W9 2\n%zu %zu %zu %zu %zu %zu %zu %zu %u %zu %d %zu\n", offsets[0],
                  offsets[1], offsets[2], done[0], done[1], done[2], expectedDetails, failures, percent(),
                  fixedTotal,rangePage,discoveryExpected);
    return text;
  }
  bool restore(const std::string& text) {
    if(text.compare(0,5,"W9 1\n")!=0&&text.compare(0,5,"W9 2\n")!=0)return false;
    rangePage=0;discoveryExpected=0;
    const int fields=std::sscanf(text.c_str()+5, "%zu %zu %zu %zu %zu %zu %zu %zu %u %zu %d %zu", &offsets[0], &offsets[1],
                    &offsets[2], &done[0], &done[1], &done[2], &expectedDetails, &failures, &shown,
                    &fixedTotal,&rangePage,&discoveryExpected);
    if(fields < (text[3]=='2'?12:9))
      return false;
    return shown <= 100 && rangePage>=0 && done[0] <= journal.count(0) && done[1] <= journal.count(1) &&
           done[2] <= journal.count(2);
  }
#endif

 private:
  Journal& journal;
  std::array<size_t, 3> offsets{}, done{};
  size_t expectedDetails = 0, failures = 0, nextOffset = 0, fixedTotal = 0;
#if !CROSSINK_TAILNET_TLS_PSRAM
  size_t discoveryExpected=0;
#endif
  unsigned lane = 0, shown = 0;
#if !CROSSINK_TAILNET_TLS_PSRAM
  int rangePage=0,currentPage=0,lastPage=0;
#endif
};
// Cache replies and queue appends are durable independently. A failed run can
// replay a short prefix instead of rewriting its cursor after every request.
inline bool detailQueueFits(size_t free,size_t block,bool fragmented=false){return free>=(fragmented?8192u:32768u)+4096&&block>=(fragmented?1024u:16384u)+(fragmented?0u:4096u);}
struct JournalCheckpointCadence {
  // One RTOS tick yields to the UI/idle tasks. A fixed 10 ms pause per reply
  // adds almost three idle minutes to a 17,011-request Full refresh.
  static constexpr unsigned pauseMs=1;
  size_t saved=0;uint32_t at=0;
  bool due(size_t done,bool finished,uint32_t now)const {
    return done==1||finished||done-saved>=16||uint32_t(now-at)>=5000;
  }
  void committed(size_t done,uint32_t now){saved=done;at=now;}
};
// uint64_t is required: the shared schema includes 10 GB and unlimited (0).
constexpr uint64_t SD_MARGIN = 16ULL * 1024 * 1024;
enum class Stop : uint8_t { None, StorageLimit, SdFull, Io };
inline Stop budget(uint64_t used, uint64_t replacing, uint64_t incoming, uint64_t limit, uint64_t free) {
  if (free < SD_MARGIN || incoming > free - SD_MARGIN) return Stop::SdFull;
  if (limit &&
      (used - std::min(used, replacing) > limit || incoming > limit - (used - std::min(used, replacing))))
    return Stop::StorageLimit;
  return Stop::None;
}
inline std::string stopText(Stop stop, size_t done, size_t total) {
  const char* reason = stop == Stop::StorageLimit ? "storage limit"
                       : stop == Stop::SdFull     ? "SD card full"
                                                  : "SD write error";
  return "Stopped at " + std::string(reason) + ": " + std::to_string(done) + " of " + std::to_string(total) +
         " saved" + (stop == Stop::StorageLimit ? " — raise it in Settings" : " — free space and retry");
}
}  // namespace orbify::mirror
