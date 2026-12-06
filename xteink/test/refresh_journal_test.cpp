// SPDX-License-Identifier: GPL-3.0-or-later
#include "RefreshJournal.h"
#include <cassert>
#include <cstdio>
#include <vector>
int main(){
  using namespace orbify::mirror;
  std::vector<Step> jobs;
  for(unsigned n=0;n<120;++n)jobs.push_back({Kind::Books,"sort=title&author="+std::string(n%17==0?900:20,'x')+std::to_string(n)});
  {
    OrbifyMirror::RefreshJournal journal(false);
    for(unsigned lane=0;lane<3;++lane)for(size_t n=0;n<jobs.size();++n)assert(journal.append(lane,jobs[n],int(n+1)));
    HalFile::reads=0;
    for(unsigned lane=0;lane<3;++lane){
      size_t offset=0;
      for(size_t n=0;n<jobs.size();++n){Step got;int page;size_t next;
        assert(journal.read(lane,offset,got,page,next));assert(got.arg==jobs[n].arg&&got.kind==jobs[n].kind&&page==int(n+1));
        assert(next==offset+std::to_string(unsigned(got.kind)).size()+1+std::to_string(page).size()+1+got.arg.size()+1);offset=next;
      }
    }
    assert(HalFile::reads<600); // old byte IO exceeds 37,000 calls
  }
  HalFile::reads=0;
  OrbifyMirror::RefreshJournal reopened(false);
  assert(reopened.good());for(unsigned lane=0;lane<3;++lane)assert(reopened.count(lane)==jobs.size());
  assert(HalFile::reads<600);
  for(unsigned lane=0;lane<3;++lane)for(size_t n=0;n<jobs.size();++n)assert(reopened.contains(lane,jobs[n],int(n+1)));
  {
    RefreshPlan plan(reopened);Step current;int page;assert(plan.next(current,page));plan.advance();
    const auto saved=plan.checkpoint();
#if CROSSINK_TAILNET_TLS_PSRAM
    assert(saved.rfind("W9 1\n",0)==0);
#else
    assert(saved.rfind("W9 2\n",0)==0);
#endif
    RefreshPlan resume(reopened);assert(resume.restore(saved)&&resume.doneCount()==1);
  }
  #if !CROSSINK_TAILNET_TLS_PSRAM
  {
    Storage={};OrbifyMirror::RefreshJournal journal(false);
    const std::string query="sort=title";
    // A partially queued installed list must not lose its missing suffix.
    for(int page=2;page<=5;++page)assert(journal.append(1,{Kind::Books,query},page));
    auto plan=std::make_unique<RefreshPlan>(journal);
    assert(plan->add(Kind::Root,""));Step step;int page;
    assert(plan->next(step,page));assert(plan->add(Kind::Books,query));plan->advance();
    assert(plan->next(step,page)&&page==1);assert(plan->addPages(query,2,1002));
    assert(plan->addPages(query,2,1002));assert(journal.count(1)==1001);
    assert(Storage.files.size()<20);plan->advance();
    for(int expected=2;expected<=1002;++expected){
      assert(plan->next(step,page)&&page==expected&&step.arg==query);plan->advance();
      const auto checkpoint=plan->checkpoint();plan=std::make_unique<RefreshPlan>(journal);
      assert(plan->restore(checkpoint));
    }
    assert(plan->finished()&&plan->percent()==100&&plan->doneCount()==1003);
    OrbifyMirror::RefreshJournal again(false);assert(again.count(1)==1001&&again.good());
    RefreshPlan old(again);assert(old.restore("W9 1\n0 0 0 0 0 0 0 0 0 0\n"));
  }
  {
    Storage={};HalFile::opens=0;OrbifyMirror::RefreshJournal journal(false);
    for(int64_t start=1;start<=10020;start+=100){std::vector<int64_t> ids;
      for(int64_t id=start;id<std::min<int64_t>(start+100,10021);++id)ids.push_back(id);
      ids.push_back(start);assert(journal.appendDetails(ids.size()>100?std::vector<int64_t>(ids.begin(),ids.begin()+100):ids));
    }
    assert(journal.count(2)==10020);assert(Storage.files.size()<20);assert(HalFile::opens<4000);
    assert(journal.appendDetails({1,1,10020}));assert(journal.count(2)==10020);
    const auto expectedBytes=[] {uint64_t size=0;for(const auto& pair:Storage.files)
      if(pair.first.find(".q")!=std::string::npos||pair.first.find("/details-")!=std::string::npos)size+=pair.second->size();return size;};
    const auto opens=HalFile::opens;
    for(unsigned n=0;n<10020;++n)assert(journal.bytes()==expectedBytes());
    assert(HalFile::opens==opens); // old accounting reopens all three lanes per job
    // Derived hints may be lost after the queue publication; rebuild exact IDs.
    for(unsigned bucket=0;bucket<16;++bucket)Storage.remove(("/.crosspoint/orbify/walk/details-"+std::to_string(bucket)).c_str());
    OrbifyMirror::RefreshJournal resumed(false);assert(resumed.good()&&resumed.count(2)==10020);
    assert(resumed.contains(2,{Kind::Detail,"1"},1)&&resumed.contains(2,{Kind::Detail,"10020"},1));
    assert(!resumed.contains(2,{Kind::Detail,"10021"},1));
    assert(resumed.appendDetails({10020,10021,10021}));assert(resumed.count(2)==10021);assert(resumed.bytes()==expectedBytes());
  }
  #endif
  std::puts("PASS real SD refresh journal: buffered IO, exact consumed cursors across read-ahead and long rows, resume and dedup");
}
