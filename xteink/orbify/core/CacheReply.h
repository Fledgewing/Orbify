// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "JsonInput.h"
#include "BufferedReader.h"
#include "JsonArrayStream.h"
#include <ArduinoJson.h>
namespace orbify::cache {
// C3 reverse references need only IDs/titles. Caller supplies its existing
// hash buffer; parsing must not issue a filesystem operation per JSON byte.
template<class File>
bool readReferenceIds(File& source,JsonDocument& ids,char* buffer,size_t length){
  JsonDocument filter;filter["id"]=true;filter["title"]=true;
  filter["items"][0]["id"]=true;filter["items"][0]["title"]=true;
  orbify::BufferedReader<File> reader(source,buffer,length);
  return !orbify::readJsonStream(ids,reader,filter.as<JsonVariantConst>());
}
template<class File,class Visit>
bool visitReferenceIds(File& source,ArduinoJson::Allocator* allocator,char* buffer,size_t length,const Visit& visit,bool* array=nullptr){
  if(array)*array=false;
  {
    orbify::BufferedReader<File> input(source,buffer,length);
    orbify::JsonArrayStream<orbify::BufferedReader<File>> stream(input);
    if(stream.items()){
      if(array)*array=true;
      JsonDocument filter;filter["id"]=true;filter["title"]=true;
      return stream.each([&](auto& reader,size_t){JsonDocument row(allocator);
        if(orbify::readJsonStream(row,reader,filter.as<JsonVariantConst>()))return false;
        visit(row.template as<JsonVariantConst>());return true;
      });
    }
  }
  if(!source.seekSet(0))return false;JsonDocument row(allocator);
  if(!readReferenceIds(source,row,buffer,length))return false;
  visit(row.template as<JsonVariantConst>());return true;
}
}
