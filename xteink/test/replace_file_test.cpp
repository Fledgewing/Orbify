// SPDX-License-Identifier: GPL-3.0-or-later
#include "ReplaceFile.h"
#include <cassert>
#include <map>
#include <stdexcept>
#include <cstdio>
struct Card {
  std::map<std::string,std::string> files;unsigned operations=0,cut=0;bool failRenames=false;
  void step(){if(++operations==cut)throw std::runtime_error("cut");}
  bool exists(const char* p){const bool present=files.count(p);step();return present;}
  bool remove(const char* p){files.erase(p);step();return true;}
  bool rename(const char* a,const char* b){
    if(failRenames){step();return false;}auto it=files.find(a);if(it==files.end()){step();return false;}
    files[b]=it->second;files.erase(it);step();return true;
  }
};
int main(){
  Card fresh;fresh.files["temporary"]="new";assert(orbify::cache::replaceFile(fresh,"temporary","active"));
  assert(fresh.operations<=3&&fresh.files["active"]=="new");
  for(bool onlyBackup:{false,true})for(unsigned cut=0;cut<12;++cut){
    Card card;card.files["temporary"]="new";card.files[onlyBackup?"active.bak":"active"]="old";card.cut=cut;
    try{orbify::cache::replaceFile(card,"temporary","active");}catch(const std::runtime_error&){}
    const auto active=card.files.find("active"),backup=card.files.find("active.bak");
    assert((active!=card.files.end()&&(active->second=="old"||active->second=="new"))||
           (backup!=card.files.end()&&backup->second=="old"));
  }
  Card failed;failed.files={{"temporary","new"},{"active.bak","old"}};failed.failRenames=true;
  assert(!orbify::cache::replaceFile(failed,"temporary","active"));assert(failed.files["active.bak"]=="old");
  std::puts("PASS file publication: three operations for new files, every cut retains current/backup, failed recovery preserves backup");
}
