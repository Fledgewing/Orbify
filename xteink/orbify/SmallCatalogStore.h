// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <ArduinoJson.h>
#include <cstdint>
#include <functional>
#include <string>
namespace OrbifyMirror {class RefreshJournal;}
namespace OrbifySmallStore {
bool begin(bool fresh,bool (*cancelled)());
bool build(OrbifyMirror::RefreshJournal& journal,size_t sourcePages,bool (*cancelled)(),const std::function<void(unsigned)>& progress);
bool publish();
bool active();
std::string generation();
uint32_t savedAt();
bool available(const std::string& url);
bool read(const std::string& url,JsonVariantConst filter,JsonDocument& out);
bool observed(const std::string& url,const std::string& generation);
void patch(int64_t id,JsonObjectConst fields);
void dropAll();
uint64_t bytes();
}
