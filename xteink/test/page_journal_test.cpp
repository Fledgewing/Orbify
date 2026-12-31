// SPDX-License-Identifier: GPL-3.0-or-later
#include "PageJournal.h"
#include "StepRate.h"
#include "TestSupport.h"
#include <map>
#include <set>
struct Disk : orbify::bulk::Files {
  std::map<std::string, std::string> data;
  bool fail = false, refuseBatch = false;
  uintptr_t owner = 1;
  size_t writes = 0, opens=0,reads=0,readBytes=0;std::string opened;
  bool readRange(const std::string& p,void* out,size_t offset,size_t n)override {
    ++reads;readBytes+=n;
    if(opened!=p){opened=p;++opens;}
    return Files::readRange(p,out,offset,n);
  }
  bool beginBatch() override {return !refuseBatch;}
  uintptr_t thread() const override { return owner; }
  bool read(const std::string &p, std::string &out) override {
    auto it = data.find(p);
    if (it == data.end())
      return false;
    out = it->second;
    return true;
  }
  bool write(const std::string &p, const std::string &s) override {
    for(auto slash=p.find('/');slash!=std::string::npos;slash=p.find('/',slash+1))
      if(data.count(p.substr(0,slash)))return false; // FAT cannot open a child of a file.
    if (fail && p == "page-journal/head")
      return false;
    ++writes;
    data[p] = s;
    return true;
  }
  bool exists(const std::string &p) override { return data.count(p); }
  bool erase(const std::string &p) override {
    for (auto it = data.begin(); it != data.end();)
      if (it->first.find(p) == 0)
        it = data.erase(it);
      else
        ++it;
    return true;
  }
};
int main() {
  {
    // Shelving a generation's records frees their index entries; a stopped
    // refresh restores them; publication's tombstone leaves nothing to restore.
    Disk disk;std::string value;
    {orbify::bulk::PageJournal seed(disk,nullptr);
     CHECK(seed.write("bulk/a/books/1/1.json","one")&&seed.write("bulk/a/books/2/2.json","two")&&seed.write("bulk/a/manifest.index","m"));
     CHECK(seed.write("bulk/a/books/1/1.json","one-new"));CHECK(seed.erase("bulk/a/books/2/"));}
    orbify::bulk::PageJournal journal(disk,nullptr);
    CHECK(journal.exists("bulk/a/books/1/1.json"));
    CHECK(!journal.shelve("bulk/a/books"));
    CHECK(journal.shelve("bulk/a/books/"));CHECK(journal.shelve("bulk/a/books/"));
    CHECK(!journal.exists("bulk/a/books/1/1.json")&&!journal.read("bulk/a/books/1/1.json",value));
    CHECK(journal.size("bulk/a/books/1/1.json")==0);
    CHECK(journal.read("bulk/a/manifest.index",value)&&value=="m");
    CHECK(journal.write("bulk/b/books/1/1.json","b"));
    CHECK(journal.unshelve());
    CHECK(journal.read("bulk/a/books/1/1.json",value)&&value=="one-new");
    CHECK(!journal.exists("bulk/a/books/2/2.json"));
    CHECK(journal.read("bulk/b/books/1/1.json",value)&&value=="b");
    CHECK(journal.shelve("bulk/a/books/"));CHECK(journal.erase("bulk/a/"));CHECK(journal.unshelve());
    CHECK(!journal.exists("bulk/a/books/1/1.json")&&!journal.exists("bulk/a/manifest.index"));
    CHECK(journal.read("bulk/b/books/1/1.json",value)&&value=="b");
    // Consolidation never drops shelved records from the rewritten epoch.
    CHECK(journal.write("bulk/b/books/3/3.json","three"));CHECK(journal.shelve("bulk/b/books/"));
    CHECK(journal.consolidate([]{return false;},[](size_t,size_t){}));
    orbify::bulk::PageJournal reopened(disk,nullptr);
    CHECK(reopened.read("bulk/b/books/3/3.json",value)&&value=="three");
    CHECK(reopened.read("bulk/b/books/1/1.json",value)&&value=="b");
  }
  {
    struct UnpublishedDisk:Disk {
      size_t atomicSegments=0,direct=0,cut=SIZE_MAX;
      bool write(const std::string& p,const std::string& value)override{
        if(p.find("/segments/")!=std::string::npos)++atomicSegments;
        return Disk::write(p,value);
      }
      bool writeUnpublished(const std::string& p,const void* bytes,size_t length)override{
        ++direct;if(data.count(p))return false;const auto kept=std::min(cut,length);
        if(!Disk::write(p,std::string(static_cast<const char*>(bytes),kept)))return false;
        return kept==length;
      }
    } disk;
    orbify::bulk::PageJournal journal(disk,nullptr);std::string value;
    CHECK(journal.write("old","published"));
    CHECK(disk.atomicSegments==0&&disk.direct==1);
    const auto stable=disk.data;
    for(size_t cut:{size_t(0),size_t(1),size_t(7),size_t(8),size_t(511),size_t(512),size_t(1023)}){
      disk.data=stable;disk.cut=cut;
      orbify::bulk::PageJournal interrupted(disk,nullptr);
      CHECK(!interrupted.write("new",std::string(2048,'n')));
      orbify::bulk::PageJournal reopened(disk,nullptr);
      CHECK(reopened.read("old",value)&&value=="published");CHECK(!reopened.exists("new"));
      disk.cut=SIZE_MAX;CHECK(reopened.write("new",std::string(2048,'n')));
      CHECK(reopened.read("new",value)&&value==std::string(2048,'n'));
    }
    disk.data=stable;disk.cut=1;
    {orbify::bulk::PageJournal retry(disk,nullptr);CHECK(!retry.write("new","partial"));
      disk.cut=SIZE_MAX;CHECK(retry.write("new","same-instance"));CHECK(retry.read("new",value)&&value=="same-instance");}
    disk.data=stable;disk.cut=SIZE_MAX;disk.fail=true;
    {orbify::bulk::PageJournal failedHead(disk,nullptr);CHECK(!failedHead.write("new","unpublished"));}
    disk.fail=false;
    {orbify::bulk::PageJournal resumed(disk,nullptr);CHECK(resumed.read("old",value)&&value=="published");CHECK(!resumed.exists("new"));CHECK(resumed.write("new","committed"));
      CHECK(resumed.consolidate([]{return false;},[](size_t,size_t){}));}
    CHECK(disk.atomicSegments==0);
    std::puts("unpublished segment routing and byte/sector/head cuts preserve old head and retry");
  }
  {
    Disk disk;orbify::bulk::PageJournal journal(disk,nullptr);
    for(const char* key:{"a","b","c","d"})CHECK(journal.write(key,std::string(256*1024,*key)));
    disk.reads=disk.readBytes=0;
    char value[128];
    for(unsigned row=0;row<64;++row)for(const char* key:{"a","b","c","d"}){
      CHECK(journal.readRange(key,value,row*2048,sizeof(value)));
      CHECK(std::string(value,sizeof(value))==std::string(sizeof(value),*key));
    }
    std::printf("journal interleaved sparse reads: physical=%zu returned=%zu\n",disk.readBytes,64*4*sizeof(value));
    CHECK(disk.readBytes<=4*64*4*sizeof(value));
  }
  {
    Disk disk;orbify::bulk::PageJournal journal(disk,nullptr);std::string value;
    CHECK(journal.beginBatch());CHECK(journal.write("random/a",std::string(512,'a')));
    CHECK(journal.write("random/padding",std::string(100*1024,'p')));
    CHECK(journal.write("random/b",std::string(512,'b')));CHECK(journal.endBatch());
    disk.readBytes=0;
    for(unsigned n=0;n<256;++n){const char c=n%2?'b':'a';CHECK(journal.read(std::string("random/")+c,value)&&value==std::string(512,c));}
    std::printf("journal scattered reads: physical=%zu returned=%u\n",disk.readBytes,256*512);
    CHECK(disk.readBytes<=4*256*512); // Small scattered reads must not fetch a window each time.
  }
  {
    struct ReadDisk : Disk {
      unsigned calls=0;bool refuse=false;
      bool readRange(const std::string& p,void* out,size_t at,size_t n)override{
        ++calls;return !refuse&&Disk::readRange(p,out,at,n);
      }
    } disk;
    orbify::bulk::PageJournal journal(disk,nullptr);std::string value;
    CHECK(journal.beginBatch());
    for(const char* key:{"a","b","c"})CHECK(journal.write(key,std::string(30000,*key)));
    CHECK(journal.endBatch());disk.calls=0;
    for(const char* key:{"a","b","c"})CHECK(journal.read(key,value)&&value==std::string(30000,*key));
    CHECK(disk.calls<=3); // first small read, then adjacent windows across the boundary
    {
      orbify::bulk::PageJournal reopened(disk,nullptr);disk.calls=0;
      CHECK(reopened.read("b",value)&&value==std::string(30000,'b'));
      CHECK(disk.calls<=2); // first header plus one window reconstructs keys and returns the value
    }
    CHECK(journal.readOrder("a")<journal.readOrder("c"));
    CHECK(journal.readOrder("absent")==UINT64_MAX);
    CHECK(journal.write("a","updated"));
    CHECK(journal.readOrder("c")<journal.readOrder("a"));
    disk.refuse=true;CHECK(!journal.read("a",value));disk.refuse=false;
    CHECK(journal.read("a",value)&&value=="updated");
    CHECK(journal.read("b",value)&&value==std::string(30000,'b'));
    CHECK(journal.beginBatch());CHECK(journal.write("b","uncommitted"));journal.abortBatch();
    CHECK(journal.read("b",value)&&value==std::string(30000,'b'));
    CHECK(journal.consolidate([]{return false;},[](size_t,size_t){}));
    CHECK(journal.read("a",value)&&value=="updated");
    CHECK(journal.read("c",value)&&value==std::string(30000,'c'));
    journal.reset();CHECK(journal.read("a",value)&&value=="updated");
    CHECK(journal.quarantine(true));CHECK(journal.repairQuarantine());
    CHECK(journal.write("replacement","fresh"));
    CHECK(journal.read("replacement",value)&&value=="fresh");
    CHECK(!journal.read("a",value));
  }
  {
    struct BudgetDisk : Disk {
      std::vector<size_t> checks;bool allow=true;
      bool room(size_t n)override{checks.push_back(n);return allow;}
    } disk;
    orbify::bulk::PageJournal journal(disk,nullptr);
    for(unsigned n=0;n<32;++n)CHECK(journal.write("small/"+std::to_string(n),"retained"));
    const auto large=std::count_if(disk.checks.begin(),disk.checks.end(),[](size_t n){return n>4096;});
    CHECK(large==1);CHECK(disk.checks.back()==0);
    const auto head=disk.data["page-journal/head"];const auto writes=disk.writes;
    disk.allow=false;CHECK(!journal.beginBatch());
    CHECK(disk.writes==writes&&disk.data["page-journal/head"]==head);
    CHECK(disk.checks.back()==0); // Keep the spare-memory floor even when the buffer is owned.
    orbify::bulk::indexMemoryFailed=false;disk.allow=true;
    CHECK(journal.write("after-reserve","retained"));
    std::printf("journal buffer admission: large checks=%zu for 32 publications; retained reserve refusal precedes IO\n",size_t(large));
  }
  {
    Disk disk;
    {orbify::bulk::PageJournal journal(disk,nullptr);CHECK(journal.beginBatch());
      for(unsigned n=0;n<1000;++n)CHECK(journal.write("rows/"+std::to_string(n),"retained"));
      CHECK(journal.endBatch());}
    disk.reads=0;orbify::bulk::PageJournal reopened(disk,nullptr);std::string value;
    for(unsigned n=0;n<1000;++n)CHECK(reopened.read("rows/"+std::to_string(n),value)&&value=="retained");
    CHECK(disk.reads<=4); // boot headers/keys and row reads share a bounded block
    CHECK(reopened.consolidate([]{return false;},[](size_t,size_t){}));
    CHECK(reopened.read("rows/999",value)&&value=="retained");
    reopened.reset();CHECK(reopened.read("rows/999",value)&&value=="retained");
    CHECK(reopened.quarantine(true));CHECK(reopened.repairQuarantine());
    CHECK(reopened.write("rows/999","replacement"));
    CHECK(reopened.read("rows/999",value)&&value=="replacement");
  }
  {
    struct FatDisk : Disk {
      std::map<std::string,std::set<std::string>> directories;
      size_t maxFanout=0;uint64_t lookupWork=0;
      bool write(const std::string& p,const std::string& value)override{
        if(p.find("page-journal/a/")==0)for(size_t slash=p.find('/');slash!=std::string::npos;slash=p.find('/',slash+1)){
          const auto end=p.find('/',slash+1);auto& entries=directories[p.substr(0,slash)];
          lookupWork+=entries.size();entries.insert(p.substr(slash+1,end-slash-1));maxFanout=std::max(maxFanout,entries.size());
        }
        return Disk::write(p,value);
      }
    } disk;
    {
      orbify::bulk::PageJournal journal(disk,nullptr);
      for(unsigned n=0;n<1500;++n)CHECK(journal.write("item/"+std::to_string(n),"kept"));
    }
    CHECK(disk.maxFanout<=64);
    std::printf("journal FAT model: segments=1500 max directory entries=%zu lookup work=%llu\n",disk.maxFanout,(unsigned long long)disk.lookupWork);
    orbify::bulk::PageJournal reopened(disk,nullptr);std::string value;
    CHECK(reopened.read("item/1499",value)&&value=="kept");
  }
  {
    Disk original;orbify::bulk::PageJournal writer(original,nullptr);CHECK(writer.write("old","retained"));
    std::string bytes;for(const auto& entry:original.data)if(entry.first.find("page-journal/a/")==0)bytes=entry.second;
    CHECK(!bytes.empty());
    for(const char* head:{"1","1 0"}) {
      Disk legacy;legacy.data["page-journal/a/0"]=bytes;legacy.data["page-journal/head"]=head;
      {orbify::bulk::PageJournal upgraded(legacy,nullptr);std::string value;CHECK(upgraded.read("old",value)&&value=="retained");CHECK(upgraded.write("new","retained too"));}
      CHECK(legacy.data["page-journal/head"]=="2 0 1");
      {orbify::bulk::PageJournal mixed(legacy,nullptr);std::string value;CHECK(mixed.read("old",value)&&value=="retained");CHECK(mixed.read("new",value)&&value=="retained too");CHECK(mixed.consolidate([]{return false;},[](size_t,size_t){}));}
      CHECK(legacy.data["page-journal/head"]=="1 1 0");
      orbify::bulk::PageJournal compacted(legacy,nullptr);std::string value;CHECK(compacted.read("old",value)&&value=="retained");CHECK(compacted.read("new",value)&&value=="retained too");
    }
  }

  {
    Disk sequential;orbify::bulk::PageJournal compacted(sequential,nullptr);
    for(unsigned segment=0;segment<4;++segment) {
      CHECK(compacted.beginBatch());
      if(!segment) {
        CHECK(!compacted.exists("newparent/child"));
        CHECK(compacted.write("newparent/child","new"));
      }
      for(unsigned row=0;row<20;++row)
        CHECK(compacted.write("keys/"+std::to_string(row)+"/"+std::to_string(segment),"retained"));
      CHECK(compacted.endBatch());
    }
    sequential.opened.clear();sequential.opens=0;
    CHECK(compacted.consolidate([]{return false;},[](size_t,size_t){}));
    std::printf("journal compaction: source opens=%zu for 81 values\n",sequential.opens);
    CHECK(sequential.opens<=4); // one source open per physical segment, not per logical key
    orbify::bulk::PageJournal reopened(sequential,nullptr);std::string retained;
    CHECK(reopened.read("keys/19/3",retained)&&retained=="retained");
    CHECK(reopened.read("newparent/child",retained)&&retained=="new");
    bool changed=false;
    CHECK(compacted.consolidate([]{return false;},[&](size_t,size_t){
      if(!changed){changed=true;CHECK(compacted.erase("keys/"));CHECK(compacted.write("concurrent","preserved"));}
    }));
    orbify::bulk::PageJournal afterWrite(sequential,nullptr);
    CHECK(afterWrite.read("concurrent",retained)&&retained=="preserved");
    CHECK(!afterWrite.exists("keys/19/3"));
  }
  Disk disk;
  orbify::bulk::PageJournal journal(disk, nullptr);
  std::string value;
  disk.data["legacy/value"] = "old";
  disk.refuseBatch=true;
  CHECK(!journal.beginBatch());
  disk.refuseBatch=false;
  CHECK(journal.beginBatch());
  for (unsigned n = 0; n < 200; ++n)
    CHECK(journal.write("rows/" + std::to_string(n), "saved"));
  CHECK(disk.writes == 0);
  disk.owner = 2;
  CHECK(!journal.exists("rows/0"));
  CHECK(!journal.endBatch());
  disk.owner = 1;
  CHECK(journal.endBatch());
  CHECK(disk.writes == 2);
  {
    orbify::bulk::PageJournal reopened(disk, nullptr);
    for (unsigned n = 0; n < 200; ++n) {
      CHECK(reopened.read("rows/" + std::to_string(n), value));
      CHECK(value == "saved");
    }
  }
  CHECK(journal.beginBatch());
  CHECK(journal.write("rows/0", "unpublished"));
  disk.fail = true;
  CHECK(!journal.endBatch());
  disk.fail = false;
  {
    orbify::bulk::PageJournal reopened(disk, nullptr);
    CHECK(reopened.read("rows/0", value));
    CHECK(value == "saved");
  }
  CHECK(journal.erase("legacy/"));
  CHECK(!journal.exists("legacy/value"));
  CHECK(journal.write("legacy/value", "new"));
  CHECK(journal.consolidate([] { return false; }, [](size_t, size_t) {}));
  {
    orbify::bulk::PageJournal reopened(disk, nullptr);
    CHECK(reopened.read("legacy/value", value));
    CHECK(value == "new");
    CHECK(reopened.read("rows/0", value));
    CHECK(value == "saved");
  }
  disk.fail = true;
  CHECK(!journal.consolidate([] { return false; }, [](size_t, size_t) {}));
  disk.fail = false;
  {
    orbify::bulk::PageJournal reopened(disk, nullptr);
    CHECK(reopened.read("rows/199", value));
    CHECK(value == "saved");
  }
  CHECK(journal.beginBatch());
  for (unsigned i = 0; i < 100; ++i)
    CHECK(journal.write("growing", std::string(80000, 'x')));
  CHECK(journal.endBatch());
  CHECK(journal.read("growing", value) && value.size() == 80000);
  JsonDocument source;source["title"]="Synthetic retained text";
  CHECK(journal.writeJson("json",source.as<JsonVariantConst>()));
  JsonDocument decoded;CHECK(journal.readJson("json",decoded));
  CHECK(journal.write("json",std::string(10000,'x')));
  CHECK(decoded["title"]=="Synthetic retained text");
  orbify::refresh::StepRate rate;
  rate.sample(0, 0, 10020, 0);
  rate.sample(0, 200, 10020, 10000);
  CHECK(rate.estimate == 9);
  auto before = rate.estimate;
  rate.sample(0, 201, 10020, 600000);
  CHECK(rate.estimate <= before + 1);
  rate.sample(1, 0, 29, 600001);
  CHECK(rate.estimate == 0);
  rate.sample(1, 1, 29, 610001);
  CHECK(rate.estimate < 10);
  return report("durable page journal and step rate");
}
