// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <ArduinoJson.h>
#include <string_view>
namespace orbify::search {
// ASCII case folding preserves UTF-8 bytes: non-ASCII text matches literally.
// No copy of a title/author and no catalog-sized result allocation.
inline unsigned char fold(unsigned char c) { return c >= 'A' && c <= 'Z' ? c + ('a'-'A') : c; }
inline bool contains(std::string_view text, std::string_view query) {
  if(query.size()>text.size())return false;
  for(size_t at=0;at<=text.size()-query.size();++at){
    size_t n=0;while(n<query.size()&&fold(text[at+n])==fold(query[n]))++n;
    if(n==query.size())return true;
  }
  return false;
}
// An explicit live search cannot silently replace a failed server response
// with an older exact-query reply. Ordinary browsing retains its fallback.
inline bool serverReplyRequired(std::string_view url, bool refreshing) {
  if(!refreshing)return false;
  for(const auto marker:{std::string_view("?q="),std::string_view("&q=")}) {
    const auto at=url.find(marker);
    if(at!=std::string_view::npos&&at+marker.size()<url.size()&&url[at+marker.size()]!='&')return true;
  }
  return false;
}
inline bool matches(JsonVariantConst row, std::string_view query) {
  if(contains(row["title"] | "",query))return true;
  for(JsonVariantConst author:row["authors"].as<JsonArrayConst>())
    if(contains(author | "",query))return true;
  return contains(row["author"] | "",query);
}
} // namespace orbify::search
