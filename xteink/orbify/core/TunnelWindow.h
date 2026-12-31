// SPDX-License-Identifier: MIT
#pragma once
#include <cstdint>
#ifndef BOOKSYNC_TAILNET_SESSION_MS
#define BOOKSYNC_TAILNET_SESSION_MS 30000u
#endif
namespace orbify::tunnel {
inline uint32_t startupAnchor(uint32_t started,uint32_t now){return started&&uint32_t(now-started)<BOOKSYNC_TAILNET_SESSION_MS?started:now;}
struct Window {
  uint32_t began,limit;
  uint32_t left(uint32_t now)const {const auto elapsed=uint32_t(now-began);return elapsed<limit?limit-elapsed:0;}
};
template<class Now,class Ready,class Ask,class Pause,class Cancel>
bool session(Window window,Now now,Ready ready,Ask ask,Pause pause,Cancel cancel){
  if(ready())return true;
  if(cancel()||!window.left(now()))return false;
  ask();auto asked=now();
  while(!ready()&&!cancel()){
    const auto left=window.left(now());if(!left)return false;
    pause(left<100?left:100);
    if(uint32_t(now()-asked)>=2500){ask();asked=now();}
  }
  return !cancel()&&ready();
}
}
