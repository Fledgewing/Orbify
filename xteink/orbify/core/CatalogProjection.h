// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "JsonArrayStream.h"
#include <cstdint>
namespace orbify {
inline bool compactRankReply(const std::string& url){
  if(url.find("/plugin/catalog/books?")==std::string::npos||url.find("&format=")!=std::string::npos)return false;
  if(url.find("&sort=recently_added")==std::string::npos||url.find("&order=asc")!=std::string::npos)return true;
  for(const char* field:{"&readStatus=","&author=","&series=","&seriesId=","&libraryId=","&collectionId=","&smartScopeId="})if(url.find(field)!=std::string::npos)return true;
  return false;
}
inline bool listReplyField(const char* key,bool rank=false){if(rank)return !std::strcmp(key,"id")||!std::strcmp(key,"seriesName");return !std::strcmp(key,"id")||!std::strcmp(key,"title")||!std::strcmp(key,"authors")||!std::strcmp(key,"seriesName")||!std::strcmp(key,"addedAt")||!std::strcmp(key,"updatedAt")||!std::strcmp(key,"formats");}
// Strip unused per-book fields without constructing a page DOM or changing
// retained JSON tokens. Writes always trail the parser's consumed position.
inline bool integerMember(const uint8_t* bytes,size_t begin,size_t end,int64_t& value){
  while(begin<end&&bytes[begin]!=':')++begin;if(begin==end)return false;++begin;
  while(begin<end&&std::strchr(" \t\r\n",bytes[begin]))++begin;
  bool negative=begin<end&&bytes[begin]=='-';if(negative)++begin;const size_t first=begin;uint64_t number=0;
  const uint64_t maximum=uint64_t(INT64_MAX)+negative;
  while(begin<end&&bytes[begin]>='0'&&bytes[begin]<='9'){
    const auto digit=unsigned(bytes[begin++]-'0');if(number>(maximum-digit)/10)return false;number=number*10+digit;
  }
  if(begin==first||begin!=end)return false;
  value=negative?(number==uint64_t(INT64_MAX)+1?INT64_MIN:-int64_t(number)):int64_t(number);return true;
}
inline bool projectListInPlace(uint8_t* bytes,size_t& length,JsonDocument* selected=nullptr,bool rank=false){
  struct Input {const uint8_t* bytes;size_t size,at=0;int read(){return at<size?bytes[at++]:-1;}} input{bytes,length};
  JsonArray selectedItems;bool selectionGood=selected!=nullptr;
  if(selected){selected->clear();selectedItems=(*selected)["items"].to<JsonArray>();}
  auto metadata=[&](const char* key,size_t begin,size_t end){
    if(selected&&!std::strcmp(key,"items"))selectionGood=false;
    if(selected&&(!std::strcmp(key,"page")||!std::strcmp(key,"total")||!std::strcmp(key,"size"))){
      int64_t value;if(integerMember(bytes,begin,end,value))(*selected)[key]=value;else selectionGood=false;
    }return true;
  };
  JsonArrayStream<Input> stream(input);if(!stream.items(metadata))return false;
  size_t out=stream.position();
  const bool ok=stream.each([&](auto& row,size_t index){
    if(index)bytes[out++]=',';bytes[out++]='{';bool first=true;
    JsonObject selectedRow;if(selected)selectedRow=selectedItems.add<JsonObject>();
    const bool valid=row.fields([&](const char* key,size_t begin,size_t end){
      if(selected&&!std::strcmp(key,"id")){
        int64_t value;if(integerMember(bytes,begin,end,value))selectedRow["id"]=value;else selectionGood=false;
      }
      if(!listReplyField(key,rank))return true;
      if(!first)bytes[out++]=',';first=false;
      if(out>begin)return false;
      std::memmove(bytes+out,bytes+begin,end-begin);out+=end-begin;return true;
    });
    if(!valid)return false;bytes[out++]='}';return out<=row.position();
  });
  if(!ok)return false;bytes[out++]=']';
  const size_t suffix=stream.position();if(out>suffix||suffix>length)return false;
  if(!stream.afterItems(metadata))return false;
  if(selected&&(!selectionGood||selected->overflowed()))selected->clear();
  std::memmove(bytes+out,bytes+suffix,length-suffix);length=out+length-suffix;return true;
}
}
