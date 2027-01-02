// SPDX-License-Identifier: GPL-3.0-or-later
#include "SmallCatalogQuery.h"
#include <cassert>
#include <cstdio>
#include <set>
int main(){
  using namespace orbify;using namespace small;
  std::set<std::string> sources;unsigned detailSequences=0,all=0;
  globalSources([&](const mirror::FacetQuery& query,bool every){assert(sources.insert(source(query,every)).second);all+=every;detailSequences+=!every&&mirror::canonicalDetails(query);});
  assert(sources.size()==18&&all==17&&detailSequences==1);
  uint64_t oldCalls=48*(2725+1482+1),newCalls=0;
  for(unsigned n=0;n<2725+1482;++n){mirror::FacetQuery query;if(n<2725)query.author="Synthetic "+std::to_string(n);else query.seriesId=std::to_string(n);
    scopeSources(query,[&](const mirror::FacetQuery& option,bool every){assert(every);assert(option.author.empty());assert(option.sort=="series");++newCalls;});}
  assert(newCalls==2964&&oldCalls>200000&&newCalls<3000);
  assert(discovery(2725,1482,1,2,3)<3500);
  Request req;
  assert(request("/plugin/catalog/books?sort=title&author=One%20Two&format=epub&size=10&page=2&buckets=1",req));
  assert(req.fields["author"]=="One Two"&&req.order=="asc"&&req.offset==10&&req.buckets);
  assert(request("/plugin/catalog/books?series=series%3A7&sort=series&order=desc",req));assert(req.fields["seriesId"]=="7"&&req.series);
  assert(request("/plugin/catalog/books?smartScopeId=3&format=epub&author=Ignored",req)&&req.smart);
  for(const char* input:{"?page=0","?size=0","?page=184467440737095516160","?size=201","?sort=unknown","?order=bad","?author=%00","?author=%zz","?unknown=true","/9"})assert(!request(std::string("/plugin/catalog/books")+input,req));
  assert(request("/plugin/catalog/books?q=Mixed%20Author&size=10",req)&&req.fields["q"]=="Mixed Author");
  mirror::FacetQuery query;query.sort="title";bool every=false;mirror::FacetQuery decoded;
  assert(decodeSource(source(query),decoded,every)&&every&&decoded.sort=="title");
  assert(sourcePath(query,1,true).find("format=")==std::string::npos);
  assert(sourcePath(query,1,false).find("format=epub")!=std::string::npos);
  std::printf("small catalog plan: real-shape facet requests %llu -> %llu; exact server order and all-format SmartScope base\n",static_cast<unsigned long long>(oldCalls),static_cast<unsigned long long>(newCalls));
}
