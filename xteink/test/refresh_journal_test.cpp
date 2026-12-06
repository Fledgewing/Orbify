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
  std::puts("PASS real SD refresh journal: buffered IO, exact consumed cursors across read-ahead and long rows, resume and dedup");
}
