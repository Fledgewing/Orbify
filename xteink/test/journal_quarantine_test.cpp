// SPDX-License-Identifier: GPL-3.0-or-later
#include "PageJournal.h"
#include <cassert>
#include <map>
#include <string>
#include <cstdio>
struct Disk:orbify::bulk::Files{
 std::map<std::string,std::string> data;unsigned ranges=0;bool failClear=false,failRead=false;
 bool read(const std::string& p,std::string& s)override{if(failRead&&p=="page-journal/quarantine")return false;auto i=data.find(p);if(i==data.end())return false;s=i->second;return true;}
 bool write(const std::string& p,const std::string& s)override{data[p]=s;return true;}
 bool exists(const std::string& p)override{return data.count(p);}
 bool erase(const std::string& p)override{if(failClear&&p=="page-journal/quarantine")return false;for(auto i=data.begin();i!=data.end();)if(i->first.find(p)==0)i=data.erase(i);else ++i;return true;}
 bool readRange(const std::string& p,void* out,size_t offset,size_t n)override{++ranges;return Files::readRange(p,out,offset,n);}
};
int main(){
 using namespace orbify::bulk;
 Disk disk;
 {PageJournal journal(disk,nullptr);assert(journal.write("bulk/active","a"));assert(journal.write("bulk/stage","b"));assert(journal.write("bulk/stage-owner","owner"));assert(journal.write("bulk/a/kept","saved"));assert(journal.write("bulk/b/suspect","bad"));}
 // This reproduces the old boot path: no physical pointer deletion can hide
 // a record published inside a segment. The physical bypass must win first.
 disk.erase("bulk/active");disk.erase("bulk/stage");disk.write("page-journal/quarantine","2");disk.ranges=0;
 {PageJournal reopened(disk,nullptr);assert(!reopened.exists("bulk/active"));assert(!reopened.exists("bulk/stage"));assert(disk.ranges==0);}
#ifdef BOOKSYNC_JOURNAL_RECOVERY
 disk.erase("page-journal/quarantine");disk.write("page-journal/quarantine.bak","2");
 {PageJournal interrupted(disk,nullptr);assert(!interrupted.exists("bulk/active"));assert(disk.ranges==0);}
 disk.erase("page-journal/quarantine.bak");disk.write("page-journal/quarantine","2");
 disk.failRead=true;{PageJournal blocked(disk,nullptr);assert(!blocked.exists("bulk/active"));assert(disk.ranges==0);}disk.failRead=false;
 {PageJournal recovery(disk,nullptr);assert(recovery.repairQuarantine());assert(!recovery.exists("bulk/active"));assert(!recovery.exists("bulk/stage"));}
 {PageJournal journal(disk,nullptr);assert(journal.write("bulk/active","a"));assert(journal.write("bulk/a/kept","saved"));assert(journal.write("bulk/stage","b"));assert(journal.write("bulk/stage-owner","owner"));assert(journal.write("bulk/b/suspect","bad"));assert(journal.quarantine(false));assert(journal.exists("bulk/active"));assert(!journal.exists("bulk/stage"));}
 {PageJournal recovery(disk,nullptr);disk.failClear=true;assert(!recovery.repairQuarantine());disk.failClear=false;}
 {PageJournal recovery(disk,nullptr);assert(!recovery.exists("bulk/stage"));assert(recovery.repairQuarantine());assert(!recovery.exists("bulk/stage-owner"));assert(!recovery.exists("bulk/b/suspect"));std::string kept;assert(recovery.read("bulk/a/kept",kept)&&kept=="saved");}
#endif
 std::puts("PASS durable journal quarantine: boot bypass without decoding, stage retirement and interrupted repair");
}
