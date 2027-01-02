#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile the shipped search routing and complete page loader with host UI/network shims."""
from pathlib import Path
import os, subprocess, sys, tempfile
root=Path(__file__).resolve().parents[2]
up=Path(sys.argv[1])
source=(up/'src/activities/browser/bookorbit/BookOrbitCatalogBrowserActivity.cpp').read_text()
start=source.index('bool BookOrbitCatalogBrowserActivity::loadBooks(')
end=source.index('\nconst BookOrbitCatalogBrowserActivity::Entry*',start)
loader=source[start:end]
busy=source[source.index('void BookOrbitCatalogBrowserActivity::showBusyBeforeFetch('):source.index('void BookOrbitCatalogBrowserActivity::showLoadingBeforeFetch()')]
busy_paint=source[source.index('  if (state == BrowserState::LOADING && busyStatusOnly)'):source.index('  if (state == BrowserState::DOWNLOADING && downloadFramePainted)')]
blocking=source[source.index('  // WIFI_SELECTION:'):source.index('  if (state == BrowserState::ERROR)',source.index('  // WIFI_SELECTION:'))]
assert 'renderer.displayWindow(0, 0, pageWidth, pageHeight)' in blocking
assert 'renderer.displayBuffer()' not in blocking
launch=source[source.index('void BookOrbitCatalogBrowserActivity::launchSearch()'):source.index('#include "orbify/CatalogSearch.inc"')]
assert 'STR_ORBIFY_SEARCH_NEEDS_CONNECTION' not in launch
connect=source[source.index('bool BookOrbitCatalogBrowserActivity::connectForMiss()'):source.index('void BookOrbitCatalogBrowserActivity::markViewLoaded')]
assert 'OrbifyWifi::connect("miss"' in connect and 'BookOrbitCatalogClient::openBootSession()' in connect
client=(up/'src/network/BookOrbitCatalogClient.cpp').read_text()
assert '!orbify::search::serverReplyRequired(url, OrbifyCache::currentMode() == orbify::cache::Mode::Refresh)' in client
assert 'EntryType::SERVER_SEARCH:' in source and 'searchBookOrbit(listQuery.query);' in source
program=r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <string>
#include <string_view>
#include <vector>
#define CROSSINK_TAILNET_ORBIFY_MIRROR 1
#define LOG_INF(...) ((void)0)
#define UI_10_FONT_ID 1
#define STR_NO_ENTRIES 1
#define STR_BOOKORBIT_CATALOG_BAD_RESPONSE 2
#define STR_BOOKORBIT_CATALOG_ERROR 3
const char* tr(int){return "No entries";}
struct CatalogOpenTimer{const char* name;~CatalogOpenTimer(){}};
namespace orbify::cache {enum class Mode{Open,Refresh};}
namespace OrbifyCache {
orbify::cache::Mode mode=orbify::cache::Mode::Open;
struct ScopedMode{orbify::cache::Mode before;ScopedMode(orbify::cache::Mode m):before(mode){mode=m;}~ScopedMode(){mode=before;}};
}
namespace OrbifyHeap {bool roomForCatalog(){return true;}}
namespace OrbifyBulk {bool saved=true;bool active(){return saved;}}
constexpr int WL_CONNECTED=1;
struct Wifi{bool up=false;int status(){return up?WL_CONNECTED:0;}} WiFi;
struct BookOrbitBookQuery{std::string query,sort,readStatus;};
struct BookOrbitCatalogBook{int64_t id=0;std::string title,author,series;int addedAt=0;};
struct BookOrbitBookPage{std::vector<BookOrbitCatalogBook> books;int total=0,pageSize=2;bool hasNext=false;std::vector<int> letters;};
int savedTotal=1;
BookOrbitBookPage page(bool server,int number=1){BookOrbitBookPage p;p.total=server?1:savedTotal;
 const int start=(number-1)*p.pageSize;for(int n=start;n<std::min(p.total,start+p.pageSize);++n)
 p.books.push_back({server?9:n+3,server?"Server match":"Saved title","Saved author","",0});
 p.hasNext=start+p.pageSize<p.total;return p;}
std::vector<std::string> paints;
int connects=0,requests=0,cacheReads=0;bool connectOK=true,fetchOK=true;
namespace BookOrbitCatalogClient {
constexpr int PAGE_SIZE=2;bool lastFetchBadResponse=false;
int sessionOpens=0;void openBootSession(){++sessionOpens;}
bool fetchBooks(const BookOrbitBookQuery&,int,BookOrbitBookPage& out){++requests;assert(!paints.empty()&&paints.back()=="Searching BookOrbit...");assert(WiFi.up);assert(OrbifyCache::mode==orbify::cache::Mode::Refresh);out=page(true);return fetchOK;}
}
namespace BookOrbitCatalogListCache {
bool localReadable=true;
bool loadBooksPage(const BookOrbitBookQuery&,int number,BookOrbitBookPage& out){++cacheReads;assert(!paints.empty()&&paints.back()=="Searching...");if(!OrbifyBulk::saved||!localReadable)return false;out=page(false,number);return true;}
void saveBooksPage(const BookOrbitBookQuery&,int,const BookOrbitBookPage&){}
}
bool formatLocalDateText(char*,size_t,int){return false;}
struct BookOrbitCatalogBrowserActivity {
 enum class BrowserState{BROWSING,ERROR,LOADING};enum class NavLevel{Root,Books};enum class PageLoad{Open,Append,Prepend};enum class EntryType{BOOK,SERVER_SEARCH};
 struct Entry{EntryType type=EntryType::BOOK;int64_t bookId=0;bool onDevice=false;std::string label;
  void setTitle(std::string_view s){label=s;}void setTexts(std::string_view s,std::string_view,std::string_view,std::string_view,std::string_view){label=s;}};
 struct RenderLock{explicit RenderLock(BookOrbitCatalogBrowserActivity&){}void unlock(){}};
 bool busyStatusOnly=false,offlineSession=true,serverSearch=false,cacheFirst=true,listFreedForDownload=false,booksFromFacet=false,listIsLocal=false,listHasNext=false;
 int listPage=1,listTotal=0,listPageSize=0,topIndex=0,visibleRows=3;
 NavLevel navLevel=NavLevel::Root;BrowserState state=BrowserState::BROWSING;
 std::vector<Entry> entries;BookOrbitBookQuery listQuery;std::string listTitle,errorMessage,statusMessage;
 enum class RequestUpdateResult{Rendered};
 void requestUpdate(bool = false){}
 struct Renderer{int windows=0;int getScreenWidth(){return 480;}int getScreenHeight(){return 800;}
  void fillRect(int,int,int,int,bool){}void drawCenteredText(int,int,const char*){}
  void displayWindow(int,int,int,int h){assert(h==64);++windows;}}renderer;
 void paintBusy();
 RequestUpdateResult requestUpdateAndWait(){assert(state==BrowserState::LOADING);int before=renderer.windows;paintBusy();assert(renderer.windows==before+1);paints.push_back(statusMessage);return RequestUpdateResult::Rendered;}
 void showBusyBeforeFetch(const char*);
 void showLoadingBeforeFetch(){showBusyBeforeFetch("Loading…");}
 bool connectForMiss(){if(WiFi.up)return false;++connects;assert(!paints.empty()&&paints.back()=="Connecting...");if(!connectOK)return false;WiFi.up=true;offlineSession=false;return true;}
 void startListing(size_t){entries.clear();}
 void dropPagesBefore(int,int){}void dropPagesAfter(int,int){}
 size_t placePageRows(PageLoad load,size_t n,uint16_t){if(load==PageLoad::Open)entries.clear();size_t at=entries.size();entries.resize(at+n);return at;}
 bool bookOnDevice(int64_t,const std::string&,const std::string&,std::string&){return false;}
 void setListLetters(const std::vector<int>&){}void logPageLoad(int,bool){}void markViewLoaded(bool){}
 bool loadBooks(const BookOrbitBookQuery&,const std::string&,int,bool,PageLoad=PageLoad::Open,bool=true);
 void openBookListing(const BookOrbitBookQuery& q,const std::string& title,bool facet){
  if(!loadBooks(q,title,1,facet,PageLoad::Open,false)){showLoadingBeforeFetch();loadBooks(q,title,1,facet);}
 }
 void performSearch(const std::string&);void searchBookOrbit(const std::string&);
};
''' + 'void BookOrbitCatalogBrowserActivity::paintBusy(){\n' + busy_paint + '}\n' + busy + loader + '\n#include "CatalogSearch.inc"\n' + r'''
int main(){
 using Browser=BookOrbitCatalogBrowserActivity;
 Browser local;local.performSearch("saved");
 assert(local.state==Browser::BrowserState::BROWSING&&connects==0&&requests==0&&BookOrbitCatalogClient::sessionOpens==0);
 assert(paints.size()==1&&paints[0]=="Searching...");
 assert(local.entries.size()==2&&local.entries[0].bookId==3);
 assert(local.entries.back().type==Browser::EntryType::SERVER_SEARCH);
 assert(local.entries.back().label=="Search BookOrbit");
 connectOK=false;local.searchBookOrbit(local.listQuery.query);
 assert(connects==1&&requests==0&&local.entries[0].bookId==3);
 assert(local.entries.back().label=="Couldn't connect to BookOrbit");
 assert(local.state==Browser::BrowserState::BROWSING&&local.offlineSession);
 connectOK=true;local.searchBookOrbit(local.listQuery.query);
 assert(connects==2&&requests==1&&local.entries.size()==1&&local.entries[0].bookId==9&&!local.offlineSession&&BookOrbitCatalogClient::sessionOpens==1);
 // The action participates only in UI paging; the backend page size stays fixed.
 savedTotal=5;WiFi.up=false;Browser paged;connects=requests=0;
 paged.performSearch("saved");assert(paged.listTotal==8&&paged.listPageSize==3&&paged.entries.size()==3);
 assert(paged.entries[0].bookId==3&&paged.entries.back().type==Browser::EntryType::SERVER_SEARCH);
 assert(paged.loadBooks(paged.listQuery,paged.listTitle,2,false,Browser::PageLoad::Append,false));
 assert(paged.entries[3].bookId==5&&paged.entries[5].type==Browser::EntryType::SERVER_SEARCH);
 assert(paged.loadBooks(paged.listQuery,paged.listTitle,3,false,Browser::PageLoad::Append,false));
 assert(paged.entries[6].bookId==7&&paged.entries[7].type==Browser::EntryType::SERVER_SEARCH);
 assert(connects==0&&requests==0&&!paged.listHasNext);
 savedTotal=0;Browser noMatches;noMatches.performSearch("absent");
 assert(noMatches.entries.size()==1&&noMatches.entries[0].label=="Search BookOrbit");
 assert(noMatches.state==Browser::BrowserState::BROWSING&&connects==0&&requests==0);
 savedTotal=1;
 // An unreadable mirror also falls back to the existing connection helper.
 BookOrbitCatalogListCache::localReadable=false;Browser unreadable;unreadable.performSearch("saved");
 assert(connects==1&&requests==1&&unreadable.entries[0].bookId==9);
 BookOrbitCatalogListCache::localReadable=true;
 // With no mirror the first search connects and requests server results.
 connects=requests=cacheReads=0;WiFi.up=false;OrbifyBulk::saved=false;
 Browser empty;empty.performSearch("remote");
 assert(connects==1&&requests==1&&cacheReads==0&&empty.entries[0].bookId==9);
 // A live session always searches the server, even with a matching saved query.
 connects=requests=cacheReads=0;OrbifyBulk::saved=true;
 Browser live;live.offlineSession=false;live.performSearch("saved");
 assert(connects==0&&requests==1&&cacheReads==0&&live.entries[0].bookId==9);
 // Wi-Fi can be on from another sync while this browser still shows saved data.
 connects=requests=0;BookOrbitCatalogClient::sessionOpens=0;
 Browser radioOn;radioOn.performSearch("saved");assert(requests==0&&BookOrbitCatalogClient::sessionOpens==0);
 radioOn.searchBookOrbit(radioOn.listQuery.query);
 assert(connects==0&&requests==1&&BookOrbitCatalogClient::sessionOpens==1&&radioOn.entries[0].bookId==9);
 // No mirror, failed connection: one plain error and no HTTP request.
 connects=requests=0;WiFi.up=false;OrbifyBulk::saved=false;connectOK=false;
 Browser failed;failed.performSearch("remote");
 assert(connects==1&&requests==0&&failed.state==Browser::BrowserState::ERROR);
 assert(failed.errorMessage=="Couldn't connect to BookOrbit");
 // Failure after Wi-Fi connected (including tunnel/server failure) retains results.
 connects=requests=0;WiFi.up=false;OrbifyBulk::saved=true;connectOK=true;
 Browser tunnel;tunnel.performSearch("saved");fetchOK=false;tunnel.searchBookOrbit(tunnel.listQuery.query);
 assert(connects==1&&tunnel.entries[0].bookId==3&&tunnel.offlineSession);
 assert(tunnel.state==Browser::BrowserState::BROWSING&&tunnel.entries.back().label=="Couldn't connect to BookOrbit");
 std::puts("PASS search: saved/no connect; no mirror/connect/server; failure keeps results; retry; live bypasses cache; tunnel failure");
}
'''
with tempfile.TemporaryDirectory() as directory:
 path=Path(directory);(path/'test.cpp').write_text(program)
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-Wall','-Wextra','-I'+str(root/'xteink/orbify'),str(path/'test.cpp'),'-o',str(path/'test')],check=True)
 subprocess.run([str(path/'test')],check=True)
