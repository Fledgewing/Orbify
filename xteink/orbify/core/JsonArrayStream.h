// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "BufferedReader.h"
#include <ArduinoJson.h>
namespace orbify {
// Bounded traversal of a top-level items array. Object keys are the literal
// ASCII keys emitted by the pinned API; strings/escapes inside values never
// participate in locating the array. No library-sized JSON tree is retained.
template<class Input> class JsonArrayStream {
  Input& input;int held=-2;size_t consumed=0;
  bool string(char* key=nullptr,size_t capacity=0){
    if(read()!='"')return false;size_t n=0;
    for(int c;(c=read())>=0;){
      if(c=='"'){if(key&&capacity)key[std::min(n,capacity-1)]=0;return true;}
      if(c<32)return false;
      if(c=='\\'){
        const int escape=read();if(escape<32||!std::strchr("\"\\/bfnrtu",escape))return false;
        if(escape=='u')for(unsigned i=0;i<4;++i){const int hex=read();if(!((hex>='0'&&hex<='9')||(hex>='a'&&hex<='f')||(hex>='A'&&hex<='F')))return false;}
        if(key&&n+1<capacity)key[n]='?';++n;continue;
      }
      if(key&&n+1<capacity)key[n]=char(c);++n;
    }return false;
  }
 public:
  explicit JsonArrayStream(Input& source):input(source){}
  int peek(){if(held==-2)held=input.read();return held;}
  int read(){const int c=held==-2?input.read():held;held=-2;if(c>=0)++consumed;return c;}
  size_t position()const{return consumed;}
  size_t readBytes(char* p,size_t n){size_t got=0;while(got<n){const int c=read();if(c<0)break;p[got++]=char(c);}return got;}
  void whitespace(){while(peek()==' '||peek()=='\r'||peek()=='\n'||peek()=='\t')read();}
  bool skip(unsigned depth=0){
    if(depth>32)return false;whitespace();const int c=peek();
    if(c=='"')return string();
    if(c=='{'||c=='['){
      read();const int close=c=='{'?'}':']';whitespace();if(peek()==close){read();return true;}
      for(;;){
        if(c=='{'){if(!string())return false;whitespace();if(read()!=':')return false;}
        if(!skip(depth+1))return false;whitespace();const int delimiter=read();
        if(delimiter==close)return true;if(delimiter!=',')return false;whitespace();
      }
    }
    if(c=='t'||c=='f'||c=='n'){
      const char* token=c=='t'?"true":c=='f'?"false":"null";
      for(;*token;++token)if(read()!=*token)return false;return true;
    }
    auto digit=[&]{return peek()>='0'&&peek()<='9';};
    if(peek()=='-')read();
    if(peek()=='0')read();else {if(!digit())return false;while(digit())read();}
    if(peek()=='.'){read();if(!digit())return false;while(digit())read();}
    if(peek()=='e'||peek()=='E'){read();if(peek()=='+'||peek()=='-')read();if(!digit())return false;while(digit())read();}
    return !digit();
  }
  template<class Visit> bool fields(const Visit& visit){
    whitespace();if(read()!='{')return false;whitespace();if(peek()=='}'){read();return true;}
    for(;;){const size_t begin=position();char key[32]{};
      if(!string(key,sizeof(key)))return false;whitespace();if(read()!=':'||!skip())return false;
      if(!visit(key,begin,position()))return false;whitespace();const int delimiter=read();
      if(delimiter=='}')return true;if(delimiter!=',')return false;whitespace();
    }
  }
  bool items(){return items([](const char*,size_t,size_t){return true;});}
  template<class Visit> bool items(const Visit& visit){
    whitespace();if(read()!='{')return false;whitespace();if(peek()=='}')return false;
    for(;;){const size_t begin=position();char key[32]{};if(!string(key,sizeof(key)))return false;whitespace();if(read()!=':')return false;whitespace();
      if(std::strcmp(key,"items")==0)return read()=='[';
      if(!skip()||!visit(key,begin,position()))return false;whitespace();if(read()!=',')return false;whitespace();
    }
  }
  // Finish the containing root after each() consumed the items array. The
  // callback sees metadata after items, without rescanning any book row.
  template<class Visit> bool afterItems(const Visit& visit){
    whitespace();int delimiter=read();
    while(delimiter==','){
      whitespace();const size_t begin=position();char key[32]{};
      if(!string(key,sizeof(key)))return false;whitespace();if(read()!=':'||!skip())return false;
      if(!visit(key,begin,position()))return false;whitespace();delimiter=read();
    }
    if(delimiter!='}')return false;whitespace();return peek()<0;
  }
  template<class Visit> bool each(const Visit& visit){
    size_t index=0;whitespace();if(peek()==']'){read();return true;}
    for(;;){if(!visit(*this,index++))return false;whitespace();const int c=read();if(c==']')return true;if(c!=',')return false;whitespace();}
  }
};
// Keep placeholder positions for skipped rows without retaining their strings.
// The small JSON output contains only the requested window, not the source page.
template<class File>
bool readJsonWindow(File& file,JsonVariantConst filter,size_t offset,size_t count,JsonDocument& out,char* buffer,size_t length){
  if(!file.seekSet(0))return false;
  BufferedReader<File> input(file,buffer,length);JsonArrayStream<BufferedReader<File>> stream(input);
  if(!stream.items())return false;const size_t prefix=stream.position();size_t first=0,last=0;
  if(!stream.each([&](auto& reader,size_t index){
    if(index==offset)first=reader.position();if(!reader.skip())return false;
    if(index>=offset&&index-offset<count)last=reader.position();return true;
  }))return false;
  const size_t suffix=stream.position()-1;
  // Present three byte ranges as one JSON stream. Only selected rows reach
  // ArduinoJson; top-level metadata after items is retained verbatim.
  struct Slice {
    File& file;size_t starts[3],ends[3];unsigned range=0;size_t at=0,physical=SIZE_MAX;
    int read(void* target,size_t n){size_t done=0;auto* out=static_cast<char*>(target);
      while(done<n&&range<3){
        if(at==ends[range]){++range;if(range<3)at=starts[range];continue;}
        const auto take=std::min(n-done,ends[range]-at);
        if(physical!=at&&!file.seekSet(at))return -1;const int got=file.read(out+done,take);if(got<=0)return got;
        at+=size_t(got);physical=at;done+=size_t(got);
      }return int(done);
    }
  } slice{file,{0,first,suffix},{prefix,last,file.fileSize()}};
  BufferedReader<Slice> reader(slice,buffer,length);
  return !deserializeJson(out,reader,DeserializationOption::Filter(filter))&&!out.overflowed();
}
}
