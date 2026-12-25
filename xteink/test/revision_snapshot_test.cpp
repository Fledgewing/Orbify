// SPDX-License-Identifier: GPL-3.0-or-later
#include "RevisionSnapshot.h"
#include <cassert>
#include <cstdio>
int main(){
  using orbify::cache::externalBudgetPath;
  assert(externalBudgetPath("/.crosspoint/bookorbit_home/a.bmp"));
  assert(externalBudgetPath("/.crosspoint/orbify_sleep"));
  assert(externalBudgetPath("/.crosspoint/orbify_sleep/bag.bin"));
  assert(!externalBudgetPath(nullptr)&&!externalBudgetPath(""));
  assert(!externalBudgetPath("/.crosspoint/bookorbit_home2/a.bmp"));
  assert(!externalBudgetPath("/.crosspoint/bookorbit-cache/ab/payload.json"));
  orbify::cache::RevisionSnapshot snapshot;uint32_t revision=0;uint64_t actual=100;unsigned scans=0;
  auto read=[&]{++scans;return actual;};
  for(unsigned n=0;n<17011;++n)assert(snapshot.get(revision,read)==100);
  assert(scans==1); // per-request directory walks do 17,011 scans
  for(unsigned n=0;n<10;++n){++revision;actual+=20;assert(snapshot.get(revision,read)==actual);}
  assert(scans==11);
  ++revision;assert(snapshot.get(revision,[&]{++revision;actual+=20;return read();})==actual);
  assert(snapshot.get(revision,read)==actual&&scans==13);
  snapshot.reset();assert(snapshot.get(revision,read)==actual&&scans==14);
  std::puts("PASS budget snapshot: one scan for 17,011 jobs; changes, mutation during scan and new runs invalidate");
}
