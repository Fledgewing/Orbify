#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile the real storage admission predicate with counted heap queries."""
from pathlib import Path
import os,re,subprocess,tempfile,sys
source=(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/'orbify/BulkCatalog.cpp').read_text()
body=re.search(r'bool room\(size_t n\) override \{(.*?)\n  \}',source,re.S)[1]
program=r'''
#include <cstddef>
#include <cstdint>
#include <cassert>
constexpr int MALLOC_CAP_SPIRAM=1;
size_t available=8*1024*1024,block=1024*1024;unsigned scans=0;
size_t heap_caps_get_free_size(int){return available;}
size_t heap_caps_get_largest_free_block(int){++scans;return block;}
bool room(size_t n){BODY}
int main(){
 for(unsigned n=0;n<10020;++n)assert(room(64));
 assert(scans==0);
 for(unsigned n=0;n<500;++n)assert(room(128*1024));
 assert(scans==0);
 block=1024;assert(room(128*1024)); // nullable allocation, not a heap walk, detects fragmentation
 assert(!room(SIZE_MAX));
 available=1024*1024;assert(!room(64));assert(!room(0));
}
'''.replace('BODY',body)
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp);(p/'test.cpp').write_text(program)
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17',str(p/'test.cpp'),'-o',str(p/'test')],check=True)
 subprocess.run([str(p/'test')],check=True)
print('PASS storage allocation budget: 10,020 tiny and 500 large admissions, zero full-heap scans; spare/overflow budgets retained; fragmentation delegated to nullable allocation')
