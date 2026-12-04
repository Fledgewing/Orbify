#!/usr/bin/env python3
"""Compile the actual transfer guard at device 1008's recorded heap."""
import os,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[2]
source=Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/orbify/HeapFloor.cpp'
s=source.read_text();a=s.index('bool bulkTransferReady() {');b=s.index('\nbool roomForRequest',a);function=s[a:b]
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory);cpp=d/'reserve.cpp';cpp.write_text('''#include <cassert>
#include <cstdint>
#include "HeapBudget.h"
#define CROSSINK_TAILNET_TLS_PSRAM 1
#define LOG_INF(...) ((void)0)
constexpr unsigned INTERNAL_CAPS=0;
unsigned freeBytes=7924,blockBytes=2292;bool blocked=false;
unsigned heap_caps_get_free_size(unsigned){return freeBytes;}
unsigned heap_caps_get_largest_free_block(unsigned){return blockBytes;}
void noteBulkMemoryFailure(){blocked=true;}
'''+function+'''
int main(){assert(bulkTransferReady()&&!blocked);
freeBytes=5552;assert(bulkTransferReady());
freeBytes=3500;assert(!bulkTransferReady()&&blocked);
freeBytes=7924;blockBytes=1024;blocked=false;assert(!bulkTransferReady()&&blocked);}
''')
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I'+str(root/'xteink/orbify/core'),str(cpp),'-o',str(d/'test')],check=True)
 result=subprocess.run([str(d/'test')],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 assert result.returncode==0,'actual transfer guard rejects supported post-TLS heap or admits exhausted memory'
print('transfer guard: actual firmware function admits 7924/2292 and rejects exhausted/smaller-block cases')
