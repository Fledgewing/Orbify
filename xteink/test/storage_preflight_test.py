#!/usr/bin/env python3
"""Compile the actual worker preflight against cached UI/accounting callbacks."""
from pathlib import Path
import os,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[2]
source=Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/orbify/BulkCatalog.cpp'
s=source.read_text();a=s.index('bool inventory(){');b=s.index('bool networkFetch()',a)
code=s[a:b]
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory)
 (d/'test.cpp').write_text(r'''
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cassert>
constexpr const char* DIR="fixture";
std::atomic<bool> diskKnown{false},inventoryPrepared{false};
std::atomic<uint64_t> diskBytes{0};unsigned scans=0;bool budgetOk=true;
struct StorageStep {explicit StorageStep(const char*){}};
bool treeBytes(const char*,uint64_t& total){++scans;total=512;return true;}
struct Files {
 void resetBudget(){}
 bool prepareBudget(){
  // The shared cache calls bytes(); its first UI read loads a persisted estimate.
  if(!diskKnown.exchange(true))diskBytes.store(17);
  return budgetOk;
 }
} rawFiles;
'''+code+r'''
int main(){
 diskKnown=true;diskBytes=17; // UI read happened before the worker.
 assert(inventory()&&scans==1&&diskBytes==512);
 assert(inventory()&&scans==1); // Already prepared for this run.
 invalidateInventory();assert(inventory()&&scans==2&&diskBytes==512);
 inventoryPrepared=false;diskKnown=false;diskBytes=0;
 assert(inventory()&&scans==3&&diskBytes==512); // Budget must not reload 17.
 invalidateInventory();budgetOk=false;assert(!inventory());
 budgetOk=true;assert(inventory()&&scans==5&&diskBytes==512);
 puts("PASS preflight: cached UI estimate cannot skip scan or overwrite authoritative bytes; failed preflight retries its work");
}
''')
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17',str(d/'test.cpp'),'-o',str(d/'test')],check=True)
 subprocess.run([str(d/'test')],check=True)
