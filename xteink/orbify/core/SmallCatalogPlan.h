// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "Mirror.h"
namespace orbify::small {
inline bool decodeSource(const std::string& encoded,mirror::FacetQuery& query,bool& all){
  all=encoded.compare(0,5,"@all:")==0;return mirror::decodeQuery(all?encoded.substr(5):encoded,query);
}
inline std::string source(const mirror::FacetQuery& query,bool all=true){return (all?"@all:":"")+mirror::encodeQuery(query);}
inline std::string order(const mirror::FacetQuery& query){
  if(!query.order.empty())return query.order;
  return query.sort.empty()||query.sort=="recently_added"||query.sort=="recently_read"||query.sort=="recently_updated"?"desc":"asc";
}
inline bool scoped(const mirror::FacetQuery& query){return !query.author.empty()||!query.seriesId.empty()||!query.series.empty()||!query.libraryId.empty()||!query.collectionId.empty()||!query.smartScopeId.empty();}
inline bool canonical(const mirror::FacetQuery& query,bool all){return all&&mirror::canonicalDetails(query);}
inline std::string sourcePath(const mirror::FacetQuery& query,int page,bool all){
  const auto sort=query.sort.empty()?"recently_added":query.sort;
  return mirror::booksPath(query,page,100,page==1&&(sort=="title"||sort=="author"),all);
}
template<class Visit> void globalSources(const Visit& visit){
  mirror::FacetQuery query;query.sort="recently_added";
  // Preserve the previous C3 EPUB detail coverage, separately from the
  // all-format rank dataset required by SmartScope semantics.
  visit(query,false);
  for(const char* sort:{"recently_added","recently_read","recently_updated","title","author","series","published"}){
    query={};query.sort=sort;visit(query,true);query.order=order(query)=="asc"?"desc":"asc";visit(query,true);
  }
  for(const char* status:{"unread","reading","finished"}){query={};query.sort="recently_read";query.readStatus=status;visit(query,true);}
}
template<class Visit> void scopeSources(const mirror::FacetQuery& base,const Visit& visit){
  if(!base.seriesId.empty()||!base.series.empty()){
    auto query=base;query.sort="series";query.order="";query.readStatus.clear();visit(query,true);query.order="desc";visit(query,true);
  }else if(base.author.empty()){
    auto query=base;query.sort="recently_added";query.order.clear();query.readStatus.clear();visit(query,true);
  }
}
inline uint64_t discovery(size_t authors,size_t series,size_t libraries,size_t collections,size_t smart){
  auto pages=[](size_t count){return std::max<size_t>(1,(count+9)/10);};
  return 1+18+1+pages(authors)+pages(series)+pages(libraries)+pages(collections)+pages(smart)+2*series+libraries+collections+smart;
}
}
