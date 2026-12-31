// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <string>
namespace orbify::refresh {
struct TimeLabel {bool clock=false,future=false;unsigned minutes=0;std::string text;};
inline TimeLabel timeLabel(uint32_t when,uint32_t now,uint8_t offsetQ,bool configured,bool twelve=false){
  TimeLabel out;if(!when||!now)return out;
  if(configured && offsetQ<=104){
    const time_t adjusted=time_t(when)+(int(offsetQ)-48)*900;
    tm local{};gmtime_r(&adjusted,&local);char text[24];
    if(twelve)snprintf(text,sizeof(text),"%d:%02d %s",local.tm_hour%12?local.tm_hour%12:12,local.tm_min,local.tm_hour<12?"AM":"PM");
    else snprintf(text,sizeof(text),"%02d:%02d",local.tm_hour,local.tm_min);
    out.clock=true;out.text=text;
  }else{out.future=when>now;const uint32_t seconds=out.future?when-now:now-when;out.minutes=out.future?(seconds+59)/60:seconds/60;}
  return out;
}
}
