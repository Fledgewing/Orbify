// SPDX-License-Identifier: GPL-3.0-or-later
#include "UsageLedger.h"
#include <cassert>
#include <cstdio>
int main(){
  for(unsigned cut=0;cut<=10020;++cut){
    orbify::cache::UsageLedger ledger;bool pending=false;unsigned actual=100,snapshot=100,marks=0,writes=0;
    auto mark=[&]{pending=true;++marks;return true;};
    auto save=[&]{snapshot=actual;++writes;return true;};
    auto clear=[&]{pending=false;return true;};
    for(unsigned n=0;n<cut;++n){assert(ledger.before(true,mark));++actual;assert(ledger.save(true,false,save,clear));}
    assert((pending?actual:snapshot)==actual); // every cut distrusts stale usage
    assert(marks<=1&&writes==0);
    assert(ledger.save(true,true,save,clear));assert(!pending&&snapshot==actual&&writes==1);
  }
  orbify::cache::UsageLedger ledger;bool pending=false;
  assert(!ledger.before(true,[]{return false;}));
  assert(ledger.before(true,[&]{pending=true;return true;}));
  assert(!ledger.save(false,false,[]{return false;},[&]{pending=false;return true;}));assert(pending);
  assert(!ledger.save(false,false,[]{return true;},[]{return false;}));assert(pending);
  assert(ledger.save(false,false,[]{return true;},[&]{pending=false;return true;}));assert(!pending);
  std::puts("PASS usage ledger: all 10,021 cuts, one marker/snapshot, failed publication retains scan requirement");
}
