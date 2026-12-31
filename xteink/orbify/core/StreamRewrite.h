// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "JsonInput.h"
#include "JsonArrayStream.h"
#include "BufferedSink.h"
namespace orbify {
struct RewriteResult {bool located=false,ok=false,changed=false;size_t bytes=0;uint32_t hash=2166136261u;};
// Rewrite one array row at a time. The source is never changed; callers sync
// the temporary destination before the existing atomic file publication.
template<class File,class Destination,class Mutate>
RewriteResult rewriteItems(File& file,Destination& output,ArduinoJson::Allocator* allocator,const Mutate& mutate){
  RewriteResult result;if(!file.seekSet(0))return result;
  char inputBuffer[256];BufferedReader<File> input(file,inputBuffer,sizeof(inputBuffer));
  JsonArrayStream<BufferedReader<File>> stream(input);if(!stream.items())return result;result.located=true;
  struct Checked {
    Destination& output;RewriteResult& result;
    size_t write(const uint8_t* p,size_t n){const auto got=output.write(p,n);if(got!=n)return 0;
      for(size_t i=0;i<n;++i)result.hash=(result.hash^p[i])*16777619u;result.bytes+=n;return n;}
  } checked{output,result};
  uint8_t outputBuffer[256];bulk::BufferedSink<Checked> sink(checked,outputBuffer,sizeof(outputBuffer));
  auto copy=[&](size_t at,size_t length){
    const auto saved=file.position();if(!file.seekSet(at))return false;uint8_t scratch[256];
    while(length){const auto take=std::min(length,sizeof(scratch));if(file.read(scratch,take)!=int(take)||sink.write(scratch,take)!=take)return false;length-=take;}
    return file.seekSet(saved);
  };
  if(!copy(0,stream.position()))return result;
  if(!stream.each([&](auto& reader,size_t index){
    JsonDocument row(allocator);if(orbify::readJsonStream(row,reader))return false;
    result.changed|=mutate(row.template as<JsonVariant>());
    if(row.overflowed())return false;
    if(index&&sink.write(uint8_t(','))!=1)return false;
    const auto size=measureJson(row);return serializeJson(row,sink)==size;
  }))return result;
  if(sink.write(uint8_t(']'))!=1)return result;
  if(!copy(stream.position(),file.fileSize()-stream.position())||!sink.flush())return result;
  result.ok=true;return result;
}
}
