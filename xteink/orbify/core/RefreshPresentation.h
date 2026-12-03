// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <string>
namespace orbify::refresh {
enum class Action { Back,StartOver,Cancel };
struct Controls {
  bool terminal=false;
  unsigned focus=0;
  unsigned size()const{return terminal?2:3;}
  Action action(unsigned index)const{return terminal?(index==0?Action::StartOver:Action::Back):(index==0?Action::Back:index==1?Action::StartOver:Action::Cancel);}
  void mode(bool done){if(done!=terminal){terminal=done;focus=done?1:0;}}
  void move(int delta){focus=(focus+size()+delta)%size();}
};
struct PaintGate {
  uint32_t at=0;bool shown=false;std::string key;
  bool due(const std::string& next,uint32_t now)const{return !shown || (next!=key && uint32_t(now-at)>=5000);}
  void painted(const std::string& visible,uint32_t now){key=visible;at=now;shown=true;}
};
}
