// SPDX-License-Identifier: GPL-3.0-or-later
// @fixture catalog/bulk-refresh/catalog.json
#include "BulkRefresh.h"
#include "BulkCatalog.h"
#include "CatalogWindow.h"
#include "HeapBudget.h"
#include <sstream>
#include <fstream>
#include <tuple>
#include "TestSupport.h"
#include <filesystem>

struct MemoryFiles : orbify::bulk::Files {
  std::map<std::string,std::string> files;
  bool failWrites=false, failRoom=false;
  std::function<void(const std::string&)> onWrite,onRead;
  std::function<void(size_t)> onRoom;
  std::function<void()> onCommit;
  bool batching=false;unsigned looseRows=0;
  bool beginBatch()override{if(batching)return false;batching=true;return true;}
  bool endBatch()override{if(!batching)return false;if(onCommit)onCommit();batching=false;return true;}
  void abortBatch()override{batching=false;}
  uint32_t clock=1700000000;
  uint32_t now() const override {return clock;}
  bool room(size_t n) override {if(onRoom)onRoom(n);return !failRoom;}
  bool read(const std::string& p,std::string& out) override {if(onRead)onRead(p);auto at=files.find(p);if(at==files.end())return false;out=at->second;return true;}
  size_t size(const std::string& p)override{auto at=files.find(p);return at==files.end()?0:at->second.size();}
  bool readRange(const std::string& p,void* out,size_t offset,size_t n)override{
    if(onRead)onRead(p);auto at=files.find(p);
    if(at==files.end()||offset>at->second.size()||n>at->second.size()-offset)return false;
    if(n)std::memcpy(out,at->second.data()+offset,n);return true;
  }
  bool write(const std::string& p,const std::string& s) override {if(failWrites)return false;if(!batching&&(p.find("/books/")!=std::string::npos||(p.find("/secondary/")!=std::string::npos&&p.substr(p.size()-4)!="/ids")))++looseRows;files[p]=s;if(onWrite)onWrite(p);return true;}
  bool exists(const std::string& p) override {return files.count(p);}
  // PageJournal's shelf: keys present at shelve time read as absent until unshelve.
  std::map<std::string,std::string> stash;unsigned shelves=0;
  bool shelve(const std::string& p) override {++shelves;for(auto at=files.lower_bound(p);at!=files.end()&&at->first.compare(0,p.size(),p)==0;){stash.insert(*at);at=files.erase(at);}return true;}
  bool unshelve() override {for(auto& kv:stash)files.insert(kv);stash.clear();return true;}
  bool erase(const std::string& p) override {for(auto at=stash.begin();at!=stash.end();)if(at->first==p||at->first.find(p)==0)at=stash.erase(at);else ++at;for(auto at=files.begin();at!=files.end();)if(at->first==p||at->first.find(p)==0)at=files.erase(at);else ++at;return true;}
};
static std::map<std::string,std::string> params(const std::string& p) {
  std::map<std::string,std::string> q;auto at=p.find('?');if(at==std::string::npos)return q;
  while(++at<p.size()){auto end=p.find('&',at);auto pair=p.substr(at,end-at);auto eq=pair.find('=');q[pair.substr(0,eq)]=eq==std::string::npos?"":pair.substr(eq+1);if(end==std::string::npos)break;at=end;}return q;
}
int main(int argc, char** argv) {
  if (argc < 2) return 2;
  CHECK(orbify::bulk::compatibleOwner("fixture|bulk-v1","fixture|bulk-v2"));
  CHECK(orbify::bulk::compatibleOwner("fixture|bulk-v2","fixture|bulk-v2"));
  CHECK(!orbify::bulk::compatibleOwner("other|bulk-v1","fixture|bulk-v2"));
  CHECK(!orbify::bulk::compatibleOwner("fixture|bulk-v3","fixture|bulk-v2"));
  JsonDocument source, filter, projected;
  deserializeJson(source,R"({"sections":[{"section":"series","title":"Series","unused":7}],"total":1})");
  filter["sections"][0]["section"]=true; filter["sections"][0]["title"]=true; filter["total"]=true;
  orbify::bulk::project(source.as<JsonVariantConst>(),filter.as<JsonVariantConst>(),projected.to<JsonVariant>());
  CHECK(projected["sections"][0]["section"]=="series");
  CHECK(projected["sections"][0]["title"]=="Series");
  CHECK(projected["sections"][0]["unused"].isNull()); CHECK(projected["total"]==1);
  JsonDocument fx;
  CHECK(loadJsonFile((std::filesystem::path(argv[1]).parent_path() / "catalog/bulk-refresh/catalog.json").string().c_str(), fx));
  const auto books = fx["manifest"].as<JsonArrayConst>();
  const auto rows = fx["rows"].as<JsonArrayConst>();
  CHECK(books.size() == rows.size());
  std::map<int64_t, size_t> primary;
  for (JsonObjectConst row : rows) ++primary[row["seriesId"].as<int64_t>()];
  unsigned extra = 0;
  for (JsonObjectConst series : fx["sections"]["series"].as<JsonArrayConst>()) {
    const auto id = series["seriesId"].as<int64_t>();
    if (orbify::bulk::needsSecondary(primary[id], series["count"].as<size_t>())) ++extra;
  }
  CHECK(extra == 1);
  CHECK(!orbify::bulk::reconcileSecondary(true, 5, 5, false));
  CHECK(orbify::bulk::reconcileSecondary(true, 5, 5, true));
  CHECK(orbify::bulk::reconcileSecondary(true, 5, 4, false));
  CHECK(orbify::bulk::status("on_hold") == "reading");
  CHECK(orbify::bulk::status("skimmed") == "finished");
  orbify::bulk::ManifestCursor cursor;
  JsonDocument page;
  page["items"].to<JsonArray>(); page["hasNext"] = true; page["nextCursor"] = "opaque-1";
  std::string error;
  CHECK(cursor.accept(page.as<JsonVariantConst>(), error));
  CHECK(!cursor.accept(page.as<JsonVariantConst>(), error));
  page["restartRequired"] = true;
  CHECK(cursor.accept(page.as<JsonVariantConst>(), error));
  CHECK(cursor.cursor.empty());
  CHECK(!cursor.accept(page.as<JsonVariantConst>(), error));
  orbify::bulk::Progress progress;
  progress.phase(60); progress.phase(20); CHECK(progress.shown == 60);
  progress.publishBase(); CHECK(progress.basePublished && progress.shown == 90);
  progress.finish(false); CHECK(!progress.complete && progress.shown < 100);
  progress.finish(true); CHECK(progress.complete && progress.shown == 100);
  MemoryFiles disk;
  orbify::bulk::Catalog catalog(disk);
  bool baseReady=false;
  auto fetch=[&](const std::string& path,JsonDocument& out) {
    auto q=params(path);
    if(!q["seriesId"].empty()||!q["series"].empty())CHECK(baseReady);
    const size_t size=q["size"].empty()?100:std::stoul(q["size"]);const size_t page=q["page"].empty()?1:std::stoul(q["page"]);
    std::vector<JsonObjectConst> selected;
    if(path.find("/manifest?")!=std::string::npos) {
      size_t offset=q["cursor"].empty()?0:std::stoul(q["cursor"]);
      auto items=out["items"].to<JsonArray>();for(size_t i=offset;i<std::min(offset+size,books.size());++i)items.add(books[i]);
      out["hasNext"]=offset+size<books.size();if(offset+size<books.size())out["nextCursor"]=std::to_string(offset+size);return true;
    }
    if(path.find("/sections/")!=std::string::npos && path.find("/dashboard/")==std::string::npos) {
      const auto start=path.find("/sections/")+10;const auto section=path.substr(start,path.find('?',start)-start);
      for(JsonObjectConst row:fx["sections"][section].as<JsonArrayConst>())selected.push_back(row);
      if(q["sort"]=="name_desc")std::reverse(selected.begin(),selected.end());
    } else if(path.find("/books?")!=std::string::npos) {
      for(JsonObjectConst row:rows) {
        bool include=true;
        for(const char* key:{"libraryId","collectionId","smartScopeId","seriesId"})if(!q[key].empty()) {
          include=false;for(JsonVariantConst id:fx["memberships"][std::string(key)+":"+q[key]].as<JsonArrayConst>())if(id==row["id"])include=true;
        }
        if(!q["readStatus"].empty() && orbify::bulk::status(row["readStatus"]|"")!=q["readStatus"])include=false;
        if(q.count("ids") && row["id"].as<int64_t>()!=std::stoll(q["ids"]))include=false;
        if(include)selected.push_back(row);
      }
      auto ranks=fx["ranks"][q["sort"]+":"+q["order"]].as<JsonArrayConst>();
      auto rank=[&](JsonObjectConst row){size_t i=0;for(JsonVariantConst id:ranks){if(id==row["id"])return i;++i;}return size_t(row["id"].as<int64_t>());};
      if(ranks.size())std::sort(selected.begin(),selected.end(),[&](auto a,auto b){return rank(a)<rank(b);});
      else if(q["order"]=="desc")std::reverse(selected.begin(),selected.end());
      if(!q["seriesId"].empty() || !q["series"].empty()) {
        std::stable_sort(selected.begin(),selected.end(),[&](auto a,auto b){
          auto ix=[&](auto row){JsonVariantConst c=fx["secondary_context"]["seriesId:"+(q["seriesId"].empty()?"202":q["seriesId"])+":"+row["id"].template as<std::string>()];return std::stod(c.isNull()?row["seriesIndex"].template as<std::string>():c["seriesIndex"].template as<std::string>());};return ix(a)<ix(b);
        });
      }
    } else return path.find("/books/")==std::string::npos;
    auto items=out["items"].to<JsonArray>();out["total"]=selected.size();
    for(size_t i=(page-1)*size;i<std::min(page*size,selected.size());++i) {
      auto row=items.add<JsonObject>();row.set(selected[i]);
      if(!q["seriesId"].empty() || !q["series"].empty()) {JsonVariantConst c=fx["secondary_context"]["seriesId:"+(q["seriesId"].empty()?"202":q["seriesId"])+":"+selected[i]["id"].as<std::string>()];if(!c.isNull())for(JsonPairConst f:c.as<JsonObjectConst>())row[f.key()].set(f.value());}
    }
    return true;
  };
  const auto started=disk.clock;
  std::vector<unsigned> shown;
  unsigned rankPages=0;
  CHECK(catalog.refresh("account-device-variant",[&](const std::string& path,JsonDocument& out){
    const bool ok=fetch(path,out);
    if(catalog.ranksOnlyRequest){
      ++rankPages;CHECK(path.find("sort=")!=std::string::npos);CHECK(path.find("readStatus=")==std::string::npos);
      for(JsonObject row:out["items"].as<JsonArray>()){const auto id=row["id"].as<int64_t>();row.clear();row["id"]=id;}
    }
    return ok;
  },[]{return false;},[&](unsigned p){shown.push_back(p);disk.clock=started+300;if(p>=85)baseReady=true;
    if(p>=85&&p<100)CHECK(!disk.exists("bulk/active"));
    if(p==100){orbify::bulk::Catalog offline(disk);JsonDocument base;CHECK(offline.reply("/plugin/catalog/books?sort=title&size=100",base));CHECK(base["items"].size()==8);}
  }));
  CHECK(rankPages>0);
  if(!catalog.error.empty())std::printf("engine error: %s\n",catalog.error.c_str());
  CHECK(catalog.stats.seriesRequests==2);
  CHECK(disk.looseRows==0);
  // Manifest rows are one durable page, not two synced files per row.
  {
    MemoryFiles batched;unsigned payloads=0,metadataPercent=0,authorReads=0,manifestReads=0;bool inspected=false,sawMetadataAdvance=false;
    batched.onWrite=[&](const std::string& path){if(path.find("/manifest/pages/")!=std::string::npos)++payloads;};
    batched.onRead=[&](const std::string& path){if(path.find("bulk/a/sections/authors/")==0)++authorReads;if(path.find("bulk/a/manifest/pages/")==0)++manifestReads;};
    orbify::bulk::Catalog run(batched);
    CHECK(run.refresh("batch-fixture",[&](const std::string& path,JsonDocument& out){
      if(path.find("/sections/")!=std::string::npos&&metadataPercent>4)sawMetadataAdvance=true;
      if(!inspected && path.find("/manifest?")==std::string::npos && path.find("size=1&")==std::string::npos){
        inspected=true;CHECK(payloads==1);CHECK(batched.exists("bulk/a/manifest.index"));
        for(const auto& file:batched.files)CHECK(file.first.find("/books/")==std::string::npos);
      }
      return fetch(path,out);
    },[]{return false;},[&](unsigned value){metadataPercent=value;if(value>=85)baseReady=true;}));
    CHECK(inspected);
    std::printf("manifest hydration: reads=%u books=%zu\n",manifestReads,books.size());
    CHECK(manifestReads<=2); // One bounded read-ahead, rather than per-book SD reads.
    CHECK(authorReads==fx["sections"]["authors"].size()); // Count ranks reuse one scan; final contextual rebuild touches only series.
    CHECK(sawMetadataAdvance); // Metadata saving must advance past the manifest endpoint before all lists finish.
    // Power loss at each durable page boundary must replay safely. The active
    // generation never points at an incomplete new page/index/checkpoint.
    for(const char* boundary:{"manifest/pages/0","manifest.index","ids","manifest.state"}){
      MemoryFiles interrupted;bool stopped=false,armed=true;
      interrupted.onWrite=[&](const std::string& path){if(armed&&path==std::string("bulk/a/")+boundary){stopped=true;armed=false;}};
      orbify::bulk::Catalog crash(interrupted);
      CHECK(!crash.refresh("batch-crash",fetch,[&]{return stopped;},[](unsigned){}));
      CHECK(!interrupted.exists("bulk/active"));stopped=false;interrupted.onWrite={};
      orbify::bulk::Catalog resumed(interrupted);
      const bool resumedOk=resumed.refresh("batch-crash",fetch,[]{return false;},[&](unsigned value){if(value>=85)baseReady=true;});
      CHECK_NAMED((std::string(boundary)+": "+resumed.error).c_str(),resumedOk);
      JsonDocument detail;CHECK(resumed.reply("/plugin/catalog/books/1",detail));CHECK(detail["id"]==1);
    }
  }
  {
    MemoryFiles legacy=disk;
    legacy.erase("bulk/a/manifest/pages/");legacy.erase("bulk/a/manifest.index");
    for(JsonObjectConst row:books){
      const auto id=row["id"].as<int64_t>();const auto leaf=std::to_string(uint64_t(id)&255)+"/"+std::to_string(id);
      CHECK(legacy.writeJson("bulk/a/manifest/"+leaf,row));
      if(!legacy.exists("bulk/a/books/"+leaf+".json"))CHECK(legacy.writeJson("bulk/a/books/"+leaf+".json",row));
    }
    orbify::bulk::Catalog installed(legacy);JsonDocument item;
    CHECK(installed.reply("/plugin/catalog/books/1",item));CHECK(item["id"]==1);
  }
  std::string finished;CHECK(disk.read("bulk/a/at",finished));CHECK(finished==std::to_string(started+300));
  CHECK(catalog.stats.listsDone==catalog.stats.listsTotal);
  CHECK(std::is_sorted(shown.begin(),shown.end()) && shown.back()==100);
  for(JsonObjectConst window:fx["windows"].as<JsonArrayConst>()) {
    JsonDocument out;const auto path=std::string("/plugin/catalog/books?")+(window["query"]|"")+"&size=100";
    CHECK_NAMED(path.c_str(),catalog.reply(path,out));
    std::vector<int64_t> actual,expected;for(JsonObjectConst row:out["items"].as<JsonArrayConst>())actual.push_back(row["id"]);for(JsonVariantConst id:window["ids"].as<JsonArrayConst>())expected.push_back(id);
    CHECK_NAMED(path.c_str(),actual==expected);
    for(size_t offset=0;offset<=expected.size()+1;++offset) {
      JsonDocument later;CHECK(catalog.reply(path+"&offset="+std::to_string(offset)+"&size=1",later));
      CHECK(later["items"].size()==(offset<expected.size()?1:0));
      if(offset<expected.size())CHECK(later["items"][0]["id"]==expected[offset]);
    }
  }
  // Every finite family in the shared browse inventory is evaluated with the
  // transport detached. The reference selects records independently, then uses
  // server fixture ranks for keys the server does not project.
  size_t identities=0;
  const std::vector<std::pair<std::string,std::string>> bases={{"",""},{"author","Author A"},{"author","Author B"},{"seriesId","101"},{"seriesId","202"},{"series","series:202"},{"series","Shared name"},{"collectionId","7"},{"libraryId","1"},{"smartScopeId","9"}};
  for(const auto& base:bases)for(const char* library:{"","1"})for(const char* format:{"","epub","pdf","cbz","cbr","mobi","azw3","fb2","djvu","txt"})for(const char* state:{"","reading","finished","unread"})for(const char* sort:{"title","author","series","published","recently_read","recently_added","recently_updated"})for(const char* dir:{"asc","desc"})for(bool local:{false,true}) {
    std::map<std::string,std::string> q={{"sort",sort},{"order",dir}};
    if(!base.first.empty())q[base.first]=base.second;
    if(*library)q["libraryId"]=library;if(*format)q["format"]=format;if(*state)q["readStatus"]=state;if(local)q["ids"]="2,6,8";
    auto member=[&](const std::string& key,int64_t id){for(JsonVariantConst value:fx["memberships"][key].as<JsonArrayConst>())if(value==id)return true;return false;};
    std::vector<int64_t> expected;
    for(JsonObjectConst row:rows) {
      const int64_t id=row["id"];bool match=true;
      if(q.count("smartScopeId"))match=member("smartScopeId:"+q["smartScopeId"],id);
      else {
        for(const char* selector:{"libraryId","collectionId","seriesId"})if(q.count(selector)&&!member(std::string(selector)+":"+q[selector],id))match=false;
        if(q.count("series")&&q.at("series")=="series:202"&&!member("seriesId:202",id))match=false;
        if(q.count("author")){bool found=false;for(JsonVariantConst a:row["authors"].as<JsonArrayConst>())if(a==q["author"])found=true;if(!found)match=false;}
        if(*format){bool found=false;for(JsonVariantConst f:row["formats"].as<JsonArrayConst>())if(f==format)found=true;if(!found)match=false;}
        if(*state&&orbify::bulk::status(row["readStatus"]|"")!=state)match=false;
        if(local&&id!=2&&id!=6&&id!=8)match=false;
      }
      if(match)expected.push_back(id);
    }
    JsonArrayConst ranks=fx["ranks"][std::string(sort)+":"+dir];
    auto rank=[&](int64_t id){size_t n=0;for(JsonVariantConst value:ranks){if(value==id)return n;++n;}return size_t(id);};
    const bool context=!q.count("smartScopeId")&&(q.count("seriesId")||q.count("series"));
    if(context&&std::string(sort)=="series") {
      auto key=[&](int64_t id){std::string index=rows[size_t(id-1)]["seriesIndex"].as<std::string>();if((q["seriesId"]=="202"||q.count("series"))&&id==2)index="99";auto dot=index.find('.');return std::make_tuple(std::stod(index.substr(0,dot)),dot==std::string::npos?-1:std::stod(index.substr(dot+1)),index);};
      std::sort(expected.begin(),expected.end(),[&](int64_t a,int64_t b){auto x=key(a),y=key(b);return x==y?a<b:std::string(dir)=="asc"?x<y:x>y;});
    } else std::sort(expected.begin(),expected.end(),[&](int64_t a,int64_t b){return ranks.size()?rank(a)<rank(b):std::string(dir)=="asc"?a<b:a>b;});
    std::string path="/plugin/catalog/books?size=100";for(const auto& field:q)path+="&"+field.first+"="+orbify::bulk::encode(field.second);
    JsonDocument out;CHECK_NAMED(path.c_str(),catalog.reply(path,out));std::vector<int64_t> actual;
    for(JsonObjectConst row:out["items"].as<JsonArrayConst>())actual.push_back(row["id"]);
    CHECK_NAMED(path.c_str(),actual==expected);
    JsonDocument later;CHECK(catalog.reply(path+"&offset=2&size=3",later));
    std::vector<int64_t> slice;for(size_t n=2;n<std::min<size_t>(5,expected.size());++n)slice.push_back(expected[n]);actual.clear();for(JsonObjectConst row:later["items"].as<JsonArrayConst>())actual.push_back(row["id"]);CHECK(actual==slice);
    ++identities;
  }
  CHECK(identities==22400);
  std::printf("native offline inventory: %zu identities and later windows\n",identities);
  CHECK(catalog.refresh("account-device-variant",fetch,[]{return false;},[](unsigned){}));
  CHECK(catalog.stats.seriesRequests==0);
  CHECK(disk.looseRows==0);
  JsonDocument named;
  CHECK(catalog.reply("/plugin/catalog/books?series=Shared%20name&sort=series&size=100",named));
  CHECK(named["items"][7]["id"]==2 && named["items"][7]["seriesIndex"]=="99");
  JsonDocument fields;fields["readStatus"]="unread";CHECK(catalog.patch(2,fields.as<JsonObjectConst>()));
  JsonDocument patched;CHECK(catalog.reply("/plugin/catalog/books?ids=2&readStatus=unread&size=100",patched));CHECK(patched["items"].size()==1);
  CHECK(catalog.refresh("account-device-variant",fetch,[]{return false;},[](unsigned){}));
  std::string published;CHECK(disk.read("bulk/active",published));
  {
    // Full refresh shelves the published generation's records and lists; publication erases them.
    MemoryFiles full=disk;orbify::bulk::Catalog next(full);next.shelvePrevious=true;
    CHECK(next.refresh("account-device-variant",fetch,[]{return false;},[](unsigned){}));
    CHECK(full.shelves==9&&full.stash.empty());
    std::string now;CHECK(full.read("bulk/active",now)&&now!=published);
    JsonDocument reply;CHECK(next.reply("/plugin/catalog/books?series=Shared%20name&sort=series&size=100",reply));
    CHECK(reply["items"][7]["id"]==2&&reply["items"][7]["seriesIndex"]=="99");
    JsonDocument titles;CHECK(next.reply("/plugin/catalog/books?sort=title&size=100",titles));CHECK(titles["items"].size()==8);
    // A stopped Full refresh leaves the published generation readable once unshelved.
    MemoryFiles stopped=disk;orbify::bulk::Catalog late(stopped);late.shelvePrevious=true;bool cancel=false;
    CHECK(!late.refresh("account-device-variant",fetch,[&]{return cancel;},[&](unsigned p){if(p>=89)cancel=true;}));
    CHECK(!stopped.stash.empty()&&stopped.unshelve());
    std::string kept;CHECK(stopped.read("bulk/active",kept)&&kept==published);
    orbify::bulk::Catalog old(stopped);JsonDocument rows;CHECK(old.reply("/plugin/catalog/books?sort=title&size=100",rows));CHECK(rows["items"].size()==8);
  }
  {
    MemoryFiles interrupted=disk;orbify::bulk::Catalog next(interrupted);bool lateCancel=false;
    CHECK(!next.refresh("account-device-variant",fetch,[&]{return lateCancel;},[&](unsigned p){if(p>=89)lateCancel=true;}));
    std::string retained;CHECK(interrupted.read("bulk/active",retained)&&retained==published);
    orbify::bulk::Catalog old(interrupted);JsonDocument reply;CHECK(old.reply("/plugin/catalog/books?sort=title&size=100",reply));CHECK(reply["items"].size()==8);
  }
  bool cancel=false;
  CHECK(!catalog.refresh("account-device-variant",[&](const std::string& path,JsonDocument& out){const bool ok=fetch(path,out);if(path.find("/manifest?")!=std::string::npos)cancel=true;return ok;},[&]{return cancel;},[](unsigned){}));
  std::string still;CHECK(disk.read("bulk/active",still)&&still==published);
  unsigned manifestRequests=0;
  CHECK(catalog.refresh("account-device-variant",[&](const std::string& path,JsonDocument& out){manifestRequests+=path.find("/manifest?")!=std::string::npos;return fetch(path,out);},[]{return false;},[](unsigned){}));
  CHECK(manifestRequests==1);  // cancelled before checkpoint: replay the incomplete page
  CHECK(disk.read("bulk/active",published));
  // A cancellation during a row save cannot run silently to the end of the
  // page or publish its cursor. Resume must replay the durable partial rows.
  {
    MemoryFiles partial;
    bool cancelled=false;
    unsigned recordWrites=0,phase=0;
    partial.onWrite=[&](const std::string& path) {
      if(path.find("/manifest/")!=std::string::npos)cancelled=true;
      if(path.find("/books/")!=std::string::npos)++recordWrites;
    };
    orbify::bulk::Catalog interrupted(partial);
    CHECK(!interrupted.refresh("partial-fixture",fetch,[&]{return cancelled;},[&](unsigned p){phase=p;}));
    CHECK(recordWrites==0);
    CHECK(phase<=1);
    CHECK(!partial.exists("bulk/a/manifest.state"));
    CHECK(!partial.exists("bulk/active"));
    CHECK(interrupted.error=="cancelled while saving manifest");
  }
  disk.failWrites=true;
  CHECK(!catalog.refresh("account-device-variant",fetch,[]{return false;},[](unsigned){}));
  disk.failWrites=false;CHECK(disk.read("bulk/active",still)&&still==published);
  disk.failRoom=true;CHECK(!catalog.refresh("account-device-variant",fetch,[]{return false;},[](unsigned){}));disk.failRoom=false;
  CHECK(disk.read("bulk/active",still)&&still==published);
  JsonDocument preserved;CHECK(catalog.reply("/plugin/catalog/books?sort=title&size=100",preserved));CHECK(preserved["items"].size()==8);
  CHECK(!catalog.refresh("account-device-variant",[](const std::string&,JsonDocument&){return false;},[]{return false;},[](unsigned){}));
  CHECK(disk.read("bulk/active",still)&&still==published);
  // A complete manifest can race a deletion. An omitted ID batch removes the
  // staged record, never an unrelated published generation or an endless retry.
  CHECK(catalog.refresh("account-device-variant",[&](const std::string& path,JsonDocument& out){
    if(!fetch(path,out))return false;
    if(path.find("/books?")!=std::string::npos) {
      auto items=out["items"].as<JsonArray>();for(size_t i=items.size();i>0;--i)if(items[i-1]["id"]==8)items.remove(i-1);
      out["total"]=items.size();
    }
    if(path.find("/sections/series?")!=std::string::npos)for(JsonObject row:out["items"].as<JsonArray>())if(row["seriesId"]==202)row["count"]=4;
    return true;
  },[]{return false;},[](unsigned){}));
  JsonDocument deleted;CHECK(catalog.reply("/plugin/catalog/books?sort=title&size=100",deleted));CHECK(deleted["items"].size()==7);
  CHECK(!catalog.reply("/plugin/catalog/books/8",deleted));
  auto discover=[&](int64_t id) {return [&,id](const std::string& path,JsonDocument& out){
    const bool ok=fetch(path,out);if(path.find("/dashboard")!=std::string::npos)out["discover"][0]["id"]=id;return ok;
  };};
  CHECK(catalog.refresh("account-device-variant",discover(1),[]{return false;},[](unsigned){},false,true));
  CHECK(catalog.refresh("account-device-variant",discover(2),[]{return false;},[](unsigned){},false,false));
  JsonDocument pick;CHECK(catalog.reply("/plugin/catalog/dashboard",pick));CHECK(pick["discover"][0]["id"]==1);
  CHECK(catalog.refresh("account-device-variant",discover(3),[]{return false;},[](unsigned){},false,true));
  CHECK(catalog.reply("/plugin/catalog/dashboard",pick));CHECK(pick["discover"][0]["id"]==3);

  // Reproduce .407: refresh uses 100-row source pages; the browser asks for
  // Replay the observed metadata cardinality with page/SD latency. This
  // isolates the catalog engine, without fake timer-driven percentage updates.
  {
    MemoryFiles timed;uint64_t elapsed=0,lastAdvance=0,maxGap=0;unsigned percent=0;
    bool metadataStarted=false;
    timed.onWrite=[&](const std::string& path){
      if(path.find("/sections/authors/")!=std::string::npos)elapsed+=30;
      if(path.find("/sections/series/")!=std::string::npos)elapsed+=80;
    };
    timed.onRead=[&](const std::string& path){if(path.find("/section-pos/")!=std::string::npos)elapsed+=10;};
    orbify::bulk::Catalog run(timed);
    const bool ok=run.refresh("metadata-latency",[&](const std::string& path,JsonDocument& out){
      if(path.find("/dashboard")!=std::string::npos){out["browseCounts"]["authors"]=2725;out["browseCounts"]["series"]=1480;return true;}
      const auto sectionAt=path.find("/sections/");
      if(sectionAt!=std::string::npos) {
        if(!metadataStarted){metadataStarted=true;lastAdvance=elapsed;}
        elapsed+=2000;auto q=params(path);
        const auto section=path.substr(sectionAt+10,path.find('?',sectionAt)-sectionAt-10);
        const size_t count=section=="authors"?2725:section=="series"?1480:0;
        const size_t page=std::stoul(q["page"]),size=std::stoul(q["size"]);
        out["total"]=count;auto items=out["items"].to<JsonArray>();
        for(size_t i=(page-1)*size;i<std::min(page*size,count);++i){auto row=items.add<JsonObject>();row["id"]=i+1;row["title"]="fixture-"+std::to_string(i);if(section=="series")row["seriesId"]=i+1;}
        return true;
      }
      if(metadataStarted&&path.find("/books?")!=std::string::npos)return false;
      return fetch(path,out);
    },[]{return false;},[&](unsigned value){if(metadataStarted&&value>percent){maxGap=std::max(maxGap,elapsed-lastAdvance);lastAdvance=elapsed;}percent=value;});
    CHECK(!ok&&metadataStarted);CHECK(maxGap<=60000);
    std::printf("metadata latency replay: largest advance gap %llu ms\n",(unsigned long long)maxGap);
  }
  // Sparse series must count actual index work, not two phantom series
  // memberships for every standalone book. No extra metadata scan is needed.
  {
    MemoryFiles sparse;uint64_t elapsed=0,lastAdvance=0,maxGap=0;
    unsigned percent=0,unchangedRankRewrites=0,looseRanks=0,rankCommits=0;bool indexing=false,postIndex=false,pendingRanks=false,pendingPost=false;
    sparse.onWrite=[&](const std::string& path){
      if(percent>=94&&path.find("/series-ranks/")!=std::string::npos)++unchangedRankRewrites;
      if(postIndex&&(path.find("/named/")!=std::string::npos||path.find("/members/")!=std::string::npos||path.find("/reindex/")!=std::string::npos)){
        if(sparse.batching)pendingPost=true;else elapsed+=200;
      }
      if(indexing&&path.find("/series-ranks/")!=std::string::npos){
        if(sparse.batching)pendingRanks=true;
        else {++looseRanks;elapsed+=200;} // physical segment + durable head
      }
    };
    sparse.onCommit=[&]{if(pendingRanks)++rankCommits;if(pendingRanks||pendingPost)elapsed+=200;pendingRanks=pendingPost=false;};
    sparse.onRead=[&](const std::string& path){
      if(postIndex&&path.find("/sections/series/")!=std::string::npos)elapsed+=80;
    };
    orbify::bulk::Catalog run(sparse);
    CHECK(run.refresh("sparse-series-latency",[&](const std::string& path,JsonDocument& out){
      if(path.find("/root")!=std::string::npos){out["sections"].to<JsonArray>();return true;}
      if(path.find("/dashboard")!=std::string::npos){out["browseCounts"]["libraries"]=1;out["browseCounts"]["series"]=1480;return true;}
      auto q=params(path);const bool manifest=path.find("/manifest?")!=std::string::npos;
      const bool series=path.find("/sections/series?")!=std::string::npos;
      const bool library=path.find("/sections/libraries?")!=std::string::npos;
      const bool books=path.find("/books?")!=std::string::npos;
      const size_t count=manifest||(books&&(q["readStatus"].empty()||q["readStatus"]=="unread"))?10020:series?1480:library?1:0;
      const size_t size=q["size"].empty()?100:std::stoul(q["size"]);
      const size_t offset=manifest?(q["cursor"].empty()?0:std::stoul(q["cursor"])):(std::stoul(q["page"])-1)*size;
      const auto end=std::min(offset+size,count);auto items=out["items"].to<JsonArray>();
      for(size_t i=offset;i<end;++i){auto row=items.add<JsonObject>();row["id"]=i+1;row["title"]="fixture-"+std::to_string(i);
        if(series){row["seriesId"]=i+1;row["count"]=0;}
        else if(library)row["count"]=10020;
        else {row["fileHash"]="fixture";row["authors"].to<JsonArray>();row["formats"].to<JsonArray>();row["readStatus"]="unread";}
      }
      out["total"]=count;out["hasNext"]=end<count;
      if(manifest&&end<count)out["nextCursor"]=std::to_string(end);
      return true;
    },[]{return false;},[&](unsigned value){
      if(value==75&&!indexing){indexing=postIndex=true;lastAdvance=elapsed;}
      if(postIndex&&value>percent){maxGap=std::max(maxGap,elapsed-lastAdvance);lastAdvance=elapsed;}
      if(value>=85)indexing=false;percent=value;
    }));
    CHECK(percent==100);CHECK(maxGap<=60000);CHECK(unchangedRankRewrites==0);CHECK(looseRanks==0);CHECK(rankCommits<120);
    std::printf("sparse series index latency replay: largest advance gap %llu ms; loose ranks=%u durable rank batches=%u\n",(unsigned long long)maxGap,looseRanks,rankCommits);
  }
  // 20-row windows with the default order omitted. Cross both source boundaries
  // and the short final page, repeatedly, with NO transport in the read object.
  struct Arena final : ArduinoJson::Allocator {
    struct alignas(std::max_align_t) Header {size_t bytes;};
    size_t live=0,peak=0,allocations=0;
    void* allocate(size_t n) override {
      ++allocations;
      auto* h=static_cast<Header*>(std::malloc(sizeof(Header)+n));
      if(!h)return nullptr;h->bytes=n;live+=n;peak=std::max(peak,live);return h+1;
    }
    void deallocate(void* p) override {if(p){auto* h=static_cast<Header*>(p)-1;live-=h->bytes;std::free(h);}}
    void* reallocate(void* p,size_t n) override {
      if(!p)return allocate(n);auto* h=static_cast<Header*>(p)-1;auto old=h->bytes;
      auto* next=static_cast<Header*>(std::realloc(h,sizeof(Header)+n));
      if(!next)return nullptr;next->bytes=n;live=live-old+n;peak=std::max(peak,live);return next+1;
    }
  } arena;
  MemoryFiles large;
  bool rankList=false;unsigned rankRoomChecks=0;
  large.onRoom=[&](size_t){if(rankList)++rankRoomChecks;};
  size_t rankAllocationBaseline=0,maxCheckpointAllocations=0;bool rankSampleActive=false;
  unsigned listEvents=0,rankPageWrites=0,rankPageCommits=0;bool pendingRankPages=false;
  unsigned requests=0,progressEvents=0,sourcePercent=0,indexWrites=0;size_t largestHydrationCheckpoint=0,scopedMembershipBytes=0;unsigned scopedMembershipWrites=0;
  bool checkedSourceAdvance=false,cutHydration=true;
  large.onWrite=[&](const std::string& path){
    if(rankSampleActive&&path.find("/pages/")!=std::string::npos){maxCheckpointAllocations=std::max(maxCheckpointAllocations,arena.allocations-rankAllocationBaseline);rankSampleActive=false;++rankPageWrites;pendingRankPages=true;}
    if(path=="bulk/a/manifest.index")++indexWrites;
    if(path=="bulk/a/members/"+orbify::bulk::encode("libraryId:1")){++scopedMembershipWrites;scopedMembershipBytes+=large.files[path].size();}
    if(path=="bulk/a/rich.ids"||path.find("bulk/a/rich.pages/")==0)
      largestHydrationCheckpoint=std::max(largestHydrationCheckpoint,large.files[path].size());
  };
  large.onCommit=[&]{if(pendingRankPages){++rankPageCommits;pendingRankPages=false;}};
  {
    orbify::bulk::Catalog refresh(large,&arena);
    refresh.observe=[&](const orbify::bulk::Stats& stats){++progressEvents;if(stats.phase==orbify::bulk::Stats::Lists)++listEvents;CHECK(stats.listsDone<=stats.listsTotal);};
    auto transport=[&](const std::string& path,JsonDocument& out) {
      rankSampleActive=false;++requests;auto q=params(path);rankList=path.find("/books?")!=std::string::npos&&!q["sort"].empty()&&q["readStatus"].empty();
      if(path.find("/root")!=std::string::npos){out["sections"].to<JsonArray>();return true;}
      if(path.find("/dashboard")!=std::string::npos){out["discover"].to<JsonArray>();return true;}
      const bool manifest=path.find("/manifest?")!=std::string::npos;
      const bool authors=path.find("/sections/authors?")!=std::string::npos;
      const bool libraries=path.find("/sections/libraries?")!=std::string::npos;
      const bool books=path.find("/books?")!=std::string::npos;
      if(books&&(q["sort"]=="title"||q["sort"]=="author"))
        CHECK((q["page"]=="1")==bool(q.count("buckets")));
      if(books&&q["page"]=="2"&&!checkedSourceAdvance) {
        CHECK(sourcePercent>18&&sourcePercent<33); // first durable book page, not twelve metadata-list credits
        checkedSourceAdvance=true;
      }
      if(books&&q["page"]=="2"&&cutHydration)return false;
      const size_t count=(manifest||authors||books)?245:libraries?1:0;
      const size_t size=q["size"].empty()?100:std::stoul(q["size"]);
      const size_t offset=manifest?(q["cursor"].empty()?0:std::stoul(q["cursor"])):
        orbify::catalog::Window::page(q["page"].empty()?1:std::stoul(q["page"]),size).offset;
      const auto end=std::min(offset+size,count);
      auto items=out["items"].to<JsonArray>();
      for(size_t i=offset;i<end;++i) {
        const int64_t id=(q["order"]=="desc" || q["sort"]=="name_desc")?count-i:i+1;
        auto row=items.add<JsonObject>();row["id"]=id;row["title"]="Synthetic "+std::to_string(id);
        if(libraries){row["count"]=245;continue;}
        if(authors){row["count"]=1;row["previewBooks"][0]["title"]=std::string(1000,'x');continue;}
        row["authors"][0]="Synthetic author";row["formats"][0]="epub";row["readStatus"]="unread";
      }
      out["page"]=offset/size+1;out["size"]=size;out["total"]=count;out["hasNext"]=end<count;
      if(manifest&&end<count)out["nextCursor"]=std::to_string(end);
      rankAllocationBaseline=arena.allocations;rankSampleActive=rankList;
      large.clock+=1;return true;
    };
    CHECK(!refresh.refresh("synthetic",transport,[]{return false;},[&](unsigned value){sourcePercent=value;}));
    CHECK(indexWrites==1);CHECK(largestHydrationCheckpoint<=100*sizeof(int64_t));
    CHECK(large.exists("bulk/a/rich.pages/0"));CHECK(scopedMembershipWrites==0);
    const auto metadataPage="bulk/a/pages/"+orbify::bulk::encode("section:authors")+"/1";
    JsonDocument checkpoint;CHECK(!deserializeJson(checkpoint,large.files[metadataPage]));
    CHECK(checkpoint["rowsStored"]==true&&checkpoint["items"][0].size()==1);
    CHECK(large.files[metadataPage].size()<4096);
    // The installed legacy checkpoint and new append checkpoints both resume
    // a compacted page without clearing its already hydrated record fields.
    const auto chunkedPartial=large;
    large.files["bulk/a/rich.ids"]=large.files["bulk/a/rich.pages/0"];
    large.erase("bulk/a/rich.pages/");large.erase("bulk/a/rich.count");cutHydration=false;
    CHECK(refresh.refresh("synthetic",transport,[]{return false;},[&](unsigned value){sourcePercent=value;}));
    CHECK(indexWrites==1);CHECK(largestHydrationCheckpoint<=100*sizeof(int64_t));
    std::printf("scoped membership: writes=%u bytes=%zu books=245\n",scopedMembershipWrites,scopedMembershipBytes);
    CHECK(scopedMembershipWrites==1&&scopedMembershipBytes==245*sizeof(int64_t));
    MemoryFiles appended=chunkedPartial;appended.onWrite={};
    orbify::bulk::Catalog appendedResume(appended,&arena);
    CHECK(appendedResume.refresh("synthetic",transport,[]{return false;},[](unsigned){}));
    CHECK(checkedSourceAdvance);
    std::printf("rank allocation admission: checks=%u for fourteen 245-row ranks\n",rankRoomChecks);
    CHECK(rankRoomChecks<30);
    CHECK(refresh.stats.booksSaved==245);
    CHECK(refresh.stats.listsDone==refresh.stats.listsTotal);
    JsonDocument previews;CHECK(refresh.reply("/plugin/catalog/sections/authors?size=20",previews));
    CHECK(previews["items"][0]["previewBooks"][0]["title"].as<std::string>()==std::string(1000,'x'));
  }
  CHECK(arena.live==0);CHECK(progressEvents>245);
  std::printf("page checkpoint work: temporary JSON allocations=%zu; list notifications=%u requests=%u\n",maxCheckpointAllocations,listEvents,requests);
  CHECK(maxCheckpointAllocations<=8);CHECK(listEvents<requests*12);
  std::printf("hydrated rank checkpoints: pages=%u durable publications=%u\n",rankPageWrites,rankPageCommits);
  CHECK(rankPageWrites>0&&rankPageCommits*2<=rankPageWrites);
  const auto requestCount=requests;
  for(int repeat=0;repeat<3;++repeat)for(const char* sort:{"recently_added","recently_read","recently_updated","title","author","series","published"}) {
    for(size_t page=1;page<=14;++page) {
      {
        orbify::bulk::Catalog offline(large,&arena);JsonDocument window(&arena);
        const auto path=std::string("/plugin/catalog/books?format=epub&sort=")+sort+"&page="+std::to_string(page)+"&size=20";
        CHECK(offline.reply(path,window));
        const auto w=orbify::catalog::Window::page(page,20);
        const auto expected=w.offset<245?w.end(245)-w.offset:0;
        CHECK(window["items"].size()==expected);CHECK(window["hasNext"]==(w.offset+20<245));
        const bool desc=std::string(sort).find("recently_")==0;
        for(size_t i=0;i<expected;++i)CHECK(window["items"][i]["id"]==(desc?245-w.offset-i:w.offset+i+1));
        CHECK(offline.reply("/plugin/catalog/sections/authors?page="+std::to_string(page)+"&size=20",window));
        CHECK(window["items"].size()==expected);
      }
      CHECK(arena.live==0);  // page/index/JSON buffers are released on every window
    }
  }
  CHECK(requests==requestCount);
  CHECK(arena.peak<1024*1024);  // firmware arena is PSRAM; no library-sized internal JSON/index
  CHECK(!orbify::heap::wifiFits(6676,1780));
  CHECK(!orbify::heap::wifiFits(160732,1780));
  CHECK(!orbify::heap::wifiFits(60000,86004));
  CHECK(orbify::heap::wifiFits(61440,24576));
  CHECK(!orbify::heap::catalogFits(23999,20468));
  CHECK(!orbify::heap::catalogFits(160732,1780));
  CHECK(orbify::heap::catalogFits(24576,4096));
  std::printf("offline paging: 245 books, 294 windows, arena peak %zu bytes, live after each window 0; internal Wi-Fi floor %u bytes\n",arena.peak,orbify::heap::WIFI_FREE);

  return report("bulk-refresh");
}
