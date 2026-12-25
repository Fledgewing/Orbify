// SPDX-License-Identifier: GPL-3.0-or-later
// Full engine, server-order fixtures and a deterministic SD latency model.
#include "BulkCatalog.h"
#ifdef BOOKSYNC_PAGE_JOURNAL
#include "PageJournal.h"
#endif
#include <cassert>
#include <chrono>
#include <ctime>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <unordered_map>
using namespace orbify::bulk;
struct Heap : ArduinoJson::Allocator {
  struct alignas(std::max_align_t) Header {
    size_t bytes;
  };
  size_t live = 0, peak = 0, limit=SIZE_MAX;
  void *allocate(size_t n) override {
    if(n>limit-live)return nullptr;
    auto *p = static_cast<Header *>(malloc(sizeof(Header) + n));
    assert(p);
    p->bytes = n;
    live += n;
    peak = std::max(peak, live);
    return p + 1;
  }
  void deallocate(void *p) override {
    if (!p)
      return;
    auto *h = static_cast<Header *>(p) - 1;
    live -= h->bytes;
    free(h);
  }
  void *reallocate(void *p, size_t n) override {
    if (!p)
      return allocate(n);
    auto *h = static_cast<Header *>(p) - 1;
    if(n>limit-live+h->bytes)return nullptr;
    live -= h->bytes;
    h = static_cast<Header *>(realloc(h, sizeof(Header) + n));
    assert(h);
    h->bytes = n;
    live += n;
    peak = std::max(peak, live);
    return h + 1;
  }
};
struct SD : Files {
  std::map<std::string, std::string> data;
  uint64_t writes = 0, reads = 0, lookups = 0, bytes = 0, budgets = 0, readBytes=0, opens=0;
  double ms = 0, lastBudget = -30000;
  std::string opened;
  bool failHead = false, modern = false, derivationTiming = false, deriving=false;
  uint64_t deriveHeads=0;
  bool read(const std::string &p, std::string &out) override {
    ++reads;++opens;
    ms += 1;
    auto it = data.find(p);
    if (it == data.end())
      return false;
    out = it->second;readBytes+=out.size();
    ms += out.size() / 512.0;
    return true;
  }
  bool readRange(const std::string &p, void *out, size_t offset, size_t n)
#ifdef BOOKSYNC_PAGE_JOURNAL
      override
#endif
  {
    ++reads;readBytes+=n;
    if(derivationTiming)ms+=20; // calibrated random SD range/seek seam, not a whole-run bound
    if (opened != p) {
      ++opens;
      opened = p;
      ms += 2;
    }
    ms += n / 512.0;
    auto it = data.find(p);
    if (it == data.end() || offset > it->second.size() ||
        n > it->second.size() - offset)
      return false;
    if (n)
      memcpy(out, it->second.data() + offset, n);
    return true;
  }
  bool write(const std::string &p, const std::string &body) override {
    if (failHead && p == "page-journal/head")
      return false;
    if (!modern || ms - lastBudget >= 30000) {
      ++budgets;
      ms += 300;
      lastBudget = ms;
    }
    ++writes;++opens;
    if(deriving&&p=="page-journal/head")++deriveHeads;
    bytes += body.size();
    ms += 20 + 2 + body.size() / 512.0;
    data[p] = body;
    return true;
  }
  bool exists(const std::string &p) override {
    ++lookups;
    ms += 0.2;
    return data.count(p);
  }
  size_t size(const std::string &p) override {
    ++lookups;
    ms += 0.2;
    auto it = data.find(p);
    return it == data.end() ? 0 : it->second.size();
  }
  bool erase(const std::string &p) override {
    for (auto it = data.begin(); it != data.end();)
      if (it->first.find(p) == 0)
        it = data.erase(it);
      else
        ++it;
    return true;
  }
};
static size_t parameter(const std::string &p, const std::string &k,
                        size_t fallback) {
  auto at = p.find(k + "=");
  return at == std::string::npos
             ? fallback
             : strtoul(p.c_str() + at + k.size() + 1, nullptr, 10);
}
#ifdef BOOKSYNC_PAGE_JOURNAL
static bool sourceCheckpointCrash() {
  for(bool headFault:{false,true}) {
    SD disk;disk.modern=true;Heap heap;bool cut=true;unsigned shown=0,rankStart=0;
    unsigned firstPages=0,secondPages=0;
    auto fetch=[&](const std::string& path,JsonDocument& out){
      disk.opened.clear();
      const bool manifest=path.find("/manifest?")!=std::string::npos;
      const bool books=path.find("/books?")!=std::string::npos;
      const bool library=path.find("/sections/libraries?")!=std::string::npos;
      const bool rank=books&&path.find("sort=recently_added&order=asc")!=std::string::npos;
      const auto page=parameter(path,"page",1),size=parameter(path,"size",100);
      if(rank){
        if(page==1){++firstPages;if(cut)rankStart=shown;}
        if(page==2)++secondPages;
        if(cut&&page==(headFault?4u:3u)){
          if(headFault)disk.failHead=true;else return false;
        }
      }
      if(path.find("/dashboard")!=std::string::npos)out["browseCounts"]["libraries"]=1;
      size_t count=manifest||books?320:library?1:0;
      if(path.find("readStatus=reading")!=std::string::npos||path.find("readStatus=finished")!=std::string::npos)count=0;
      const auto offset=manifest?parameter(path,"cursor",0):(page-1)*size;
      auto rows=out["items"].to<JsonArray>();
      for(size_t i=offset;i<std::min(offset+size,count);++i){
        auto row=rows.add<JsonObject>();row["id"]=path.find("order=desc")!=std::string::npos?count-i:i+1;
        if(library){row["count"]=320;continue;}
        row["title"]="Synthetic";row["fileHash"]="fixture";row["authors"].to<JsonArray>();row["formats"][0]="epub";row["readStatus"]="unread";
      }
      out["total"]=count;out["size"]=size;out["hasNext"]=offset+size<count;
      if(manifest&&offset+size<count)out["nextCursor"]=std::to_string(offset+size);
      return true;
    };
    {
      PageJournal journal(disk,&heap);Catalog partial(journal,&heap);
      assert(!partial.refresh("checkpoint-crash-fixture",fetch,[]{return false;},[&](unsigned n){shown=n;}));
    }
    disk.failHead=false;
    {
      PageJournal recovered(disk,&heap);
      const auto path="bulk/a/pages/"+encode("recently_added:asc")+"/";
      if(recovered.exists(path+"1")||recovered.exists(path+"2")||shown!=rankStart){
        std::puts("FAIL source checkpoint group: rank pages/progress published before group boundary");return false;
      }
      cut=false;Catalog resumed(recovered,&heap);
      assert(resumed.refresh("checkpoint-crash-fixture",fetch,[]{return false;},[&](unsigned n){shown=n;}));
      assert(shown==100&&firstPages==2&&secondPages==2);
      JsonDocument reply;assert(resumed.reply("/plugin/catalog/books?sort=title&size=20",reply));
      assert(reply["total"]==320&&reply["items"].size()==20);
    }
    assert(heap.live==0);
  }
  std::puts("PASS source checkpoint group: fetch/head failures retain only durable progress; reopen refetches pages");return true;
}
#endif
int main(int argc, char **argv) {
#ifdef BOOKSYNC_PAGE_JOURNAL
  if(argc>1&&std::string(argv[1])=="source-crash")return sourceCheckpointCrash()?0:1;
#endif
  bool checkProgress=argc>2 && std::string(argv[2])=="progress";
#ifdef BOOKSYNC_PAGE_JOURNAL
  checkProgress=true;
#endif
  const bool memberBatches=argc>2&&std::string(argv[2])=="member-batches";
  const bool derivation = argc>2 && std::string(argv[2])=="derivation";
  const bool enforce = argc > 2 && std::string(argv[2]) == "budget";
  const size_t total = argc > 1 ? strtoul(argv[1], nullptr, 10) : 10020;
  const bool distinct=argc>2&&(std::string(argv[2])=="memory"||std::string(argv[2])=="distinct"||memberBatches);
  const bool capped=argc>2&&std::string(argv[2])=="memory";
  const bool second=argc>2&&std::string(argv[2])=="second";
  SD disk;
  Heap heap;if(distinct)heap.limit=7*1024*1024;if(capped)heap.limit=(argc>3?strtoul(argv[3],nullptr,10):7)*1024*1024;
#ifdef BOOKSYNC_PAGE_JOURNAL
  disk.modern = true;
  PageJournal journal(disk, &heap);
  Files &files = journal;
#else
  Files &files = disk;
#endif
  uint64_t requests = 0, manifestRequests = 0, manifestProgress = 0;
  struct Sample {double cpu=0,sd=0;uint64_t requests=0,received=0,reads=0,readBytes=0,writes=0,writeBytes=0,opens=0;};
  std::array<Sample,7> phases{};
  unsigned currentPhase=0;Sample previous;uint64_t received=0;
  auto phase=[&](unsigned next){
    Sample now{double(std::clock())/CLOCKS_PER_SEC,disk.ms/1000,requests,received,disk.reads,disk.readBytes,disk.writes,disk.bytes,disk.opens};
    auto& p=phases[currentPhase];
    p.cpu+=now.cpu-previous.cpu;p.sd+=now.sd-previous.sd;
    p.requests+=now.requests-previous.requests;p.received+=now.received-previous.received;
    p.reads+=now.reads-previous.reads;p.readBytes+=now.readBytes-previous.readBytes;
    p.writes+=now.writes-previous.writes;p.writeBytes+=now.writeBytes-previous.writeBytes;p.opens+=now.opens-previous.opens;
    previous=now;currentPhase=next;
  };
  phase(0);phases[0]={};
  size_t lastRows = 0;
  unsigned shown = 0;
  auto fetch = [&](const std::string &path, JsonDocument &out) {
    ++requests;
#ifdef BOOKSYNC_PAGE_JOURNAL
    disk.opened.clear(); // firmware releases the read handle before each HTTP request
#endif
    auto items = out["items"].to<JsonArray>();
    bool manifest = path.find("/manifest?") != std::string::npos,
         books = path.find("/books?") != std::string::npos;
    size_t count = (manifest || books) ? total : 0;
    const bool authorSection=path.find("/sections/authors?")!=std::string::npos,seriesSection=path.find("/sections/series?")!=std::string::npos;
    if(memberBatches){if(authorSection)count=2725;if(seriesSection)count=1480;if(path.find("/dashboard")!=std::string::npos){out["browseCounts"]["authors"]=2725;out["browseCounts"]["series"]=1480;}}
    if (path.find("readStatus=reading") != std::string::npos ||
        path.find("readStatus=finished") != std::string::npos)
      count = 0;
    const auto size = parameter(path, "size", 100),
               page = parameter(path, "page", 1);
    size_t offset = manifest ? parameter(path, "cursor", 0) : (page - 1) * size;
    for (size_t i = offset; i < std::min(offset + size, count); ++i) {
      auto row = items.add<JsonObject>();
      const size_t ordered=path.find("order=desc")!=std::string::npos?total-i-1:i;
      const size_t id=derivation?(ordered*7919)%total+1:ordered+1;
      row["id"] = id;
      if(memberBatches&&(authorSection||seriesSection)){const auto item=path.find("sort=name_desc")!=std::string::npos?count-i:i+1;row["id"]=item;row["title"]=(seriesSection?"Series ":"Author ")+std::to_string(item);row["count"]=(total-item)/(seriesSection?1480:2725)+1;if(seriesSection)row["seriesId"]=item;continue;}
      row["title"] = "Synthetic book " + std::to_string(id);
      row["authors"][0] = distinct?"Synthetic author A "+std::to_string(id):"Synthetic author";
      if(distinct)row["authors"][1]="Synthetic author B "+std::to_string(id);
      if(memberBatches){const auto author=(id-1)%2725+1,series=(id-1)%1480+1;row["authors"].to<JsonArray>();row["authors"][0]="Author "+std::to_string(author);row["seriesId"]=series;row["seriesName"]="Series "+std::to_string(series);row["seriesIndex"]=(id-1)/1480+1;}
      row["formats"][0] = "epub";
      row["readStatus"] = "unread";
      row["updatedAt"] = 1;
      row["padding"] = std::string(250, 'x');
    }
    out["total"] = count;
    out["size"] = size;
    out["hasNext"] = offset + size < count;
    if (manifest) {
      ++manifestRequests;
      if (offset + size < count)
        out["nextCursor"] = std::to_string(offset + size);
    }
    received+=measureJson(out);
    return true;
  };
#ifdef BOOKSYNC_PAGE_JOURNAL
  if (argc > 2 && (std::string(argv[2]) == "resume"||std::string(argv[2])=="quarantine")) {
    const bool quarantine=std::string(argv[2])=="quarantine";
    bool cancelled = false;
    Catalog partial(files, &heap);
    partial.observe = [&](const Stats &s) {
      if (s.rows == 7600)
        cancelled = true;
    };
    assert(!partial.refresh(
        "synthetic", fetch, [&] { return cancelled; }, [](unsigned) {}));
    const auto prior = manifestRequests;
    bool first = true;
    if(quarantine){
#ifdef BOOKSYNC_JOURNAL_RECOVERY
      assert(journal.quarantine(false));
#else
      assert(disk.write("page-journal/quarantine","1"));
#endif
      Catalog blocked(files,&heap);assert(!blocked.refresh("synthetic",fetch,[]{return false;},[](unsigned){},false));
    }
    Catalog resumed(files, &heap);
    assert(resumed.refresh(
        "synthetic",
        [&](const std::string &p, JsonDocument &d) {
          if (first && p.find("/manifest?") != std::string::npos) {
            assert(parameter(p, "cursor", 0) == (quarantine?0:7600));
            first = false;
          }
          return fetch(p, d);
        },
        [] { return false; }, [](unsigned) {}, true));
    assert(!first && manifestRequests - prior == (quarantine?51:13));
    std::puts(quarantine?"PASS fresh repair retires quarantined stage and starts at row zero":"PASS Start over resumes at durable row 7600");
    return 0;
  }
#endif
  if(capped){
    const auto cap=heap.limit;bool paused=false;
    {Catalog attempt(files,&heap);paused=!attempt.refresh("synthetic",fetch,[]{return false;},[](unsigned){});
     if(!paused){std::fprintf(stderr,"cap did not pause: peak=%zu limit=%zu\n",heap.peak,cap);return 2;}
     assert(attempt.error=="memory");}
    const auto requestsBefore=manifestRequests;heap.limit=32*1024*1024;
    {Catalog resumed(files,&heap);assert(resumed.refresh("synthetic",fetch,[]{return false;},[](unsigned){}));
     JsonDocument result(&heap);assert(resumed.reply("/plugin/catalog/books?author=Synthetic%20author%20A%2010020&size=20",result));assert(result["items"].size()==1&&result["items"][0]["id"]==10020);
     assert(resumed.reply("/plugin/catalog/books?author=Synthetic%20author%20B%201&size=20",result));assert(result["items"].size()==1&&result["items"][0]["id"]==1);
     assert(resumed.reply("/plugin/catalog/books?format=epub&size=20",result));assert(result["total"]==total);}
    assert(manifestRequests==requestsBefore);
#ifdef BOOKSYNC_PAGE_JOURNAL
    assert(journal.consolidate([]{return false;},[](size_t,size_t){}));
#endif
    std::printf("PASS capped distinct-author memory pause and resume: books=%zu cap=%zu peak=%zu\n",total,cap,heap.peak);return 0;
  }
  double deriveLast=0,deriveMax=0;bool deriving=false;
  auto began = std::chrono::steady_clock::now();
  {
    Catalog catalog(files, &heap);
    catalog.observe = [&](const Stats &stats) {
      if(derivation)disk.derivationTiming=stats.phase==Stats::Index&&shown>=72&&shown<75;
      if(memberBatches)disk.deriving=stats.phase==Stats::Index&&shown>=72&&shown<75;
      phase(1+unsigned(stats.phase));
      if (stats.rows != lastRows) {
        if(checkProgress)assert(stats.booksSaved==stats.rows);
        ++manifestProgress;
        lastRows = stats.rows;
      }
    };
    bool ok = catalog.refresh(
        "synthetic", fetch, [] { return false; },
        [&](unsigned p) {
          assert(p >= shown);
          if(derivation&&p>=72&&p<=75){
            if(!deriving){deriving=true;deriveLast=disk.ms;}
            else if(p>shown){deriveMax=std::max(deriveMax,disk.ms-deriveLast);deriveLast=disk.ms;}
          }
          shown = p;
        });
    if (!ok) {
      std::fprintf(stderr, "catalog benchmark failed: %s\n",
                   catalog.error.c_str());
      return 1;
    }
    assert(catalog.stats.booksSaved == total && shown == 100);
    if(memberBatches){std::printf("deriveMembershipHeads=%llu limit=100\n",(unsigned long long)disk.deriveHeads);if(disk.deriveHeads>100)return 1;}
    JsonDocument reply(&heap);
    assert(catalog.reply("/plugin/catalog/books?sort=title&page=2&size=20",
                         reply));
    assert(reply["items"].size() == 20);
  }
#ifdef BOOKSYNC_PAGE_JOURNAL
  phase(6);
  assert(journal.consolidate([] { return false; }, [](size_t, size_t) {}));
  {
    // Reopen after releasing the prior index, as a real boot would.
    journal.reset();
    PageJournal restored(disk, &heap);
    Catalog reader(restored, &heap);
    JsonDocument doc(&heap);
    assert(
        reader.reply("/plugin/catalog/books?sort=title&page=2&size=20", doc));
    assert(doc["items"].size() == 20);
  }
  if(second){
    // A Full refresh over a saved catalog: reboot, reload the journal, refresh.
    assert(journal.finishStage());const size_t firstPeak=heap.peak;journal.reset();
    PageJournal reopened(disk,&heap);
    std::string probe;reopened.read("bulk/active",probe);
    const size_t loaded=heap.live;heap.peak=heap.live;size_t manifestPeak=0;
    Catalog again(reopened,&heap);again.shelvePrevious=true;
    again.observe=[&](const Stats& s){if(s.phase==Stats::Manifest)manifestPeak=std::max(manifestPeak,heap.peak);};
    const auto before=requests;shown=0;const bool ok=again.refresh("synthetic",fetch,[]{return false;},[&](unsigned p){shown=p;},true,true);
    std::printf("second refresh: requests=%llu rows=%llu\n",(unsigned long long)(requests-before),(unsigned long long)again.stats.booksSaved);std::printf("second refresh: ok=%d journalLoaded=%zu manifestPeak=%zu peak=%zu firstPeak=%zu error=%s\n",ok,loaded,manifestPeak,heap.peak,firstPeak,again.error.c_str());
    if(!ok)return 1;
    // Unshelved, the published generation's 10,020 record keys stay resident
    // beside the new ones: +2.1 MB here, past the X4 Pro's PSRAM floor.
    if(heap.peak>=firstPeak+1024*1024){std::fprintf(stderr,"FAIL second refresh peak %zu exceeds first %zu by 1 MiB or more\n",heap.peak,firstPeak);return 1;}
    JsonDocument doc(&heap);assert(again.reply("/plugin/catalog/books?sort=title&page=2&size=20",doc)&&doc["items"].size()==20);
  }
#endif
  phase(6);
  for(unsigned i=0;i<phases.size();++i){const auto& p=phases[i];
    std::printf("phase=%u cpuSeconds=%.6f sdModelSeconds=%.3f requests=%llu received=%llu reads=%llu readBytes=%llu writes=%llu writeBytes=%llu opens=%llu\n",i,p.cpu,p.sd,(unsigned long long)p.requests,(unsigned long long)p.received,(unsigned long long)p.reads,(unsigned long long)p.readBytes,(unsigned long long)p.writes,(unsigned long long)p.writeBytes,(unsigned long long)p.opens);
  }
  const double cpu =
      std::chrono::duration<double>(std::chrono::steady_clock::now() - began)
          .count();
  std::printf("books=%zu requests=%llu manifestPages=%llu progressUpdates=%llu "
              "physicalWrites=%llu budgetScans=%llu readCalls=%llu "
              "bytesWritten=%llu peakArena=%zu cpuSeconds=%.3f "
              "sdModelSeconds=%.3f totalModelSeconds=%.3f\n",
              total, (unsigned long long)requests,
              (unsigned long long)manifestRequests,
              (unsigned long long)manifestProgress,
              (unsigned long long)disk.writes, (unsigned long long)disk.budgets,
              (unsigned long long)disk.reads, (unsigned long long)disk.bytes,
              heap.peak, cpu, disk.ms / 1000, cpu + disk.ms / 1000);
  if(derivation){std::printf("derivationMaxGapMs=%.3f limitMs=60000\n",deriveMax);if(deriveMax>60000)return 1;}
  if(enforce && cpu + disk.ms / 1000 >= 600) { std::fprintf(stderr,"FAIL refresh exceeds 600-second SD budget\n"); return 1; }
#ifdef BOOKSYNC_PAGE_JOURNAL
  assert(distinct||heap.peak < 6 * 1024 * 1024);
  assert(derivation||cpu + disk.ms / 1000 < 600);
  assert(manifestProgress > 40);
  if(!distinct&&!second&&total==10020){
    // Deterministic work/latency gate: the old engine uses 3,495 writes,
    // 56,057 reads and 217.7 modeled SD seconds on this identical replay.
    std::fflush(stdout);
    assert(disk.writes<800);
    assert(disk.reads<2000);
    assert(disk.bytes<28*1024*1024);
    assert(cpu+disk.ms/1000<200);
  }
#endif
}
