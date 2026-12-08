// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "CatalogProjection.h"
#include "BufferedSink.h"
namespace orbify::cache::body {
struct Memory {
  const uint8_t* bytes;size_t length,at=0;
  size_t fileSize()const{return length;}
  size_t position()const{return at;}
  bool seekSet(size_t n){if(n>length)return false;at=n;return true;}
  int read(void* out,size_t n){n=std::min(n,length-at);if(n)std::memcpy(out,bytes+at,n);at+=n;return int(n);}
  void close(){}
};
struct Range {size_t begin=0,length=0;};
template<class File,class Out> bool copyRange(File& file,Out& out,size_t begin,size_t length,bool countOnly=false){
  if(begin>file.fileSize()||length>file.fileSize()-begin)return false;
  if(countOnly)return out.write(nullptr,length)==length;
  const auto saved=file.position();if(!file.seekSet(begin))return false;uint8_t bytes[256];
  while(length){const auto take=std::min(length,sizeof(bytes));
    if(file.read(bytes,take)!=int(take)||out.write(bytes,take)!=take)return false;length-=take;}
  return file.seekSet(saved);
}
// Locate a literal top-level API field without another retained JSON tree.
template<class File> bool field(File& file,const char* wanted,Range& range){
  range={};if(!file.seekSet(0))return false;char bytes[256];BufferedReader<File> input(file,bytes,sizeof(bytes));
  JsonArrayStream<BufferedReader<File>> stream(input);
  return stream.fields([&](const char* key,size_t begin,size_t end){if(!std::strcmp(key,wanted))range={begin,end-begin};return true;});
}
template<class File,class Out> bool projectList(File& file,Out& out,bool countOnly=false,bool rank=false){
  if(!file.seekSet(0))return false;char bytes[256];BufferedReader<File> input(file,bytes,sizeof(bytes));
  JsonArrayStream<BufferedReader<File>> stream(input);if(!stream.items()||!copyRange(file,out,0,stream.position(),countOnly))return false;
  if(!stream.each([&](auto& row,size_t index){
    if(index&&out.write(uint8_t(','))!=1)return false;if(out.write(uint8_t('{'))!=1)return false;bool first=true;
    if(!row.fields([&](const char* key,size_t begin,size_t end){
      if(!listReplyField(key,rank))return true;if(!first&&out.write(uint8_t(','))!=1)return false;first=false;
      return copyRange(file,out,begin,end-begin,countOnly);
    }))return false;
    return out.write(uint8_t('}'))==1;
  }))return false;
  return out.write(uint8_t(']'))==1&&copyRange(file,out,stream.position(),file.fileSize()-stream.position(),countOnly);
}
struct Counter {
  size_t bytes=0;
  size_t write(const uint8_t*,size_t n){bytes+=n;return n;}
  size_t write(uint8_t){++bytes;return 1;}
};
template<class File> struct Raw {
  File& input;uint8_t* buffer;size_t capacity,length;
  void close(){input.close();}
  bool valid()const{return length&&capacity&&buffer;}
  template<class Out> bool copy(Out& out){
    if(!valid()||!input.seekSet(0))return false;size_t left=length;
    while(left){const auto n=std::min(left,capacity);if(input.read(buffer,n)!=int(n)||out.write(buffer,n)!=n)return false;left-=n;}return true;
  }
};
template<class File> struct List {
  File& input;uint8_t* buffer;size_t capacity,length=0;bool good=false,rank=false;
  List(File& source,uint8_t* bytes,size_t size,bool idsOnly=false):input(source),buffer(bytes),capacity(size),rank(idsOnly){Counter count;good=projectList(input,count,true,rank);length=count.bytes;}
  void close(){input.close();}
  bool valid()const{return good&&length&&capacity&&buffer;}
  template<class Out> bool copy(Out& out){if(!valid())return false;bulk::BufferedSink<Out> buffered(out,buffer,capacity);return projectList(input,buffered,false,rank)&&buffered.flush();}
};
template<class File> struct Detail {
  File& input;JsonVariantConst value;uint8_t* buffer;size_t capacity,length=0;Range updated;bool good=false;
  Detail(File& source,JsonVariantConst doc,uint8_t* bytes,size_t size):input(source),value(doc),buffer(bytes),capacity(size){
    good=value.is<JsonObjectConst>()&&field(input,"updatedAt",updated);length=measureJson(value);
    if(!value["updatedAt"].isUnbound())updated={};
    if(updated.length)length+=updated.length+(value.size()?1:0);
  }
  void close(){input.close();}
  bool valid()const{return good&&length&&capacity&&buffer;}
  template<class Out> bool copy(Out& out){
    if(!valid())return false;bulk::BufferedSink<Out> buffered(out,buffer,capacity);
    if(!updated.length)return serializeJson(value,buffered)==length&&buffered.flush();
    // Keep the reader's exact filtered card, with updatedAt retained for the
    // incremental updater. Holding its final brace needs one byte, not a DOM.
    struct Last {
      bulk::BufferedSink<Out>& out;uint8_t last=0;bool held=false;
      size_t write(const uint8_t* p,size_t n){if(!n)return 0;
        if(held&&out.write(last)!=1)return 0;if(n>1&&out.write(p,n-1)!=n-1)return 0;
        last=p[n-1];held=true;return n;}
      size_t write(uint8_t byte){return write(&byte,1);}
    } last{buffered};
    if(serializeJson(value,last)!=measureJson(value)||!last.held||last.last!='}')return false;
    if(value.size()&&buffered.write(uint8_t(','))!=1)return false;
    return copyRange(input,buffered,updated.begin,updated.length)&&buffered.write(uint8_t('}'))==1&&buffered.flush();
  }
};
struct Json {
  JsonVariantConst value;uint8_t* buffer;size_t capacity,length;
  Json(JsonVariantConst doc,uint8_t* bytes,size_t size):value(doc),buffer(bytes),capacity(size),length(measureJson(doc)){}
  bool valid()const{return value.is<JsonObjectConst>()&&length&&buffer&&capacity;}
  void close(){}
  template<class Out> bool copy(Out& out){if(!valid())return false;bulk::BufferedSink<Out> buffered(out,buffer,capacity);return serializeJson(value,buffered)==length&&buffered.flush();}
};

}
