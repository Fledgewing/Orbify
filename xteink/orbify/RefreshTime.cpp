// SPDX-License-Identifier: GPL-3.0-or-later
#include "RefreshTime.h"
#include "core/RefreshTime.h"
#include <CrossPointSettings.h>
#include <HalStorage.h>
#include <I18n.h>
#include <atomic>
#include <ctime>
namespace OrbifyRefreshTime {
namespace {
std::atomic<int> known{-1};
constexpr const char* MARK="/.crosspoint/orbify/timezone-configured";
bool hasZone(){
  if(known.load()<0)known.store(Storage.exists(MARK)?1:0);
  return known.load()==1 || SETTINGS.clockUtcOffsetQ!=48;
}
}
void configured(){
  known.store(1);Storage.mkdir("/.crosspoint/orbify");HalFile file;
  if(Storage.openFileForWrite("ORB",MARK,file)){file.write(uint8_t('1'));file.sync();}
}
std::string done(uint32_t when){
  std::string result=tr(STR_ORBIFY_DONE);const auto now=std::time(nullptr);
  if(when<1700000000||now<1700000000)return result;
  const auto value=orbify::refresh::timeLabel(when,now,SETTINGS.clockUtcOffsetQ,hasZone(),SETTINGS.clockFormat==1);
  char suffix[64];
  if(value.clock)snprintf(suffix,sizeof(suffix),tr(STR_ORBIFY_AT_TIME),value.text.c_str());
  else if(!value.minutes)snprintf(suffix,sizeof(suffix)," %s",tr(STR_ORBIFY_JUST_NOW));
  else{suffix[0]=' ';snprintf(suffix+1,sizeof(suffix)-1,value.future?tr(STR_ORBIFY_IN_MINUTES):tr(STR_ORBIFY_MINUTES_AGO),value.minutes);}
  return result+suffix;
}
}
