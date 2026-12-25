// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <string>
#include "BookOrbitHomeStore.h"
#include "BookOrbitDeviceScan.h"
namespace OrbifyHomeRefresh {
struct Snapshot {
  uint32_t id=0;
  bool busy=false,done=false,ok=false,cancelled=false,offline=false;
  size_t lists=0,total=0,books=0,covers=0,scanDone=0,scanTotal=0;
  BookOrbitDeviceScan::Step scanStep=BookOrbitDeviceScan::Step::ReadingCard;
  BookOrbitDeviceScan::Summary summary;
  std::string result;
};
uint32_t start(const BookOrbitHomeStore::CoverSizes& sizes,bool offline=false);
Snapshot snapshot(uint32_t id);
void cancel(uint32_t id=0);
void service();
bool busy();
bool quiesce(uint32_t timeoutMs);
}
