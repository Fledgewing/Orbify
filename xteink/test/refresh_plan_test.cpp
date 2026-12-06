// SPDX-License-Identifier: GPL-3.0-or-later
#include <array>
#include <set>
#include <vector>

#include "RefreshPlan.h"
#include "TestSupport.h"
using namespace orbify::mirror;
struct MemoryJournal final : Journal {
  struct Row {
    Step step;
    int page;
  };
  std::array<std::vector<Row>, 3> rows;
  bool healthy = true;
  std::array<std::set<std::string>, 3> keys;
  static std::string key(const Step& s, int p) {
    return std::to_string(static_cast<unsigned>(s.kind)) + ":" + std::to_string(p) + ":" + s.arg;
  }
  bool append(unsigned lane, const Step& s, int p) override {
    rows[lane].push_back({s, p});
    keys[lane].insert(key(s, p));
    return true;
  }
  bool read(unsigned lane, size_t offset, Step& s, int& p, size_t& next) override {
    if (offset >= rows[lane].size()) return false;
    const auto& row = rows[lane][offset];
    s = row.step;
    p = row.page;
    next = offset + 1;
    return true;
  }
  size_t count(unsigned lane) override { return rows[lane].size(); }
  bool contains(unsigned lane, const Step& s, int p) override { return keys[lane].count(key(s, p)) != 0; }
  bool good() const override { return healthy; }
};
int main() {
  CHECK(detailQueueFits(36864,20480));CHECK(!detailQueueFits(36863,20480));CHECK(!detailQueueFits(36864,20479));
  CHECK(detailQueueFits(12288,1024,true));CHECK(!detailQueueFits(12287,1024,true));CHECK(!detailQueueFits(12288,1023,true));
  {
    JournalCheckpointCadence cadence;size_t writes=0;
    for(size_t done=1;done<=10020;++done){
      const auto now=uint32_t(done*125);
      if(cadence.due(done,done==10020,now)){cadence.committed(done,now);++writes;}
      CHECK(done-cadence.saved<16); // every possible cut replays at most 15 jobs
    }
    CHECK(writes<=628&&cadence.saved==10020); // per-job cursors do 10,020 writes
    cadence.committed(20,UINT32_MAX-100);CHECK(!cadence.due(21,false,100));
    CHECK(cadence.due(21,false,5000));
  }

  { MemoryJournal journal; RefreshPlan plan(journal); CHECK(!plan.restore("W9 2\n0 0 0 0 0 0 0 0 0\n")); }
  for(const char* sort:{"","title","recently_added"}){
    FacetQuery global;global.sort=sort;unsigned canonical=0;
    browseQueries(global,[&](const FacetQuery& q){canonical+=canonicalDetails(q);});CHECK(canonical==1);
    for(const char* field:{"author","seriesId","collectionId","libraryId","smartScopeId"}){
      FacetQuery scoped=global;
      if(std::string(field)=="author")scoped.author="Synthetic";
      else if(std::string(field)=="seriesId")scoped.seriesId="1";
      else if(std::string(field)=="collectionId")scoped.collectionId="1";
      else if(std::string(field)=="libraryId")scoped.libraryId="1";
      else scoped.smartScopeId="1";
      browseQueries(scoped,[&](const FacetQuery& q){CHECK(!canonicalDetails(q));});
    }
  }
  MemoryJournal journal;
  RefreshPlan plan(journal);
  plan.add(Kind::Root, "");
  Step step;
  int page;
  CHECK(plan.next(step, page) && step.kind == Kind::Root);
  for (const char* section : {"authors", "series", "collections", "libraries", "smart-scopes"})
    for (int n = 1; n <= 3; ++n) plan.add(Kind::Section, section, n);
  // 1,030 book pages exceed the old 150-step cap, and every facet's 30 rows
  // exceed the former per-facet cap. Only one response's rows exist in the
  // walker.
  plan.expectDetails(10300);
  for (int list = 0; list < 150; ++list) {
    plan.add(Kind::Books, std::to_string(list));
    for (int n = 2; n <= 8; ++n) plan.add(Kind::Books, std::to_string(list), n, true);
  }
  plan.advance();
  const size_t fixed = plan.total();
  unsigned previous = 0;
  size_t ran = 1;
  while (plan.next(step, page)) {
    if (step.kind == Kind::Books) {
      for (size_t row = 0; row < 20; ++row) {
        const size_t id = (ran * 20 + row) % 10300;
        plan.add(Kind::Detail, std::to_string(id));
        CHECK(!plan.add(Kind::Detail, std::to_string(id)));
      }
      CHECK(plan.total() == fixed);
    }
    if (ran == 170) {
      RefreshPlan resume(journal);
      CHECK(resume.restore(plan.checkpoint()));
      CHECK(resume.doneCount() == plan.doneCount());
      CHECK(resume.percent() == plan.percent());
    }
    plan.advance();
    ++ran;
    CHECK(plan.percent() >= previous);
    previous = plan.percent();
  }
  CHECK(plan.finished() && plan.percent() == 100);
  CHECK(journal.count(2) == 10300 && plan.errors() == 0);
  CHECK(plan.savedCount() == plan.total());
  CHECK(journal.count(0) == 166 && journal.count(1) == 1050);
  CHECK(ran == plan.doneCount());
  {
    MemoryJournal queued;RefreshPlan weighted(queued);weighted.add(Kind::Root,"");weighted.expectDetails(10000);
    CHECK(weighted.next(step,page));CHECK(weighted.addPages("canonical",1,100));CHECK(weighted.addPages("other",1,6890));weighted.advance();
    double seconds=0,last=0,largest=0;unsigned percent=0;size_t id=0;
    while(weighted.next(step,page)){
      if(step.kind==Kind::Books){
        if(step.arg=="canonical"){for(unsigned n=0;n<100;++n)CHECK(weighted.add(Kind::Detail,std::to_string(++id)));seconds+=0.4;}
        seconds+=0.35;
      }else seconds+=0.125;
      weighted.advance();const auto now=20+weighted.scaledPercent(70);if(now>percent){largest=std::max(largest,seconds-last);last=seconds;percent=now;}
    }
    CHECK(weighted.finished()&&weighted.errors()==0&&percent==90);CHECK(largest<=60);
    std::printf("C3 weighted queue replay: largest percent gap %.1f seconds\n",largest);
  }
  MemoryJournal missing;
  RefreshPlan incomplete(missing);
  incomplete.expectDetails(20);
  incomplete.add(Kind::Root, "");
  CHECK(incomplete.next(step, page));
  incomplete.advance(true);
  CHECK(incomplete.finished() && incomplete.errors() == 21 && incomplete.savedCount() == 0);
  CHECK(incomplete.percent()<100);
  const uint64_t MB = 1024 * 1024;
  CHECK(budget(249 * MB, 0, 2 * MB, 250 * MB, 1000 * MB) == Stop::StorageLimit);
  CHECK(budget(250 * MB, 2 * MB, MB, 250 * MB, 1000 * MB) == Stop::None);  // replacement, not growth
  CHECK(budget(10240 * MB, 0, MB, 0, 1000 * MB) == Stop::None);            // unlimited, no uint32 overflow
  CHECK(budget(0, 0, 1, 250 * MB, SD_MARGIN) == Stop::SdFull);
  CHECK(budget(0, 0, 0, 0, SD_MARGIN - 1) == Stop::SdFull);
  CHECK(stopText(Stop::StorageLimit, 150, 12000) ==
        "Stopped at storage limit: 150 of 12000 saved — raise it in Settings");
  CHECK(stopText(Stop::SdFull, 9, 200).find("SD card full") != std::string::npos);
  journal.healthy = false;
  CHECK(!journal.good());
  return report("refresh_plan");
}
