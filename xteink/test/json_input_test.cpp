// SPDX-License-Identifier: GPL-3.0-or-later
#include "JsonInput.h"
#include "JsonArrayStream.h"
#include "BufferedReader.h"
#include <cassert>
#include <cstdio>
#include <string>
struct Memory {
 std::string value;size_t at=0,reads=0,limit;
 int read(){++reads;return at<limit?uint8_t(value[at++]):-1;}
 size_t readBytes(char* out,size_t size){size_t n=0;while(n<size){int value=read();if(value<0)break;out[n++]=char(value);}return n;}
};
int main(){
 const std::string text=R"({"items":[{"id":7,"title":"escaped \\\" and \u00e9","ignored":[1,2,3]},{"id":8,"title":"next"}],"total":2})";
 JsonDocument filter;filter["items"][0]["id"]=true;filter["items"][0]["title"]=true;filter["total"]=true;
 for(size_t cut=0;cut<=text.size();++cut){
  Memory left{text,0,0,cut},right{text,0,0,cut};JsonDocument expected,actual;
  const auto before=deserializeJson(expected,left),after=orbify::readJsonStream(actual,right);
  assert(before==after&&left.at==right.at&&expected.as<JsonVariantConst>()==actual.as<JsonVariantConst>());
  left.at=right.at=0;const auto filteredBefore=deserializeJson(expected,left,DeserializationOption::Filter(filter));
  const auto filteredAfter=orbify::readJsonStream(actual,right,filter.as<JsonVariantConst>());
  assert(filteredBefore==filteredAfter&&left.at==right.at&&expected.as<JsonVariantConst>()==actual.as<JsonVariantConst>());
 }
 Memory source{text,0,0,text.size()};orbify::JsonArrayStream<Memory> rows(source);assert(rows.items());unsigned count=0;
 assert(rows.each([&](auto& input,size_t){JsonDocument value;if(orbify::readJsonStream(value,input))return false;assert(value["id"]==7+count);++count;return true;}));assert(count==2);
 std::puts("PASS shared stream decoder: every truncation, filtered/full DOM equality, exact consumed cursors and bounded array rows");
}
