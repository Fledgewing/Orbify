// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <HalStorage.h>
#include <memory>
#include <ArduinoJson.h>
namespace OrbifyCompression {
using Memory=std::unique_ptr<uint8_t,void(*)(void*)>;
// The caller has already closed C3's TLS connection. A null source means SD.
// On success either memory owns JSON, or tmpPath contains verified plain JSON.
bool decode(HalFile& file,const uint8_t* source,size_t wireSize,Memory& memory,size_t& jsonSize,const char* tmpPath);
bool project(uint8_t* bytes,size_t& length,const std::string& url,JsonDocument* selected=nullptr);
}
