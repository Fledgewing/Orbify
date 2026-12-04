// SPDX-License-Identifier: MIT
#pragma once
#include <cctype>
#include <cstdio>
#include <cstring>
#include <string_view>
namespace orbify::logging {
inline bool contains(const char* text,const char* key){
  for(;*text;++text){size_t n=0;while(key[n]&&text[n]&&std::tolower((unsigned char)text[n])==std::tolower((unsigned char)key[n]))++n;if(!key[n])return true;}return false;
}
inline bool privateText(const char* text){
  for(const auto* key:{"://","username","userkey","password","deviceid","device_id","authorization","x-auth-","server_url","user:","authkey","server url","device id","user key","ssid","key:","publickey","userid","user_id","mac:","user_key","access_token","refresh_token","client_secret"})if(contains(text,key))return true;
  for(const char* p=text;*p;++p)if(std::isdigit((unsigned char)*p)){
    const char* q=p;unsigned groups=0;
    for(;groups<4;++groups){unsigned value=0,digits=0;while(std::isdigit((unsigned char)*q)&&digits<4){value=value*10+unsigned(*q++-'0');++digits;}
      if(!digits||digits>3||value>255)break;
      if(groups<3){if(*q++!='.')break;}else return true;
    }
  }
  return false;
}
inline void redact(char* text,size_t capacity){if(privateText(text)&&capacity)std::snprintf(text,capacity,"[private network detail omitted]\n");}
// Fixed vocabulary only: never retain the origin, query, a credential or an ID.
inline const char* endpoint(std::string_view url){
  const auto scheme=url.find("://");const auto begin=scheme==std::string_view::npos?0:url.find('/',scheme+3);
  if(begin==std::string_view::npos)return "request";
  const auto path=url.substr(begin,url.find_first_of("?#",begin)-begin);
  constexpr std::string_view base="/plugin/catalog/";
  if(path.substr(0,base.size())!=base)return "request";
  const auto rest=path.substr(base.size());
  struct Endpoint {std::string_view name;const char* path;};
  constexpr Endpoint endpoints[]={{"manifest","/plugin/catalog/manifest"},{"root","/plugin/catalog/root"},
      {"dashboard","/plugin/catalog/dashboard"},{"books","/plugin/catalog/books"},{"sections","/plugin/catalog/sections"}};
  for(const auto& endpoint:endpoints){const auto word=endpoint.name;
    if(rest==word||(rest.size()>word.size()&&rest.substr(0,word.size())==word&&rest[word.size()]=='/'))return endpoint.path;
  }
  return "request";
}
}
