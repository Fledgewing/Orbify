// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <string>
namespace orbify::bulk {
// The manifest owns complete book records. List replies supply server ranks,
// hydration/state fields and contextual series order, not another book copy.
inline const char* replyProjection(const std::string& path,bool ranksOnly=false) {
  if(path.find("/plugin/catalog/books?")==0){
    if(ranksOnly)return R"({"total":true,"size":true,"hasNext":true,"buckets":[{"key":true,"index":true}],"items":[{"id":true}]})";
    return R"({"total":true,"size":true,"hasNext":true,"buckets":[{"key":true,"index":true}],"items":[{"id":true,"seriesId":true,"seriesName":true,"seriesIndex":true,"progressPercentage":true,"lastReadAt":true,"readStatus":true,"addedAt":true,"updatedAt":true,"hasCover":true,"thumbnailUrl":true,"detailUrl":true}]})";
  }
  // Descending section ranks need only IDs. Primary metadata keeps every
  // reader field and local count/filter key, without unused preview books.
  if(path.find("/plugin/catalog/sections/")==0&&path.find("sort=name_desc")!=std::string::npos)
    return R"({"total":true,"size":true,"hasNext":true,"items":[{"id":true}]})";
  if(path.find("/plugin/catalog/sections/")==0)
    return R"({"page":true,"total":true,"size":true,"hasNext":true,"items":[{"id":true,"title":true,"count":true,"seriesId":true,"readingCount":true,"finishedCount":true}]})";
  return nullptr;
}
}
