// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
namespace orbify::cache {
// A durable dirty marker precedes payload publication. After a cut, readers
// scan actual files instead of trusting a stale aggregate. Only the aggregate
// is deferred; individual payloads and their sidecars stay durable.
class UsageLedger {
  bool dirty=false;
 public:
  template<class Mark> bool before(bool bulk,const Mark& mark){
    if(!bulk||dirty)return true;
    if(!mark())return false;
    dirty=true;return true;
  }
  template<class Snapshot,class Clear>
  bool save(bool bulk,bool force,const Snapshot& snapshot,const Clear& clear){
    if(dirty&&bulk&&!force)return true;
    if(!snapshot()||!clear())return false;
    dirty=false;return true;
  }
};
}
