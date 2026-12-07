#!/usr/bin/env python3
"""Execute the production count selection and HAL display paths with divergent clocks."""
from pathlib import Path
import re, subprocess, sys, tempfile
up=Path(sys.argv[1]); core=Path(__file__).resolve().parents[1]/'orbify/core'
browser=(up/'src/activities/browser/bookorbit/BookOrbitCatalogBrowserActivity.cpp').read_text()
clock=(up/'lib/hal/HalClock.cpp').read_text()
runner=(Path(__file__).resolve().parents[1]/'orbify/RefreshRunner.cpp').read_text()
ui=(up/'src/components/themes/bookorbit/BookOrbitHomeUi.cpp').read_text()
# Count selection is the real expression passed to the indicator, not a mirrored formula.
expr=re.search(r'const int scrollTotal = (.*?);',browser,re.S).group(1)
method=clock[clock.index('bool HalClock::formatCurrentTime('):clock.index('bool HalClock::formatCurrentDate(')]
source='''#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <cstdlib>
#include <cstring>
#include "ListExtent.h"
#include "RefreshTime.h"
time_t fakeTime = 1796540040; // 2026-12-06 06:54 UTC / Dec 5 22:54 PST
#define time(...) fakeTime
bool systemClockIsSet(){return true;}
struct HalClock {bool _available=true;bool formatTime(char* b,size_t n,uint8_t,bool)const{snprintf(b,n,"17:54");return true;}
bool formatCurrentTime(char*,size_t,uint8_t,bool)const;};
'''+method+'''
enum class NavLevel {Books,FacetList};
int main(){
 int failed=0; char text[16]; HalClock h;h.formatCurrentTime(text,sizeof(text),16,false);
 if(strcmp(text,"22:54")){fprintf(stderr,"Home must use synchronized UTC, not stale RTC: %s\\n",text);++failed;}
 struct Row {time_t utc;uint8_t offset;const char* label;};
 for(const auto& row : {Row{1772963940,16,"01:59"},Row{1772964000,20,"03:00"},
                       Row{1793523540,20,"01:59"},Row{1793523600,16,"01:00"},
                       Row{1782888840,20,"23:54"}}) {
   fakeTime=row.utc;h.formatCurrentTime(text,sizeof(text),row.offset,false);
   if(strcmp(text,row.label))++failed;
   if(orbify::refresh::timeLabel(row.utc,row.utc,row.offset,true).text!=row.label)++failed;
 }
 int end=20,listTotal=1000,facetTotal=500,visibleRows=8;
 auto loadedEnd=[&]{return end;};bool more=true;auto hasMorePages=[&]{return more;};
 for(auto navLevel:{NavLevel::Books,NavLevel::FacetList}) {
 const int scrollTotal = '''+expr+''';
 if(scrollTotal!=(navLevel==NavLevel::Books?1000:500)){fprintf(stderr,"Scrollbar lost known total\\n");++failed;}
 }
 facetTotal=-1;auto navLevel=NavLevel::FacetList;
 const int scrollTotal = '''+expr+''';
 if(scrollTotal<=end){fprintf(stderr,"Unknown list falsely ends\\n");++failed;} // unknown continuation must never put thumb at end
 return failed?1:0;
}
'''
# The pre-fix expression has no helper include; omit it so failures exercise old behavior.
if not (core/'ListExtent.h').exists():source=source.replace('#include "ListExtent.h"','')
with tempfile.TemporaryDirectory() as d:
 p=Path(d);(p/'test.cpp').write_text(source)
 subprocess.run(['c++','-std=c++17','-I'+str(core),str(p/'test.cpp'),'-o',str(p/'test')],check=True)
 display_ok=subprocess.run([str(p/'test')]).returncode==0
# Run the Home banner's production selector with a completed result, then leave/reenter.
new='OrbifyMirror::homeStatusLine()' in ui
if new:
    start=runner.index('void homeViewClosed() {')
    end=runner.index('std::string statusLine() {',start)
    methods=runner[start:end]
else:
    methods='void homeViewClosed() {}\nstd::string homeStatusLine(){return statusLine();}\n'
banner='''#include <mutex>
#include <string>
#include <cstdint>
#include <cstdio>
#include "SuccessNotice.h"
std::mutex stateMutex;
struct {bool complete=true;} state;
orbify::refresh::SuccessNotice successNotice;
uint32_t tick=0;
uint32_t millis(){return tick;}
enum { STR_ORBIFY_DONE };
const char* tr(int){return "Full refresh done";}
std::string statusLine(){return "Full refresh done at 01:48";}
'''+methods+'''
int main(){
 if(!homeStatusLine().empty()){puts("Old success reannounced on boot");return 1;}
 successNotice.completed();
 if(homeStatusLine()!=tr(STR_ORBIFY_DONE)){puts("Home confirmation overlaps the clock with a second timestamp");return 2;}
 if(statusLine().find("01:48")==std::string::npos)return 6;
 homeViewClosed();
 if(!homeStatusLine().empty()){puts("Success reappeared on next Home");return 3;}
 successNotice.completed();if(homeStatusLine().empty())return 4;
 tick=15000;if(!homeStatusLine().empty()){puts("Success never expired");return 5;}
 return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
 p=Path(d);(p/'banner.cpp').write_text(banner)
 subprocess.run(['c++','-std=c++17','-I'+str(core),str(p/'banner.cpp'),'-o',str(p/'banner')],check=True)
 banner_ok=subprocess.run([str(p/'banner')]).returncode==0
# Execute the real facet-cache field selection with a pre-upgrade page that
# lacks total/size, while the catalog root still has the category counts.
cache=(up/'src/activities/browser/bookorbit/BookOrbitCatalogListCache.cpp').read_text()
start=cache.index('  outPage = BookOrbitFacetPage{};',cache.index('bool loadFacetPage('))
fields=cache[start:cache.index('  for (JsonObjectConst',start)]
cache_source=r"""#include <map>
#include <string>
#include <cstdio>
struct BookOrbitFacetPage {int page=1,total=-1,pageSize=0;bool hasNext=false;};
struct BookOrbitCatalogCounts {int libraries=0,authors=500,series=200,collections=30,smartScopes=6;};
bool countsAvailable=true;
bool loadCatalogCounts(BookOrbitCatalogCounts& out){out=BookOrbitCatalogCounts{};return countsAvailable;}
struct Cell {bool present;int value;template<class T>T operator|(T fallback)const{return present?T(value):fallback;}};
struct Document {std::map<std::string,int> values;Cell operator[](const char* key){auto i=values.find(key);return {i!=values.end(),i!=values.end()?i->second:0};}} doc;
void load(const std::string& sectionId,int page,BookOrbitFacetPage& outPage){
"""+fields+r"""}
int main(){
 int failed=0;BookOrbitFacetPage out;
 doc.values={{"page",2},{"hasNext",1}};
 for(const auto& entry:std::map<std::string,int>{{"libraries",0},{"authors",500},{"series",200},{"collections",30},{"smart-scopes",6}}){
  load(entry.first,2,out);
  if(out.total!=entry.second){puts("Old facet page lost the known root count");++failed;}
 }
 doc.values["total"]=42;load("authors",2,out);if(out.total!=42)++failed;
 doc.values.erase("total");load("unknown-section",2,out);if(out.total!=-1)++failed;
 countsAvailable=false;load("authors",2,out);if(out.total!=-1)++failed;
 return failed?1:0;
}
"""
with tempfile.TemporaryDirectory() as d:
 p=Path(d);(p/'cache.cpp').write_text(cache_source)
 subprocess.run(['c++','-std=c++17',str(p/'cache.cpp'),'-o',str(p/'cache')],check=True)
 cache_ok=subprocess.run([str(p/'cache')]).returncode==0
# Use the real navigation argument and title formatter: a root badge is not a
# second total, and must disappear when only an unknown continuation is available.
plain_title=re.search(r'std::string titleWithoutBadge\(const Entry& entry\) \{.*?\n\}',browser,re.S).group(0)
open_titles=re.findall(r'loadFacetEntries\(std::string\(entry.sectionId\(\)\), (.+?), 1',browser)
assert len(open_titles)==2
heading=re.search(r'return facetTitle \+ (.*?);',browser).group(1)
header_source="""#include <string>
#include <string_view>
#include <initializer_list>
#include <cstdio>
struct Entry {int badgeAt=7; std::string value="Authors (12)";
 std::string_view title()const{return value;}};
"""+plain_title+"""
std::string facetTitle;int facetTotal;bool hasMorePages(){return true;}
std::string header(){return facetTitle + """+heading+""";}
int main(){Entry entry;
 for(const auto& title:std::initializer_list<std::string>{"""+','.join(open_titles)+"""}){
  facetTitle=title;facetTotal=500;
  if(header()!="Authors (500)"){puts("Root badge became a second list total");return 1;}
  facetTotal=-1;
  if(header()!="Authors · …"){puts("Unknown list retained a misleading root count");return 2;}
 }
 return 0;
}
"""
with tempfile.TemporaryDirectory() as d:
 p=Path(d);(p/'heading.cpp').write_text(header_source)
 subprocess.run(['c++','-std=c++17',str(p/'heading.cpp'),'-o',str(p/'heading')],check=True)
 header_ok=subprocess.run([str(p/'heading')]).returncode==0
assert display_ok and banner_ok and cache_ok and header_ok, 'device 1108 regression'

print('PASS device 1108 production clock, scrollbar and Home notice paths')
