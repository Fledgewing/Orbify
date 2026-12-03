// SPDX-License-Identifier: GPL-3.0-or-later
#include "RefreshPresentation.h"
#include "RefreshTime.h"
#include "RefreshStatus.h"
#include "TestSupport.h"
int main(){
 using namespace orbify::refresh;
 Controls c;CHECK(c.action(c.focus)==Action::Back);
 c.move(1);CHECK(c.action(c.focus)==Action::StartOver);c.move(1);CHECK(c.action(c.focus)==Action::Cancel);
 c.move(1);CHECK(c.action(c.focus)==Action::Back);c.move(-1);CHECK(c.action(c.focus)==Action::Cancel);
 c.mode(true);CHECK(c.size()==2 && c.focus==0 && c.action(0)==Action::Back && c.action(1)==Action::StartOver);
 c.move(-1);CHECK(c.action(c.focus)==Action::StartOver);c.mode(false);CHECK(c.action(c.focus)==Action::Back);
 PaintGate gate;CHECK(gate.due("0%",0));gate.painted("0%",0);
 for(unsigned now=1;now<5000;++now){CHECK(!gate.due("1%",now));CHECK(!gate.due("0%",now));}
 CHECK(!gate.due("0%",5000));CHECK(gate.due("1%",5000));gate.painted("1%",5000);
 CHECK(!gate.due("2%",9999));CHECK(gate.due("2%",10000));
 gate.painted("same",UINT32_MAX-1000);CHECK(!gate.due("different",3000));CHECK(gate.due("different",4000));
 CHECK(running(1,55000,1)=="Full refresh · 1%");
 const uint32_t when=86400+4*3600+46*60,now=when-13*60;
 CHECK(timeLabel(when,now,16,true).text=="20:46");
 CHECK(timeLabel(when,now,16,true,true).text=="8:46 PM");
 CHECK(timeLabel(when,now,48,true).text=="04:46");
 auto unknown=timeLabel(when,now,48,false);CHECK(!unknown.clock&&unknown.future&&unknown.minutes==13);
 auto past=timeLabel(now,when,48,false);CHECK(!past.clock&&!past.future&&past.minutes==13);
 return report("refresh presentation");
}
