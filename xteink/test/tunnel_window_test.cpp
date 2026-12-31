// SPDX-License-Identifier: MIT
#include "TunnelWindow.h"
#include "HeapBudget.h"
#include "PrivateLog.h"
#include "TestSupport.h"
int main(){
 using namespace orbify::tunnel;
 CHECK(startupAnchor(100,500)==100);CHECK(startupAnchor(100,40000)==40000);
 uint32_t now=0,readyAt=12000,cancelAt=UINT32_MAX;unsigned asks=0,pauses=0;
 auto run=[&](Window w){return session(w,[&]{return now;},[&]{return now>=readyAt;},[&]{++asks;},[&](uint32_t ms){CHECK(ms>0);++pauses;now+=ms;},[&]{return now>=cancelAt;});};
 CHECK(run({0,BOOKSYNC_TAILNET_SESSION_MS}) && now==12000);CHECK(asks>=4);
 now=9000;readyAt=UINT32_MAX;asks=0;CHECK(!run({0,30000})&&now==30000);
 auto old=pauses;CHECK(!run({0,30000})&&pauses==old); // exhausted never waits with zero
 now=0;cancelAt=1300;CHECK(!run({0,30000})&&now==1300);
 Window wrap{UINT32_MAX-1000,30000};CHECK(wrap.left(1000)==27999);
 CHECK(orbify::heap::transferFits(7924,2292,true));CHECK(!orbify::heap::transferFits(7924,2292,false));
 CHECK(orbify::heap::transferFits(5552,2292,true));
 CHECK(!orbify::heap::transferFits(3500,2292,true));CHECK(!orbify::heap::transferFits(7924,1024,true));
 CHECK(std::strcmp(orbify::logging::endpoint("/plugin/catalog/books/123?deviceId=private"),"/plugin/catalog/books")==0);
 CHECK(std::strcmp(orbify::logging::endpoint("/unknown/private"),"request")==0);
 char secret[]="password=private";orbify::logging::redact(secret,sizeof(secret));CHECK(!std::strstr(secret,"password"));
 CHECK(orbify::logging::privateText("deviceId=private"));const auto ip=std::to_string(100)+"."+std::to_string(64)+"."+std::to_string(0)+"."+std::to_string(1);CHECK(orbify::logging::privateText(ip.c_str()));
 CHECK(!orbify::logging::privateText("Catalog request failed err=3 http=0 endpoint=manifest"));
 return report("tunnel window, transfer reserve and private diagnostics");
}
