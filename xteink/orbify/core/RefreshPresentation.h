// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <cstdio>
#include <string>
namespace orbify::refresh {
enum class Action { Back,StartOver,Cancel };
struct Controls {
  bool terminal=false;
  unsigned focus=0;
  unsigned size()const{return terminal?2:3;}
  Action action(unsigned index)const{return index==0?Action::Back:index==1?Action::StartOver:Action::Cancel;}
  void mode(bool done){if(done!=terminal){terminal=done;focus=0;}}
  void move(int delta){focus=(focus+size()+delta)%size();}
};
// One formatter shared by the loop and renderer. Hidden per-page counters
// must not trigger identical paints while a list's visible values stay put.
template<class Snapshot>
__attribute__((noinline)) std::string visibleKey(const std::string& status,const Snapshot& s){
 char values[160];const bool manifest=s.phase<2;
 std::snprintf(values,sizeof(values),"|%u|%u|%u|%llu|%llu|%llu|%u",s.percent,unsigned(s.finished),s.phase,
   static_cast<unsigned long long>(manifest?s.stepDone:s.done),static_cast<unsigned long long>(manifest?s.stepTotal:s.total),
   static_cast<unsigned long long>(manifest?0:s.books),unsigned(s.phase==4&&s.stepTotal?s.stepDone*100/s.stepTotal:0));
 return status+values;
}
struct PaintGate {
  uint32_t at=0;bool shown=false;std::string key;
  bool due(const std::string& next,uint32_t now)const{return !shown || (next!=key && uint32_t(now-at)>=5000);}
  void painted(const std::string& visible,uint32_t now){key=visible;at=now;shown=true;}
};
}
