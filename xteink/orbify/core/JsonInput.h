// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <ArduinoJson.h>
namespace orbify {
// One shared stream decoder, rather than a complete ArduinoJson parser for
// every file/slice/row adapter. Buffering and logical bounds stay with the
// source; this descriptor owns no storage and cannot outlive it. A true
// filter retains complete documents through the same bounded decoder.
class JsonInput {
  void* source=nullptr;int (*next)(void*)=nullptr;
  JsonInput()=default;
 public:
  template<class Source> static JsonInput from(Source& value){JsonInput input;input.source=&value;input.next=[](void* raw){return static_cast<Source*>(raw)->read();};return input;}
  int read(){return next(source);}
  size_t readBytes(char* out,size_t size){size_t done=0;while(done<size){const int value=read();if(value<0)break;out[done++]=char(value);}return done;}
};
#if defined(__GNUC__) && !defined(__clang__)
#define BOOKSYNC_JSON_SHARED __attribute__((noipa))
#else
#define BOOKSYNC_JSON_SHARED __attribute__((noinline))
#endif
BOOKSYNC_JSON_SHARED inline DeserializationError decodeJsonStream(JsonDocument& out,JsonInput& input,JsonVariantConst filter){return deserializeJson(out,input,DeserializationOption::Filter(filter));}
BOOKSYNC_JSON_SHARED inline DeserializationError decodeJsonStream(JsonDocument& out,JsonInput& input){JsonDocument filter;filter.set(true);return decodeJsonStream(out,input,filter.as<JsonVariantConst>());}
template<class Source> DeserializationError readJsonStream(JsonDocument& out,Source& source){auto input=JsonInput::from(source);return decodeJsonStream(out,input);}
template<class Source> DeserializationError readJsonStream(JsonDocument& out,Source& source,JsonVariantConst filter){auto input=JsonInput::from(source);return decodeJsonStream(out,input,filter);}
#undef BOOKSYNC_JSON_SHARED
}
