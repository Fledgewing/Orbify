// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "SmallCatalogPlan.h"
#include "SmallCatalogIndex.h"
#include <map>
namespace orbify::small {
using Parameters=std::map<std::string,std::string>;
inline bool unquote(const std::string& input,std::string& out){
  out.clear();auto hex=[](char c)->int{return c>='0'&&c<='9'?c-'0':c>='a'&&c<='f'?c-'a'+10:c>='A'&&c<='F'?c-'A'+10:-1;};
  for(size_t n=0;n<input.size();++n){char c=input[n];if(c=='+')c=' ';else if(c=='%'){
    if(n+2>=input.size())return false;const int a=hex(input[n+1]),b=hex(input[n+2]);if(a<0||b<0)return false;c=char(a*16+b);n+=2;
  }if(!c)return false;out+=c;}return true;
}
struct Request {
  Parameters fields;std::string sort,order;size_t page=1,size=10,offset=0;bool buckets=false;
  uint64_t scope=0;bool series=false,smart=false;
};
inline bool request(const std::string& url,Request& result){
  const auto start=url.find("/plugin/catalog/books");if(start==std::string::npos)return false;
  const auto end=start+std::strlen("/plugin/catalog/books");if(end<url.size()&&url[end]!='?')return false;
  result={};size_t at=end+1;
  while(at<url.size()){
    const auto stop=url.find('&',at),equal=url.find('=',at);if(equal==std::string::npos||(stop!=std::string::npos&&equal>stop))return false;
    std::string name,value;if(!unquote(url.substr(at,equal-at),name)||!unquote(url.substr(equal+1,stop==std::string::npos?stop:stop-equal-1),value))return false;
    result.fields[name]=value;if(stop==std::string::npos)break;at=stop+1;
  }
  auto& q=result.fields;
  for(const auto& pair:q)if(pair.first!="page"&&pair.first!="size"&&pair.first!="offset"&&pair.first!="sort"&&pair.first!="order"&&pair.first!="buckets"&&pair.first!="format"&&pair.first!="readStatus"&&pair.first!="author"&&pair.first!="series"&&pair.first!="seriesId"&&pair.first!="libraryId"&&pair.first!="collectionId"&&pair.first!="smartScopeId"&&pair.first!="q")return false;
  if(!q["q"].empty())return false;
  result.sort=q["sort"].empty()?"recently_added":q["sort"];
  if(result.sort!="recently_added"&&result.sort!="recently_read"&&result.sort!="recently_updated"&&result.sort!="title"&&result.sort!="author"&&result.sort!="series"&&result.sort!="published")return false;
  mirror::FacetQuery query;query.sort=result.sort;query.order=q["order"];result.order=order(query);if(result.order!="asc"&&result.order!="desc")return false;
  auto number=[](const std::string& value,size_t fallback,size_t& out){
    if(value.empty()){out=fallback;return true;}uint64_t n=0;for(char c:value){if(c<'0'||c>'9'||n>(SIZE_MAX-unsigned(c-'0'))/10)return false;n=n*10+unsigned(c-'0');}out=size_t(n);return true;
  };
  if(!number(q["page"],1,result.page)||!number(q["size"],10,result.size)||!result.page||!result.size||result.size>200||result.page-1>SIZE_MAX/result.size)return false;
  if(!number(q["offset"],(result.page-1)*result.size,result.offset))return false;
  result.buckets=q["buckets"]=="1"||q["buckets"]=="true";
  if(q["seriesId"].empty()&&q["series"].compare(0,7,"series:")==0){q["seriesId"]=q["series"].substr(7);q["series"].clear();}
  result.smart=!q["smartScopeId"].empty();result.series=!result.smart&&(!q["seriesId"].empty()||!q["series"].empty());
  if(result.smart)result.scope=key("smartScopeId",q["smartScopeId"]);
  else if(result.series)result.scope=q["seriesId"].empty()?key("series",q["series"]):key("seriesId",q["seriesId"]);
  return true;
}
inline uint64_t rankKey(const std::string& sort,const std::string& direction){return key("rank",sort+":"+direction);}
inline uint64_t seriesRankKey(uint64_t scope,const std::string& direction){return mixed(scope^(direction=="asc"?0xa980f621eac4198dULL:0xcba3487c953a214fULL));}
inline uint64_t scopeKey(const mirror::FacetQuery& query){
  if(!query.smartScopeId.empty())return key("smartScopeId",query.smartScopeId);
  if(!query.seriesId.empty())return key("seriesId",query.seriesId);
  if(!query.series.empty())return key("series",query.series);
  if(!query.libraryId.empty())return key("libraryId",query.libraryId);
  if(!query.collectionId.empty())return key("collectionId",query.collectionId);
  if(!query.author.empty())return key("author",query.author);
  if(!query.readStatus.empty())return key("status",query.readStatus);
  return 0;
}
}
