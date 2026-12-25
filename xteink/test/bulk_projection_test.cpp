// SPDX-License-Identifier: GPL-3.0-or-later
#include "BulkProjection.h"
#include <ArduinoJson.h>
#include "TestSupport.h"
int main(){
 JsonDocument source;source["total"]=10020;source["size"]=100;source["hasNext"]=true;
 auto row=source["items"].add<JsonObject>();row["id"]=7;row["title"]="manifest owns this";
 for(const char* field:{"seriesId","seriesName","seriesIndex","progressPercentage","lastReadAt","readStatus","addedAt","updatedAt","hasCover","thumbnailUrl","detailUrl"})row[field]="retained";
 row["count"]=42;row["readingCount"]=3;row["finishedCount"]=5;
 row["unusedSynopsis"]=std::string(100000,'x');row["previewBooks"][0]["id"]=8;
 source["buckets"][0]["key"]="A";source["buckets"][0]["index"]=4;
 std::string bytes;serializeJson(source,bytes);
 for(const char* path:{"/plugin/catalog/books?sort=title","/plugin/catalog/books?libraryId=1","/plugin/catalog/books?seriesId=1","/plugin/catalog/books?readStatus=reading","/plugin/catalog/books?ids=7"}){
  JsonDocument filter,out;const auto* spec=orbify::bulk::replyProjection(path);CHECK(spec);if(spec){CHECK(!deserializeJson(filter,spec));}else filter.set(true);CHECK(!deserializeJson(out,bytes,DeserializationOption::Filter(filter)));
  CHECK(out["total"]==10020);CHECK(out["size"]==100);CHECK(out["hasNext"]==true);CHECK(out["items"][0]["id"]==7);CHECK(out["buckets"][0]["key"]=="A");CHECK(out["buckets"][0]["index"]==4);
  for(const char* field:{"seriesId","seriesName","seriesIndex","progressPercentage","lastReadAt","readStatus","addedAt","updatedAt","hasCover","thumbnailUrl","detailUrl"})CHECK(out["items"][0][field]=="retained");
  CHECK(out["items"][0]["unusedSynopsis"].isNull());CHECK(out["items"][0]["title"].isNull());CHECK(out["items"][0]["previewBooks"].isNull());CHECK(measureJson(out)<1024);
 }
 const auto* desc=orbify::bulk::replyProjection("/plugin/catalog/sections/series?sort=name_desc&size=100");CHECK(desc);JsonDocument filter,out;if(desc){CHECK(!deserializeJson(filter,desc));}else filter.set(true);CHECK(!deserializeJson(out,bytes,DeserializationOption::Filter(filter)));CHECK(out["items"][0].size()==1);CHECK(out["items"][0]["id"]==7);CHECK(out["hasNext"]==true);
 const auto* ranks=orbify::bulk::replyProjection("/plugin/catalog/books?sort=title",true);
 CHECK(ranks);CHECK(!deserializeJson(filter,ranks));CHECK(!deserializeJson(out,bytes,DeserializationOption::Filter(filter)));
 CHECK(out["items"][0].size()==1);CHECK(out["items"][0]["id"]==7);CHECK(out["total"]==10020);
 CHECK(out["buckets"][0]["key"]=="A");CHECK(out["buckets"][0]["index"]==4);
 for(const char* path:{"/plugin/catalog/sections/series?size=100","/plugin/catalog/sections/authors?size=100","/plugin/catalog/sections/collections?size=100"}){
  const auto* spec=orbify::bulk::replyProjection(path);CHECK(spec);CHECK(!deserializeJson(filter,spec));CHECK(!deserializeJson(out,bytes,DeserializationOption::Filter(filter)));
  CHECK(out["items"][0]["id"]==7&&out["items"][0]["title"]=="manifest owns this");
  CHECK(out["items"][0]["count"]==42&&out["items"][0]["readingCount"]==3&&out["items"][0]["finishedCount"]==5);
  CHECK(out["items"][0]["seriesId"]=="retained");CHECK(out["items"][0]["previewBooks"].isNull());CHECK(out["items"][0]["unusedSynopsis"].isNull());CHECK(measureJson(out)<1024);
 }
 for(const char* path:{"/plugin/catalog/manifest?size=200","/plugin/catalog/dashboard","/plugin/catalog/root"})CHECK(!orbify::bulk::replyProjection(path));
 return report("bulk reply projection");
}
